"""The door: the one program that sees what apps send and what models answer.

It is locked in. It has no network of its own (the service hands it the
listening socket), can't write a file, and prints nothing. It tells the
service only names and numbers: which model is wanted, and how fast it wrote.
"""

import asyncio
import hmac
import ipaddress
import json
import os
import random
import re
import socket
import sys
import time
import urllib.parse

from . import addons, http1, models, network, sampling, studio
from .common import Paths, Problem, where

ENGINE = {"/v1/chat/completions", "/v1/completions", "/v1/responses", "/v1/messages", "/v1/embeddings", "/v1/rerank", "/v1/infill",
          "/v1/messages/count_tokens", "/v1/chat/completions/input_tokens", "/v1/responses/input_tokens",
          "/tokenize", "/detokenize", "/apply-template"}
MAKES = {"/v1/images/generations": "image", "/v1/images/edits": "image", "/v1/music/generations": "music", "/v1/audio/transcriptions": "transcript"}
SAME = {*(path[3:] for path in MAKES), "/chat/completions", "/completions", "/responses", "/messages", "/embeddings", "/rerank", "/infill"}  # said without /v1
TIMINGS = re.compile(rb'"timings":\s*(\{[^{}]*\})')
# How the engines say that a request doesn't fit the context, and how long it was: llama.cpp, then Strata.
TOO_LONG = re.compile(rb'"n_prompt_tokens":\s*(\d+)|request exceeds the context window: (?:the )?prompt \((\d+) tokens\)')
MOST = 512 << 20   # of requests held in memory at once
STORY = "Write a story about a lighthouse keeper who finds a letter in a bottle. Describe the island, the storm and the letter."


class Request:
    """What an add-on's functions get."""

    def __init__(self, path, body):
        self.path, self.body = path, body
        self.model, self.chosen = None, {}


class Door:
    def __init__(self, paths, control, tables, without=()):
        self.paths, self.tables = paths, tables
        self.kite, self.report = addons.load(paths, without=without)
        self.by_id = {one.id: one for one in self.kite.settings}
        self.state = {"models": [], "port": 0, "origins": [], "network": False, "key": "", "called": [], "running": {}}
        self.asked, self.count, self.held, self.open = {}, 0, 0, 0
        self.active = {}   # request number -> (engine number, the connections to end)
        self.live = {}     # engine number -> pieces written since the last tick
        self.control = control
        self.troubles, self.off, self.measuring = set(), set(), None
        self.studio = studio.Studio(self)

    # ------------------------------------------------ talking to the service

    def tell(self, **message):
        if not self.control[1].is_closing():
            self.control[1].write(json.dumps(message).encode() + b"\n")

    async def listen(self):
        while line := await self.control[0].readline():
            message = json.loads(line)
            if "state" in message:
                self.state = message["state"]
            elif "answer" in message:
                if waiting := self.asked.pop(message["answer"], None):
                    if not waiting.done():
                        waiting.set_result(message)
                elif message.get("engine"):  # the app left while the model was loading
                    self.tell(done=message["engine"])
            elif "end" in message:           # the user wants this engine gone now
                for engine, stop in list(self.active.values()):
                    if engine == message["end"]:
                        stop()
            elif "measure" in message:
                self.measuring = asyncio.create_task(self.measure(message["measure"], message["socket"], message["name"]))
        os._exit(0)  # the service is gone

    def next(self):
        self.count += 1
        return self.count

    async def ask(self, **message):
        number, waiting = self.next(), asyncio.get_running_loop().create_future()
        self.asked[number] = waiting
        self.tell(ask=number, **message)
        try:
            return await waiting
        except asyncio.CancelledError:
            if not waiting.done() or waiting.cancelled():
                self.tell(left=number)       # so no model is loaded for nobody
            elif waiting.result().get("engine"):     # it left at the very moment it was given the model
                self.tell(done=waiting.result()["engine"])
            raise
        finally:
            self.asked.pop(number, None)

    async def tick(self):
        while True:
            await asyncio.sleep(1)
            if self.live:
                self.tell(live={str(engine): count for engine, count in self.live.items()})
                self.live = {engine: 0 for engine, _ in self.active.values()}

    # ----------------------------------------------------------- who may ask

    def is_ours(self, peer):
        """Only this user's programs, which Linux lists as the owners of their
        connections. Other devices too when the user wants that, but never the internet."""
        if self.state["network"]:
            return network.near(peer[0], self.state["key"])
        if self.tables is None:
            return True
        ours = f":{self.state['port']:04X}".encode()
        mine = f"{int.from_bytes(socket.inet_aton(peer[0]), sys.byteorder):08X}:{peer[1]:04X}".encode()
        for table in self.tables:
            os.lseek(table, 0, os.SEEK_SET)
            data = b""
            while part := os.read(table, 1 << 16):
                data += part
            for line in data.splitlines()[1:]:
                cells = line.split()
                if len(cells) > 7 and cells[1].endswith(mine) and cells[2].endswith(ours):
                    return int(cells[7]) == os.getuid()
        return False

    def check(self, headers):
        """Refuses web pages. Gives the headers a local page or app needs."""
        host = headers.get("host", "").lower()
        port = self.state["port"]
        name = host.removesuffix(f":{port}") if host.endswith(f":{port}") else ""
        # A web page can give a name of its own this PC's address, but it can't be a bare address.
        near = re.fullmatch(r"\d{1,3}(\.\d{1,3}){3}", name) or name in self.state["called"]
        if name not in ("127.0.0.1", "localhost", "[::1]") and not (name and near and self.state["network"]):
            raise http1.Bad(403, "Kite only answers this PC. To let other devices use it, turn on Other devices in its settings." if near
                            else f"Kite only answers at http://127.0.0.1:{port}")
        origin = headers.get("origin")
        if origin is None:
            if headers.get("sec-fetch-site", "none") not in ("none", "same-origin"):
                raise http1.Bad(403, "Websites can't use Kite.")
            return {}
        here = re.fullmatch(r"https?://(localhost|127\.0\.0\.1|\[::1\])(:\d+)?", origin)
        app = re.fullmatch(r"(?!https?:|chrome-extension:|moz-extension:)[a-z][a-z0-9+.-]*://.*", origin)
        if not (here or app or origin in self.state["origins"]):
            if len(origin) < 200:
                self.tell(refused=origin)
            raise http1.Bad(403, f"{origin[:200]} isn't allowed to use Kite. You can allow it in Kite's window.")
        return {"Access-Control-Allow-Origin": origin.encode("ascii", "ignore").decode(), "Vary": "Origin"}

    def check_key(self, headers, peer):
        """Other devices need the key, when there is one. This PC's own programs never do."""
        key = self.state["key"]
        if not key or ipaddress.ip_address(peer[0]).is_loopback:
            return
        kind, _, given = headers.get("authorization", "").partition(" ")
        given = given.strip() if kind.lower() == "bearer" else headers.get("x-api-key", "")     # as OpenAI's API has it, or Anthropic's
        if not hmac.compare_digest(given.encode(), key.encode()):
            raise http1.Bad(401, "This Kite needs its key. It is in Kite's settings on that PC, under Other devices.")

    # ------------------------------------------------------------ a request

    async def serve(self, reader, writer):
        self.open += 1
        taken = 0

        def budget(count):
            nonlocal taken
            if self.held + count > MOST:
                raise http1.Bad(503, "Kite is holding too many large requests. Try again in a moment.")
            self.held += count
            taken += count

        allowed = {}
        try:
            if self.open > 64:
                raise http1.Bad(503, "Too many requests at once.")
            peer = writer.get_extra_info("peername")
            if not self.is_ours(peer):
                return
            found = await http1.read_head(reader)
            if not found:
                return
            (method, target, version), headers = found
            if version != "HTTP/1.1":
                raise http1.Bad(505, "Kite speaks HTTP/1.1.")
            allowed = self.check(headers)
            path, _, query = target.partition("?")
            path = "/v1" + path if path in SAME else path
            if method == "OPTIONS":
                writer.write(http1.head(204, {**allowed, "Access-Control-Allow-Methods": "GET, POST, DELETE", "Access-Control-Max-Age": "600", "Connection": "close",
                                              "Access-Control-Allow-Headers": re.sub(r"[^\w, -]", "", headers.get("access-control-request-headers", "content-type"))}))
            elif job := re.fullmatch(r"(?:/v1)?/jobs/([\w-]{1,100})(/content)?", path):
                self.check_key(headers, peer)
                await self.job(method, self.studio.find(job[1]), bool(job[2]), query, writer, allowed)
            elif path == "/v1/settings" and method in ("GET", "POST") or path == "/v1/models/unload" and method == "POST":
                if not ipaddress.ip_address(peer[0]).is_loopback:
                    raise http1.Bad(403, "Only apps on the same PC can change that.")
                body = self.json(await http1.read_body(reader, headers, budget) or b"{}") if method == "POST" else {}
                found = await self.ask(do="unload" if path.endswith("unload") else "settings", wish=body)
                if "refuse" in found:
                    raise http1.Bad(found.get("status", 503), found["refuse"])
                writer.write(http1.answer(200, found["value"], allowed))
            elif method in ("GET", "HEAD"):
                self.check_key(headers, peer)
                writer.write(self.page(path, allowed))
            elif method != "POST":
                raise http1.Bad(405, "Kite takes GET and POST, and DELETE for a job.")
            elif path in MAKES:
                self.check_key(headers, peer)
                if headers.get("expect", "").lower() == "100-continue":
                    writer.write(b"HTTP/1.1 100 Continue\r\n\r\n")
                body = await http1.read_body(reader, headers, budget)
                if path.endswith("transcriptions") and self.a_writer_hears(headers, body):
                    await self.model(path, headers, body, reader, writer, allowed)
                else:
                    await self.create(MAKES[path], path.endswith("edits"), headers, body, reader, writer, allowed)
            elif path not in ENGINE:
                raise http1.Bad(404, f"Kite has nothing at {path[:100]}. Apps use /v1/chat/completions.")
            else:
                self.check_key(headers, peer)
                if headers.get("expect", "").lower() == "100-continue":
                    writer.write(b"HTTP/1.1 100 Continue\r\n\r\n")
                body = await http1.read_body(reader, headers, budget)
                await self.model(path, headers, body, reader, writer, allowed)
        except (http1.Bad, Problem) as bad:
            writer.write(http1.error(bad.status, bad.text, allowed, bad.code))
        except (ConnectionError, asyncio.CancelledError):
            pass
        except Exception as error:  # its text may quote the request
            self.trouble_of(error)
            writer.write(http1.error(500, "Something went wrong in Kite.", allowed))
        finally:
            self.open -= 1
            self.held -= taken
            try:
                if writer.can_write_eof() and not writer.is_closing():
                    await asyncio.wait_for(writer.drain(), 10)
                    # What is left unread would otherwise cut off the answer.
                    writer.write_eof()
                    await asyncio.wait_for(reader.read(1 << 16), 1)
            except (OSError, asyncio.TimeoutError, RuntimeError):
                pass
            writer.close()

    def trouble_of(self, error):
        self.trouble(where(error))

    def trouble(self, text):
        if text not in self.troubles and len(self.troubles) < 50:
            self.troubles.add(text)
            self.tell(trouble=text)

    def page(self, path, allowed):
        if path in ("/v1/models", "/models"):
            return http1.answer(200, {"object": "list", "data": self.rows()}, allowed)
        if one := re.fullmatch(r"(?:/v1)?/models/(.+)", path):
            name = urllib.parse.unquote(one[1])
            if row := next((row for row in self.rows() if row["id"] == name), None):
                return http1.answer(200, row, allowed)
            raise http1.Bad(404, f"There is no model called {name[:100]}. /v1/models lists those there are.")
        if path in ("/", "/health", "/v1/health", "/v1"):
            return http1.answer(200, {"status": "ok", "kite": "Runs models. Apps use /v1/chat/completions, /v1/images/generations, /v1/music/generations and /v1/audio/transcriptions."}, allowed)
        raise http1.Bad(404, f"Kite has nothing at {path[:100]}.")

    def rows(self):
        """The models as apps see them. What OpenAI's API doesn't have is named as OpenRouter does, and `thinking` is Kite's own."""
        rows = []
        for model in self.state["models"]:
            if model["makes"]:
                rows.append(self.maker(model))
                continue
            for name in [model["name"]] + model["names"]:
                choice = name.removeprefix(model["name"])        # @low and the like
                rows.append({"id": name, "object": "model", "created": 0, "owned_by": "kite", "name": f"{model['title']} {choice}".strip(),
                             **({"context_length": model["context"]} if model["context"] else {}),
                             "architecture": {"input_modalities": ["text", "image"] if model["pictures"] else ["text"], "output_modalities": ["text"]},
                             "thinking": model["thinking"], "loaded": model["loaded"]})
        return rows

    @staticmethod
    def maker(model):
        """One that makes pictures or music, or writes down speech. `seconds` is what one picture, or a minute of music or speech, usually takes on this PC."""
        if model["makes"] == "transcript":       # not "text", or apps would offer it for chats
            return {"id": model["name"], "object": "model", "created": 0, "owned_by": "kite", "name": model["title"], "architecture": {"input_modalities": ["audio"], "output_modalities": ["transcription"]},
                    "languages": model["languages"], "word_times": model["words"], "output_formats": list(studio.TEXTS), "seconds": round(model["each"], 1) if model["each"] else None, "loaded": model["loaded"], "licence": model["licence"]}
        image = model["makes"] == "image"
        return {"id": model["name"], "object": "model", "created": 0, "owned_by": "kite", "name": model["title"],
                "architecture": {"input_modalities": ["text", "image"] if model["edits"] else ["text"], "output_modalities": ["image" if image else "audio"]},
                **({"sizes": model["sizes"], "size_step": model["step"], "max_pixels": model["most"], "max_images": model["edits"], "output_formats": ["png", "jpeg", "webp"]} if image
                   else {"max_seconds": model["most"], "usual_seconds": model["usual"], "lyrics": model["lyrics"] or "optional", "output_formats": studio.sounds()}),
                "seconds": round(model["each"], 1) if model["each"] else None, "loaded": model["loaded"], "licence": model["licence"]}

    # ---------------------------------------------- pictures, music and speech

    @staticmethod
    def json(raw):
        try:
            body = json.loads(raw)
        except (ValueError, RecursionError):
            raise http1.Bad(400, "The body of this request isn't JSON.") from None
        if not isinstance(body, dict):
            raise http1.Bad(400, "The body of this request isn't a JSON object.")
        return body

    def artist(self, makes, name):
        """The model an app means, or the one that is on the card, or else the best one here."""
        known = self.state["models"]
        ours = [one for one in known if one["makes"] == makes]
        if name:
            if found := models.find(ours, name)[0]:
                return found
            other = next((one for one in known if one["makes"] != makes and models.find([one], name.partition("@")[0])[0]), None)
            if other:
                raise http1.Bad(400, f"{other['title']} doesn't {studio.WHAT[makes]}." + (f" Kite has: {', '.join(one['name'] for one in ours)}." if ours else ""))
        if not ours:
            raise http1.Bad(503, f"Kite has no model to {studio.WHAT[makes]} yet. Open Kite and add one.")
        return next((one for one in ours if one["loaded"]), ours[0])

    def a_writer_hears(self, headers, raw):
        """Some language models take recordings too. One is asked when the app names it, or when there is none made for it."""
        ours = [one for one in self.state["models"] if one["makes"] == "transcript"]
        if "multipart/form-data" not in headers.get("content-type", "").lower():
            return not ours
        name = studio.form_data(headers["content-type"], raw)[0].get("model", "")[:300]
        try:
            return bool(name and models.find([one for one in self.state["models"] if not one["makes"]], name)[0]) or not ours
        except Problem:
            return not ours

    async def create(self, makes, edit, headers, raw, reader, writer, allowed):
        kind, pictures, masks, files = headers.get("content-type", ""), [], [], {}
        if "multipart/form-data" in kind.lower():
            body, files = studio.form_data(kind, raw)
            pictures, masks = files.get("image", []), files.get("mask", [])
        else:
            body = self.json(raw)
            if makes == "image":
                pictures, masks = studio.sent(body.get("image") or body.get("images")), studio.sent(body.get("mask"))
        name = body.get("model") or ""
        model = self.artist(makes, name if isinstance(name, str) and len(name) < 300 else "")
        if makes == "transcript":
            wish = await studio.speech_wish(body, model, next(iter(files.get("file") or files.get("audio") or []), None))
        else:
            wish = studio.image_wish(body, model, pictures, masks[0] if masks else None, edit) if makes == "image" else studio.music_wish(body, model)
        job = self.studio.add(makes, model, wish)
        if str(body.get("async", "")).lower() in ("true", "1"):
            writer.write(http1.answer(202, self.studio.show(job), allowed))
            return
        gone, over = asyncio.create_task(self.watch(reader)), asyncio.create_task(job.over.wait())
        try:
            if makes == "transcript" and str(body.get("stream", "")).lower() in ("true", "1"):
                return await self.dictate(job, gone, over, writer, allowed)
            await asyncio.wait({gone, over}, return_when=asyncio.FIRST_COMPLETED)
            if not over.done():                  # the app has hung up, so nobody wants it any more
                return
            if job.status != "completed":
                raise http1.Bad(job.code, job.error, job.word)
            if makes == "transcript" or re.search(r"\b(?:audio|image)/", headers.get("accept", "")) and "json" not in headers.get("accept", ""):
                await self.hand_over(job, 0, writer, allowed)
            else:
                writer.write(http1.answer(200, self.studio.answer(job), allowed))
        finally:
            gone.cancel()
            over.cancel()
            await self.studio.cancel(job)

    async def dictate(self, job, gone, over, writer, allowed):
        """A recording as it is being written down, in the words of OpenAI's API."""
        sent = None
        while True:
            news = asyncio.create_task(job.news.wait())
            await asyncio.wait({gone, over, news}, return_when=asyncio.FIRST_COMPLETED)
            news.cancel()
            job.news.clear()
            if gone.done() and not over.done():
                return
            if sent is None:
                if over.done() and job.status != "completed":
                    raise http1.Bad(job.code, job.error, job.word)
                writer.write(http1.head(200, {"Content-Type": "text/event-stream", "Cache-Control": "no-store", "Connection": "close", **allowed}))
                sent = ""
            text = studio.joined(one[0] for one in job.heard)
            events = [{"type": "transcript.text.delta", "delta": text[len(sent):]}] if len(text) > len(sent) else []
            sent = max(sent, text, key=len)
            if over.done():
                events.append({"type": "transcript.text.done", "text": text} if job.status == "completed" else {"type": "error", "error": {"message": job.error, "code": job.word or job.code}})
            for event in events:
                writer.write(b"data: " + json.dumps(event, ensure_ascii=False).encode() + b"\n\n")
            await asyncio.wait_for(writer.drain(), 60)
            if over.done():
                return

    async def hand_over(self, job, n, writer, allowed):
        data, kind = job.files[n]
        name = f"kite-{n + 1}.{ {'text': 'txt', 'verbose_json': 'json'}.get(job.wish.format, job.wish.format)}"
        writer.write(http1.head(200, {"Content-Type": kind, "Content-Length": len(data), "Content-Disposition": f'inline; filename="{name}"', "Cache-Control": "no-store", "Connection": "close", **allowed}))
        for at in range(0, len(data), 1 << 18):
            writer.write(data[at:at + (1 << 18)])
            await asyncio.wait_for(writer.drain(), 60)

    async def job(self, method, job, content, query, writer, allowed):
        if method == "DELETE" and not content:
            await self.studio.cancel(job)
            writer.write(http1.answer(200, self.studio.show(job), allowed))
        elif method != "GET":
            raise http1.Bad(405, "A job takes GET and DELETE.")
        elif not content:
            writer.write(http1.answer(200, self.studio.show(job), allowed))
        elif job.ended is None:
            raise http1.Bad(409, "It isn't done yet.")
        elif job.status != "completed":
            raise http1.Bad(job.code, job.error, job.word)
        else:
            n = urllib.parse.parse_qs(query).get("n", ["0"])[0]
            if not n.isdecimal() or int(n) >= len(job.files):
                raise http1.Bad(404, f"This job made {len(job.files)}, and the first is n=0.")
            await self.hand_over(job, int(n), writer, allowed)
            self.studio.fetched(job, int(n))

    async def hook(self, function, request, *values):
        """An add-on's function, on the side, so a slow one can't hold up the
        others. It works on a copy: what a failing one did to it is forgotten."""
        trial, ran = Request(request.path, None), False
        trial.model, trial.chosen = request.model, dict(request.chosen)

        def careful():
            nonlocal ran
            trial.body = json.loads(json.dumps(request.body))
            function(*values, trial)
            ran = True
            if not isinstance(trial.body, dict):
                raise TypeError
            json.dumps(trial.body)

        try:
            await asyncio.wait_for(asyncio.to_thread(careful), 3)
            request.body = trial.body
            return True
        except asyncio.TimeoutError:
            # Its thread can't be stopped, so there had better not be more of them.
            self.off.add(function)
            self.blame(function, "It took longer than 3 seconds, so it is off until the add-ons are read again")
        except (Exception, SystemExit) as error:
            reason = "what it made of the request isn't JSON" if ran else where(error)
            self.blame(function, f"It failed during a request, which went on without it: {reason}")
        return False

    def blame(self, function, text):
        name = getattr(function, "__module__", "").removeprefix("kite_addon_")
        if (name, text) not in self.troubles and len(self.troubles) < 50:
            self.troubles.add((name, text))
            self.tell(addon=name, error=text)

    async def model(self, path, headers, raw, reader, writer, allowed):
        body = None
        if "multipart/" not in headers.get("content-type", "").lower():
            body = self.json(raw)
        request, writers = Request(path, body), [one for one in self.state["models"] if not one["makes"]]
        name = body.get("model") if body else ""
        name = name if isinstance(name, str) and len(name) < 300 else ""
        unknown, changed = None, False
        try:
            request.model, request.chosen = models.find(writers, name)
            if name and not request.model and (maker := models.find([one for one in self.state["models"] if one["makes"]], name)[0]):
                unknown = http1.Bad(400, f"{maker['title']} is there to {studio.WHAT[maker['makes']]}. Apps use {next(path for path, makes in MAKES.items() if makes == maker['makes'])} for it.")
        except Problem as problem:
            unknown = problem      # an add-on may still give it another name
        for look in [look for look in self.kite.hooks if look not in self.off] if body is not None else ():
            changed = await self.hook(look, request) or changed
        if changed and request.body.get("model") != name:
            name = str(request.body.get("model") or "")[:300]
            request.model, request.chosen = models.find(writers, name)
        elif unknown:
            raise unknown

        # From here on the app may leave at any moment, and then nothing more is done for it.
        gone = asyncio.create_task(self.watch(reader))
        work = asyncio.create_task(self.forward(request, name, headers, raw, changed, writer, allowed))
        await asyncio.wait({gone, work}, return_when=asyncio.FIRST_COMPLETED)
        gone.cancel()
        if not work.done():
            work.cancel()
        try:
            await work
        except asyncio.CancelledError:
            pass

    @staticmethod
    async def watch(reader):
        try:
            while await reader.read(1024):
                pass
        except OSError:
            pass

    async def forward(self, request, name, headers, raw, changed, writer, allowed):
        grant = await self.ask(want=request.model["id"] if request.model else None, chosen=request.chosen, called=name[:100])
        if "refuse" in grant:
            raise http1.Bad(grant.get("status", 503), grant["refuse"], grant.get("code", ""))
        engine = grant["engine"]
        number, ended, started = self.next(), False, time.monotonic()
        try:
            if request.body is not None:
                writes, given = request.path.split("?")[0] in sampling.WRITES, grant.get("sampling") or {}
                if writes:                       # the user's come before what an add-on would put in
                    changed = sampling.fill(request.body, given.get("own", {})) or changed
                for id_, label in grant["settings"].items():
                    one = self.by_id.get(id_)
                    if one and one.request and label in one.choices and one.request not in self.off:
                        changed = await self.hook(one.request, request, one.choices[label]) or changed
                if writes:
                    changed = sampling.fill(request.body, given.get("carried", {})) or changed
                raw = json.dumps(request.body).encode() if changed else raw
            from_engine, to_engine = await asyncio.open_unix_connection(grant["socket"], limit=1 << 20)

            def stop():
                nonlocal ended
                ended = True
                to_engine.transport.abort()

            self.active[number] = (engine, stop)
            try:
                await self.exchange(request.path, headers, raw, from_engine, to_engine, writer, allowed, engine, started)
            except (OSError, asyncio.IncompleteReadError) as error:
                if writer.is_closing():
                    return
                if not ended and not isinstance(error, TimeoutError):      # that one is an app that stopped reading
                    self.tell(failed=engine, path=request.path)
                if not getattr(writer, "answered", False):
                    raise http1.Bad(503 if ended else 502, "The model was unloaded." if ended else "The model stopped before it answered.") from None
                writer.transport.abort()  # an answer that breaks off must not look complete
            finally:
                to_engine.transport.abort()
        finally:
            self.active.pop(number, None)
            self.tell(done=engine)

    async def exchange(self, path, headers, raw, from_engine, to_engine, writer, allowed, engine, started):
        """Passes the request on, and the answer back piece by piece."""
        to_engine.write(b"POST %s HTTP/1.1\r\nHost: kite\r\nConnection: close\r\nContent-Type: %s\r\nContent-Length: %d\r\n\r\n" % (
            path.encode(), re.sub(r"[\r\n]", "", headers.get("content-type", "application/json")).encode("latin-1", "replace"), len(raw)) + raw)
        await to_engine.drain()
        (_, status, *_), answer = await self.answer_head(from_engine)
        keep = {name.title(): answer[name] for name in ("content-type", "content-length", "transfer-encoding", "cache-control") if name in answer}
        writer.answered = True
        writer.write(http1.head(int(status), {**keep, **allowed, "Connection": "close"}))
        stream = "event-stream" in answer.get("content-type", "")
        left = int(answer["content-length"]) if "content-length" in answer else None
        tail, first = b"", None
        while left is None or left > 0:
            piece = await from_engine.read(1 << 16)
            if not piece:
                if left or (left is None and not tail.endswith(b"0\r\n\r\n")):
                    raise ConnectionResetError
                break
            left = left - len(piece) if left is not None else None
            if stream:
                first = first or time.monotonic()
                self.live[engine] = self.live.get(engine, 0) + piece.count(b"data: ")
            tail = (tail + piece)[-8192:]
            writer.write(piece)
            await asyncio.wait_for(writer.drain(), 60)
        if int(status) >= 400:
            # Numbers only: what the engine says about it may quote the request.
            found = TOO_LONG.search(tail)
            self.tell(failed=engine, path=path, status=int(status), asked=int(found[1] or found[2]) if found else 0)
        self.report_speed(engine, tail, (first or time.monotonic()) - started if stream else None)

    @staticmethod
    async def answer_head(reader):
        data = await reader.readuntil(b"\r\n\r\n")
        lines = data[:-4].decode("latin-1").split("\r\n")
        return lines[0].split(" ", 2), {name.strip().lower(): value.strip() for name, _, value in (line.partition(":") for line in lines[1:])}

    def report_speed(self, engine, tail, wait):
        """Numbers only: how much was read and written, and how fast."""
        found = TIMINGS.findall(tail)
        if not found:
            return
        try:
            timings = json.loads(found[-1])
            numbers = {key: float(timings[key]) for key in ("predicted_n", "predicted_per_second", "prompt_n", "prompt_ms", "cache_n") if isinstance(timings.get(key), (int, float))}
        except ValueError:
            return
        self.tell(speed=engine, numbers=numbers)

    async def measure(self, number, socket_path, name):
        """Has the model read a long made-up text and write one, for its speed."""
        async def ask(text, most):
            body = {"model": name, "messages": [{"role": "user", "content": text}], "max_tokens": most, "stream": False}
            reader, writer = await asyncio.open_unix_connection(socket_path, limit=1 << 20)
            raw = json.dumps(body).encode()
            writer.write(b"POST /v1/chat/completions HTTP/1.1\r\nHost: kite\r\nConnection: close\r\nContent-Type: application/json\r\nContent-Length: %d\r\n\r\n" % len(raw) + raw)
            found = TIMINGS.findall(await asyncio.wait_for(reader.read(-1), 90))
            writer.close()
            return {key: float(value) for key, value in (json.loads(found[-1]) if found else {}).items() if key in ("predicted_n", "predicted_per_second", "prompt_n", "prompt_ms", "cache_n")}

        numbers = {}
        self.live[number] = 0
        try:
            # Each time another text, or it would still know the last one.
            read = await ask(" ".join(random.choices(STORY.split(), k=3000)) + " What is this about?", 8)
            numbers = await ask(STORY, 256)
            numbers["reads"] = read["prompt_n"] * 1000 / read["prompt_ms"]
        except (OSError, ValueError, KeyError, ZeroDivisionError, asyncio.TimeoutError):
            pass
        self.live.pop(number, None)
        self.tell(measured=number, numbers=numbers)


def is_locked_in():
    """Tries what must not work."""
    for folder in ("/", "/usr", "/tmp", os.path.expanduser("~"), "/dev/shm"):
        try:
            with open(os.path.join(folder, "kite-test"), "w"):
                return f"it can write to {folder}"
        except OSError:
            pass
    test = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        test.connect(("192.0.2.1", 9))  # an address nobody has
        return "it has a network"
    except OSError:
        return ""
    finally:
        test.close()


async def main(arguments):
    loop = asyncio.get_running_loop()
    paths = Paths()
    paths.own_addons, paths.addons = arguments["addons"]
    loop.set_exception_handler(lambda _, context: None)
    control = await asyncio.open_unix_connection(sock=socket.socket(fileno=arguments["control"]), limit=64 << 20)
    if problem := is_locked_in() if arguments["locked"] else "":
        control[1].write(json.dumps({"open": problem}).encode() + b"\n")
        await control[1].drain()
        return
    door = Door(paths, control, arguments["tables"], arguments["without"])
    door.tell(ready=True, report=door.report)
    server = await asyncio.start_server(door.serve, sock=socket.socket(fileno=arguments["listen"]), limit=http1.HEAD, backlog=256)
    ticking = asyncio.create_task(door.tick())
    async with server:
        await door.listen()
    ticking.cancel()


def run():
    asyncio.run(main(json.loads(sys.argv[1])))
