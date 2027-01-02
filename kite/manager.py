"""The service: models, engines, downloads and settings. It never sees what
apps send or models answer; that stays in the door, which is locked in."""

import asyncio
import collections
import fnmatch
import json
import os
import re
import secrets
import shutil
import socket
import statistics
import subprocess
import threading
import time
from pathlib import Path

from . import PORT, VERSION, addons, engines, fits, getting, hub, memory, network, sampling, sandbox, update
from .addons import Git, Release
from .card import Card, program
from .common import FULL, Paths, Problem, gb, read_json, told, where, write_json
from .models import Library, plain

MAKERS = ("image", "music")          # these take the card, and a language model makes way for them
NOISE = 1 << 28     # what the free part of the card goes up and down by itself
BIG = 1 << 30       # another program with this much of the card "has" it
LONG = 100          # tokens: a shorter reply says little about how fast a model writes
LOOKS = {"": "Like the desktop", "light": "Light", "dark": "Dark"}
AFTER = {"stay": "It stays", "back": "The language model comes back"}
LISTEN = {"processor": "On the processor", "card": "On the card"}
QUIET = {"5": "5 minutes", "15": "15 minutes", "60": "1 hour", "0": "Never"}
APPS = {"after": AFTER, "listen": LISTEN, "quiet": QUIET}       # what apps on this PC may set


class Shown(Problem):
    """One the window already shows in a card of its own."""
    shown = True


class Manager:
    def __init__(self, paths=None, port=None, card=None):
        self.paths = paths or Paths()
        self.paths.make()
        self.port = port or int(os.environ.get("KITE_PORT", PORT))
        saved = read_json(self.paths.settings, {})
        self.settings = {"quiet": "15", "folders": [], "free_card": False, "network": False, "key": "", "look": "", "after": "stay", "listen": "processor", "origins": [], "models": {}, "sampling": {}, "engines": {}, "before": {}, "last": ""}
        self.settings.update({key: value for key, value in saved.items() if key in self.settings and isinstance(value, type(self.settings[key]))})
        self.facts = {"speeds": {}, "loads": {}, "makers": {}, "each": {}, **read_json(self.paths.data / "facts.json", {})}
        self.kite, self.report = addons.load(self.paths, self.paths.run / "loading-addon")
        self.library, self.card = Library(self._folders(), self.paths.media), card or Card()
        self.running, self.count, self.turn, self.aside = {}, 0, asyncio.Lock(), asyncio.Lock()      # aside: what needs nothing of the card doesn't wait for it
        self.asking = {}           # question of the door -> whether its app has left
        self.stopped = {}          # model -> when the user last sent it off the card
        self.jobs = set()
        self.desk = getting.Desk(self)
        self.troubles, self.crashes, self.notes = {}, {}, {}
        self.speeds, self.live, self.failed, self.refused, self.asked_for = {}, {}, {}, [], None
        self.switches, self.removed, self.found, self.newer = collections.deque(maxlen=8), {}, {}, {}
        self.watchers, self.told, self.flush, self.inner = set(), "", None, collections.deque(maxlen=20)
        self.door = self.door_writer = self.listening = None
        self.wide = False          # whether it listens to other devices too
        self.door_state, self.port_trouble, self.asleep, self.ending = "", "", False, False
        self.measured, self.sleep_guard, self.warned = {}, None, float("-inf")
        self.sandbox_trouble, self.idle = "", set()
        self.reading, self.reads = None, asyncio.Lock()
        self.used, self.needs = {}, {}     # model -> the time of its last request; what each choice was reckoned to need
        self.pc, self.kite_newer = {"memory": None, "disk": None}, None
        self.build, self.stop_update = update.build(), threading.Event()
        self.displaced, self.wanted = None, 0    # the language model that made way for pictures or music, and how many of those wait for the card
        self.over = collections.deque(maxlen=8)  # engines that have ended, for what is still to be said of them
        self.tight = {}            # (model, what one way of it takes of the card) -> the room with which that wasn't enough after all
        self.stays = True          # or it ends with the terminal that asks, as no window is open

    # -------------------------------------------------------------- starting

    async def start(self):
        self.loop = asyncio.get_running_loop()
        self.loop.set_exception_handler(lambda _, context: self.inner.append(where(context["exception"]) if context.get("exception") else "?"))
        for old in self.paths.running.iterdir():
            shutil.rmtree(old, ignore_errors=True)
        self.sandbox_trouble = await asyncio.to_thread(sandbox.works)
        await self.scan()
        await self.card.look()
        self.spawn(self._keep_port())
        self.desk.resume_all()
        if found := update.outcome(self.paths):
            wanted, here = found
            if here:
                self.kite_newer = {"version": "", "now": VERSION, "fresh": True}
            else:
                self.troubles["update"] = {"title": f"Kite {wanted} couldn't be installed", "text": f"This is still Kite {VERSION}. You can try again in Settings.", "detail": update.last_words(self.paths), "actions": []}
        self.loop.call_later(60, lambda: (self.kite_newer or {}).get("step") or update.clear(self.paths))     # not at once: the installer may still be at work in there

    def spawn(self, work):
        """Something to do on the side. Python forgets a task that nobody holds on to."""
        job = self.loop.create_task(work)
        self.jobs.add(job)
        job.add_done_callback(self.jobs.discard)

    async def stop(self):
        self.ending = True
        self.stop_update.set()
        for entry in [entry for entry in self.removed.values() if "gone" not in entry]:     # nobody can undo it any more
            if entry["timer"]:
                entry["timer"].cancel()
            await self.unload(entry["model"])
            await self._delete(entry["model"])
        for one in self.desk.all.values():
            one.stop.set()
        self.close_door()
        fetching = [one.task for one in self.desk.all.values() if one.task]
        await asyncio.gather(*(one.stop() for one in list(self.running.values())), *([asyncio.wait(fetching, timeout=5)] if fetching else []), return_exceptions=True)

    def _folders(self):
        return [self.paths.models] + self.settings["folders"]

    def save(self):
        write_json(self.paths.settings, self.settings)

    async def scan(self):
        self.library.folders = self._folders()
        await asyncio.to_thread(self.library.scan, self.kite.suggestions, self.kite.media_models)
        self.needs.clear()
        await self.look_at_pc()
        self.tell_door()
        self.changed()

    async def look_at_pc(self):
        """Its normal memory and its disk, which Kite's models fill as well as the card."""
        pids, coming = self._our_pids(), [(self.desk.place(item), item["size"]) for one in self.desk.all.values() for item in one.items]

        def size(file):
            try:
                return file.stat().st_size
            except OSError:            # gone, or not there yet
                return 0

        def look():
            disk = shutil.disk_usage(self.paths.models)
            missing = sum(max(0, all_ - size(file) - size(file.with_name(file.name + ".part"))) for file, all_ in dict(coming).items())
            total, free = memory.all_of_it(), addons.free_memory()
            return {"memory": {"total": total, "free": free, "ours": memory.held(pids)} if total and free else None,
                    # `room` is what a new download may take: some stays free, and those under way need theirs.
                    "disk": {"total": disk.total, "free": disk.free, "models": sum(map(size, [*self.paths.models.rglob("*.gguf*"), *(file for file in self.paths.media.rglob("*") if file.is_file())])), "spare": hub.SPARE, "room": max(0, disk.free - hub.SPARE - missing)}}
        try:
            self.pc = await asyncio.to_thread(look)
        except OSError:
            self.pc = {"memory": None, "disk": None}

    async def reload_addons(self):
        async with self.reads:
            if self.reading and not self.reading.done():
                # Two at once would each take the file the other is at for one that
                # stopped Kite. One that still isn't done after this has a file that hangs.
                await asyncio.wait([self.reading], timeout=10)
            reading = self.reading = asyncio.create_task(asyncio.to_thread(addons.load, self.paths, self.paths.run / "loading-addon"))
        found = await reading
        if reading is not self.reading:       # a later one has read newer files
            if any(row["stuck"] for row in self.report):
                await self.reload_addons()   # though one it left out was only slow
            return
        self.kite, self.report = found
        await self.scan()
        self.close_door()    # a new one starts with the new add-ons

    # ----------------------------------------------------------------- the door

    async def _keep_port(self):
        patience = 0
        while not self.ending:
            if self.listening and self.wide != self.settings["network"]:
                self.listening.close()
                self.listening, patience = None, 20    # Linux may need a moment to free the port
            if self.listening is None:
                self.wide = self.settings["network"]
                listening = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                try:
                    listening.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                    listening.bind(("0.0.0.0" if self.wide else "127.0.0.1", self.port))
                    listening.listen(256)
                    listening.setblocking(False)
                    self.listening, self.port_trouble = listening, ""
                    self.port = listening.getsockname()[1]
                except OSError:
                    listening.close()
                    if patience:
                        patience -= 1
                        await asyncio.sleep(0.1)
                        continue
                    if not self.port_trouble:
                        self.port_trouble = f"Another program is using port {self.port}, so apps can't reach Kite. Kite takes over when it is free."
                        self.changed()
                    await asyncio.sleep(5)
                    continue
            if self.asleep:
                await asyncio.sleep(0.5)
                continue
            began = time.monotonic()
            try:
                await self._open_door()
            except Exception as error:
                self.inner.append(where(error))
                self.close_door()
            self.door = self.door_writer = None
            self._door_gone()
            self.changed()
            if not self.ending and time.monotonic() - began < 5 and self.wide == self.settings["network"]:
                await asyncio.sleep(2)

    async def _open_door(self):
        """Runs until the door ends."""
        ours, theirs = socket.socketpair()
        app = Path(__file__).resolve().parent
        tables = [os.open(f"/proc/net/{name}", os.O_RDONLY) for name in ("tcp", "tcp6") if os.path.exists(f"/proc/net/{name}")]
        about = {"control": theirs.fileno(), "listen": self.listening.fileno(), "tables": tables, "locked": True, "addons": ["/own", "/kite/addons"],
                 "without": [row["name"] for row in self.report if row["stuck"]]}
        command = ["/usr/bin/python3", "-I", "-B", "-c", "import sys; sys.path.insert(0, '/kite'); from kite import door; door.run()", json.dumps(about)]
        line = sandbox.wrap(command, read=[(app, "/kite/kite"), (self.paths.addons, "/kite/addons"), (self.paths.own_addons, "/own"), (self.paths.running, "/run/kite")], tmp=False)
        try:
            self.door = await asyncio.create_subprocess_exec(*line, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                                             pass_fds=[theirs.fileno(), self.listening.fileno(), *tables])
        finally:
            theirs.close()
            for table in tables:
                os.close(table)
        reader, self.door_writer = await asyncio.open_unix_connection(sock=ours, limit=1 << 20)
        self.tell_door()
        while line := await reader.readline():
            self._heard(json.loads(line))
        self.door_writer.close()
        await self.door.wait()

    def close_door(self):
        if self.door and self.door.returncode is None:
            self.door.kill()

    def _door_gone(self):
        self.door_state = self.door_state if self.door_state not in ("", "open") else ""
        self.asking = {}           # a new door counts from one again
        for one in self.running.values():
            one.busy = 0
            self._rest(one)
        for waiting in self.measured.values():
            if not waiting.done():
                waiting.set_result({})

    def to_door(self, **message):
        if self.door_writer and not self.door_writer.is_closing():
            self.door_writer.write(json.dumps(message).encode() + b"\n")

    def tell_door(self):
        rows, here = [], {one.model.id: one.state for one in self.running.values()}
        for model in sorted(self.models(), key=lambda model: -model.media.rank if model.makes else 0):       # the best first, for an app that names none
            now = {"id": model.id, "name": model.name, "also": model.also, "title": model.title, "makes": model.makes, "loaded": here.get(model.id) == "ready"}
            if model.makes:
                one = model.media
                rows.append({**now, "options": {}, "names": [], "loading": here.get(model.id) == "starting", "loads_in": self.facts["loads"].get(model.id), "each": self.facts["each"].get(model.id),
                             "edits": one.edits, "sizes": one.likes, "step": one.step, "most": one.most, "usual": one.usual, "steps": one.facts.get("steps", 0), "lyrics": one.lyrics, "licence": one.licence, "languages": one.languages, "words": bool(one.facts.get("words"))})
                continue
            try:
                settings = self.settings_of(model)
            except Exception:              # nothing here runs it, or an add-on's mistake; the window says which
                settings = []
            options = {one.key: one.labels(model) for one in settings if one.args or one.request}
            if settings and len(ready := [one.title for one in self.engines_for(model) if self.build_of(one)]) > 1:
                options["engine"] = ready
            names = [f"{model.name}@{plain(label)}" for one in settings if one.names for label in one.labels(model)]
            rows.append({**now, "options": options, "names": names, **self._for_apps(model, settings)})
        self.to_door(state={"models": rows, "port": self.port, "origins": self.settings["origins"], "network": self.wide, "key": self.settings["key"], "called": network.names()})

    def _for_apps(self, model, settings):
        """What an app can plan with before it uses a model: how it is set now."""
        try:
            labels, engine = addons.chosen_for(model, settings, self.saved(model)), self.engine_of(model)
            context = addons.arguments(self.kite, model, settings, labels).get("--ctx-size", 32768)
            return {"context": context, "pictures": bool(model.pictures) and (engine.llama or engine.pictures) and labels.get("pictures") != "Off",
                    "thinking": next((one.labels(model) for one in settings if one.key == "thinking"), [])}
        except Exception:                  # as above
            return {"context": 0, "pictures": False, "thinking": []}

    def _heard(self, message):
        if "ask" in message:
            self.asking[message["ask"]] = asking = {"left": False}
            self.spawn(self._wish(message, self.door_writer) if "do" in message else self._answer(message, asking, self.door_writer))
        elif "left" in message:
            if asking := self.asking.get(message["left"]):
                asking["left"] = True
        elif "done" in message:
            if one := self.running.get(message["done"]):
                one.busy = max(0, one.busy - 1)
                one.last_used, self.used[one.model.id] = time.monotonic(), round(time.time())
                self._rest(one)
        elif "live" in message:
            for number, count in message["live"].items():
                if one := self.running.get(int(number)):
                    one.words += count
                    self.live[one.number] = count
        elif "stopped" in message:
            if one := self.running.get(message["stopped"]):
                one.stopped = time.monotonic()
        elif "made" in message:
            if (one := self.running.get(message["made"])) and message["units"] > 0:
                self._made(one.model, message["took"] / message["units"])
        elif "speed" in message:
            if one := self.running.get(message["speed"]):
                self._speed(one, message["numbers"])
        elif "failed" in message:
            if one := self.running.get(message["failed"]):
                self._request_failed(one, **{key: message[key] for key in ("path", "status", "asked") if key in message})
        elif "measured" in message:
            if waiting := self.measured.pop(message["measured"], None):
                if not waiting.done():
                    waiting.set_result(message.get("numbers", {}))
        elif "ready" in message:
            self.door_state = "open"
            for row in message.get("report", []):
                for ours in self.report:
                    if ours["name"] == row["name"] and row["error"] and not ours["error"]:
                        ours["error"] = row["error"]
        elif "open" in message:
            self.door_state = f"Kite can't answer apps safely on this PC: {message['open']}."
        elif "refused" in message:
            self.refused = [message["refused"]] + [one for one in self.refused if one != message["refused"]][:4]
        elif "addon" in message:
            for row in self.report:
                if row["name"] == message["addon"]:
                    row["error"] = message["error"]
        elif "trouble" in message:
            self.inner.append(message["trouble"])
        self.changed()

    async def _answer(self, message, asking, door):
        """`door` is the one that asked. A later one has other questions with the same numbers."""
        def waits():
            return not asking["left"] and self.door_writer is door

        try:
            grant = await self.want(message.get("want"), message.get("chosen") or {}, message.get("called", ""), waits, message.get("broken"))
        except Problem as problem:
            grant = {"refuse": problem.text, "status": problem.status, "code": problem.code}
        except Exception as error:
            self.inner.append(where(error))
            grant = {"refuse": "Something went wrong in Kite.", "status": 500}
        if self.door_writer is door:
            self.asking.pop(message["ask"], None)
            self.to_door(answer=message["ask"], **grant)
        elif one := self.running.get(grant.get("engine")):
            one.busy = max(0, one.busy - 1)
            self._rest(one)

    async def _wish(self, message, door):
        """What an app on this PC may do itself: free the card, and say what has it when. And `over`, the door's own: a job that had no room twice."""
        self.asking.pop(message["ask"], None)
        wish, answer = message.get("wish") or {}, {}
        try:
            if message["do"] == "unload":
                answer["value"] = {"unloaded": [one.model.name for one in await self._free_card(str(wish.get("model") or ""), wish.get("now") is True)]}
            elif message["do"] == "over":
                await self._give_up(int(wish["engine"]), wish.get("sure") is True)
            else:
                if unknown := set(wish) - set(APPS):
                    raise Problem(f"Apps can't set {', '.join(sorted(unknown))[:100]}. They can set {', '.join(APPS)}.", 400)
                for key, value in wish.items():
                    if str(value) not in APPS[key]:
                        raise Problem(f"{key} has to be one of: {', '.join(APPS[key])}.", 400)
                for key, value in wish.items():
                    self.change(key, value)
                answer["value"] = {**{key: self.settings[key] for key in APPS}, "choices": APPS}
        except Problem as problem:
            answer = {"refuse": problem.text, "status": problem.status, "code": problem.code}
        if self.door_writer is door:
            self.to_door(answer=message["ask"], **answer)

    async def _free_card(self, name, now):
        """Unless it is to be now, what is being written or made is finished first."""
        model = self.model(name) if name else None
        if now:
            return await self.unload(model)
        gone = []
        async with self.turn:
            self.displaced = None
            for one in list(self.running.values()):
                if model is None and one.need["total"] or model and one.model.id == model.id:      # what runs on the processor has nothing of the card
                    await self.leave(one, patience=None)
                    gone.append(one)
        self.changed()
        return gone

    def _made(self, model, each):
        """How long one picture, or a minute of music or speech, takes here. The last one counts half, so it follows changes without jumping."""
        before = self.facts["each"].get(model.id)
        self.facts["each"][model.id] = round((before + each) / 2 if before else each, 2)
        self._save_facts()
        self.tell_door()

    def _speed(self, one, numbers):
        """What the window says of the last reply. Its speed comes from one that was long enough to tell:
        after a longer one of the same load, a short reply only changes the rest."""
        self.live.pop(one.number, None)
        self.failed.pop(one.model.id, None)
        read, wrote = numbers.get("prompt_n", 0), numbers.get("predicted_n", 0)
        if wrote < 8:
            return
        speed, before = {"speed": numbers.get("predicted_per_second", 0), "wrote": wrote, "load": one.number}, self.speeds.get(one.model.id)
        if before and before["load"] == one.number and wrote < min(LONG, before["wrote"]):
            speed = {key: before[key] for key in speed}
        self.speeds[one.model.id] = {**speed, "long": speed["wrote"] >= LONG, "wait": numbers.get("prompt_ms", 0) / 1000, "read": read,
                                     "filled": numbers.get("cache_n", 0) + read + wrote, "room": one.flags.get("--ctx-size", 32768)}

    def _request_failed(self, one, path, status=0, asked=0):
        """The app is told why by the engine. This is for whoever wonders at the app, in the window."""
        room = one.flags.get("--ctx-size", 32768)
        if asked:
            text = f"It was {asked:,} tokens long" + (f", and the context has room for {room:,}." if asked >= room else f". With the reply it asked for, that is more than the {room:,} the context has room for.") + " Choose a longer context, or start a new chat in the app."
        elif status == 501:
            text = f"{one.engine.title} can't do {path} with this model."
        elif status:
            text = f"{one.engine.title} answered {path} with error {status}. The app was told why."
        else:
            text = f"{one.engine.title} broke off before the reply was complete."
        self.failed[one.model.id] = {"when": round(time.time()), "text": text}

    # ----------------------------------------------------------- what it knows

    def models(self):
        return [model for model in self.library.models if model.id not in self.removed]

    def model(self, name):
        """By id or name, for the window and the command line."""
        models = self.models()
        for fits in (lambda model: name in (model.id, model.name), lambda model: plain(name) in map(plain, model.also)):
            if model := next(filter(fits, models), None):
                return model
        have = ", ".join(model.name for model in self.models())
        raise Problem(f"There is no model called {name}. " + (f"Kite has: {have}." if have else "Kite has no models yet."), 404)

    def engine_by_key(self, key):
        engine = next((one for one in self.kite.engines if one.key == key), None)
        if not engine:
            raise Problem(f"The add-on for the engine “{key}” is missing.")
        return engine

    def engine_for(self, kind):
        """The usual one: one made for this kind of model comes before the one for all, and a later one before Kite's own."""
        special = [one for one in self.kite.engines if one.kinds and kind in one.kinds and not one.instead]
        usual = [one for one in self.kite.engines if one.kinds is None] if not any(kind == one.kind for one in self.kite.media_models) else []
        if not (special or usual):
            raise Problem("There is no engine for this model: its add-on is missing or has a mistake.")
        return (special or usual)[-1]

    def engines_for(self, model):
        """The usual one, and those the user can choose instead."""
        return [self.engine_for(model.kind)] + [one for one in self.kite.engines if one.instead and (one.kinds is None or model.kind in one.kinds) and (one.models is None or one.models(model))]

    def _coming(self, key):
        """The download that brings this engine, if there is one."""
        return next((one for one in self.desk.all.values() if one.engine and one.engine == key and one.step != "here" and not (one.items and (one.paused or one.error))), None)

    def engine_chosen(self, model):
        """The one the user chose for this model. One that isn't here and isn't on its way either doesn't count."""
        usual, *others = self.engines_for(model)
        return next((one for one in others if one.title == self.saved(model).get("engine") and (self.build_of(one) or self._coming(one.key))), usual)

    def engine_of(self, model, chosen=None):
        """The one it runs on now: what the app asks for, or the user's choice, as far as it is here."""
        ours = self.engines_for(model)
        for one in [*(one for one in ours if one.title == (chosen or {}).get("engine")), self.engine_chosen(model)]:
            if self.build_of(one):
                return one
        return ours[0]

    def engine_version(self, key):
        """The one the user chose last, by getting it or by going back to it, or
        the add-on's own. While that isn't here yet, an older one that is will do."""
        engine, chosen = self.engine_by_key(key), str(self.settings["engines"].get(key, ""))
        if not isinstance(engine.source, Release):
            return engines.version_of(engine.source)
        if number(chosen) and engines.installed(self.paths, engine, chosen):
            return chosen
        wanted = chosen if number(chosen) > number(engine.source.tag) else engine.source.tag
        if not engines.installed(self.paths, engine, wanted):
            older = [version for version in self._versions(key) if () < number(version) < number(wanted)]
            return max(older, key=number, default=wanted)
        return wanted

    def _versions(self, key):
        """Those of this engine that are here. Another's key may begin the same way."""
        found = [(read_json(file, {}).get("version", ""), file.parent) for file in self.paths.engines.glob(f"{key}-*/kite.json")]
        return {version: folder for version, folder in found if folder.name == f"{key}-{version}"}

    def build_of(self, engine):
        return engines.installed(self.paths, engine, "" if isinstance(engine.source, Git) else self.engine_version(engine.key))

    def settings_of(self, model, engine=None):
        if model.makes:
            return []
        engine = engine or self.engine_of(model)
        build = self.build_of(engine)
        return addons.settings_for(self.kite, model, engine, build.known if build and build.known else None)

    def saved(self, model):
        value = self.settings["models"].get(model.id)
        return value if isinstance(value, dict) else {}

    def plan(self, model, chosen=None):
        """How this model would be started now: the choices, the options and the memory."""
        engine = self.engine_of(model, chosen)
        settings = self.settings_of(model, engine)
        labels = addons.chosen_for(model, settings, self.saved(model), chosen)
        if len(self.engines_for(model)) > 1:
            labels["engine"] = engine.title
        return settings, labels, *self._reckon(model, engine, settings, labels)

    def _way(self, model):
        """How a model that makes things runs with what is free now. Without enough normal memory the whole PC would stand still, so then it doesn't."""
        free, spare = self._spare(), addons.free_memory()
        fitting = [way for way in model.ways if not spare or way.memory + (1 << 30) <= spare]
        if not fitting:
            least = min(way.memory for way in model.ways)
            raise Problem(f"{model.title} needs {gb(least + (1 << 30))} of normal memory now, and only {gb(spare)} is free. Close something large, or choose a smaller size.")
        return next((way for way in fitting if way.card <= free and not self._too_tight(model, way)), min(fitting, key=lambda way: way.card))

    def _listens(self, model):
        """How one that writes down speech runs: on the processor, so that it never waits for the card. On the card only when the user wants that, and it has room right now."""
        ways = [way for way in model.ways if way.card] if self.settings["listen"] == "card" and not self.turn.locked() else []
        return next((way for way in ways if way.card + (1 << 29) <= self._spare() and not self._too_tight(model, way)), None) or next((way for way in model.ways if not way.card), None)

    def _too_tight(self, model, way):
        """It was tried with as much room as there is now, and that wasn't enough."""
        room = self.tight.get((model.id, way.card))
        return room is not None and self._spare() < room + NOISE

    @staticmethod
    def _steps_aside(model):
        """Speech goes to the processor when the card has no room, rather than send anybody away."""
        return model.makes == "transcript" and any(not way.card for way in model.ways)

    def _reckon(self, model, engine, settings, labels):
        if model.makes:
            need = [way.card for way in model.ways]
            if min(need) == 0:                   # unless it finds itself on the card, which costs nobody else anything
                run = next((one for one in self.running.values() if one.model.id == model.id), None)
                return {}, {"weights": model.bytes, "chat": 0, "total": run.need["total"] if run else 0, "least": 0}
            return {}, {"weights": model.bytes, "chat": 0, "total": max(need), "least": min(need)}
        flags = addons.arguments(self.kite, model, settings, labels)
        tokens = flags.get("--ctx-size", 32768)
        chat = addons.chat_size(self.kite, model, labels, tokens)
        if chat is None:
            chat = memory.chat(model.meta, tokens, flags.get("--ubatch-size", 512))
        weights = memory.weights(model.meta, model.bytes)
        if model.pictures and flags.get("--mmproj-offload"):
            weights += model.pictures.stat().st_size
        if model.adapter:
            flags["--lora"] = model.adapter
            weights += model.adapter.stat().st_size
        total = int(weights + chat + memory.WORK)
        # With its experts in normal memory, and the busy ones on the card, any room beyond this will do.
        spread = model.experts and (engine.spread or flags.get("--moe-cache-fit"))
        least = min(total, total - model.experts + memory.CACHE) if spread else total
        return flags, {"weights": weights, "chat": chat, "total": total, "least": least}

    def _needs(self, model, engine, settings, labels, one):
        """What each choice of this setting would take of the card, if that differs."""
        key = (model.id, one.key, *labels.items())
        if key not in self.needs:
            try:
                found = {label: self._reckon(model, engine, settings, {**labels, one.key: label})[1]["least"] for label in one.labels(model)}
            except Exception:          # an add-on's mistake with a choice that isn't taken
                found = {}
            self.needs[key] = found if len(set(found.values())) > 1 else {}
        return self.needs[key]

    def default(self):
        models = [model for model in self.models() if not model.makes]
        loaded = sorted((one for one in self.running.values() if one.state in ("ready", "starting") and not one.model.makes), key=lambda one: -one.last_used)
        if loaded:
            return loaded[0].model
        return next((model for model in models if model.id == self.settings["last"]), models[0] if models else None)

    # ----------------------------------------------------------- giving models

    async def want(self, id_, chosen, called, waits=None, broken=None):
        """An app asks. It gets a place to send its request, or a reason why not. `broken` is the engine that had no room for it just now."""
        if self.asleep:
            raise Problem("The PC is going to sleep.")
        model = next((model for model in self.models() if model.id == id_), None) if id_ else self.default()
        if not model:
            under_way = next(iter(self.desk.all.values()), None)
            raise Problem(self._not_yet(under_way) if under_way else "Kite has no models yet. Open Kite and add one.")
        for one in self.desk.all.values():
            if called and plain(called).partition("@")[0] == one.name and model.name != one.name:
                raise Problem(self._not_yet(one))
        began = time.monotonic()
        self.wanted += model.makes in MAKERS
        try:
            if broken:
                await self._start_over(model, broken, waits)
            while True:
                one = await self.ready(model, chosen, waits=waits, began=began)
                if one.state == "ready":
                    break
        except Problem:
            if model.makes in MAKERS:
                self._soon_back()
            raise
        finally:
            self.wanted -= model.makes in MAKERS
        one.busy += 1
        self.idle.discard(one.number)
        one.last_used, self.used[model.id] = time.monotonic(), round(time.time())
        if one.quiet:
            one.quiet.cancel()
            one.quiet = None
        if called and not id_:
            self.asked_for = {"called": called, "answered": model.title}
        self.changed()
        if model.makes:
            return {"engine": one.number, "socket": f"/run/kite/{one.folder.name}/e.sock", "by": one.engine.key, "facts": one.flags}
        settings = self.settings_of(model, one.engine)
        labels = addons.chosen_for(model, settings, self.saved(model), chosen)
        return {"engine": one.number, "socket": f"/run/kite/{one.folder.name}/e.sock", "settings": {one.id: labels[one.key] for one in settings if one.request},
                "sampling": self._sampling(model, one.engine, settings, labels)}

    @staticmethod
    def _not_yet(one):
        if one.error:
            return f"{one.title} isn't ready: {one.error}"
        left = one.left()
        return f"{one.title} isn't ready yet" + (f", about {max(1, round(left / 60))} min left." if left and not one.paused else ".")

    def _suits(self, one, model, chosen):
        if one.model.id != model.id or one.wish or one.state not in ("ready", "starting"):
            return False
        return all(one.chosen.get(key) == label for key, label in chosen.items() if key in one.loads)

    async def ready(self, model, chosen=None, by_user=False, anyway=False, waits=None, began=None, own=False):
        """This model on the card, loading it if it has to. In turn: one change at a time.
        An app may find it with other settings than those it doesn't name. With
        `own` all of them have to be the model's own."""
        chosen = {} if chosen is None else chosen
        began = began or time.monotonic()

        def still():
            """After each wait: does anybody still want this?"""
            if self.asleep:
                raise Problem("The PC is going to sleep.")
            if self.stopped.get(model.id, 0) > began:
                raise Problem(f"Loading {model.title} was stopped.")
            if waits and not waits():
                raise Problem("The app has left.")

        def there():
            wanted = self.plan(model)[1] if own else chosen
            return next((one for one in self.running.values() if one.state == "ready" and self._suits(one, model, wanted)), None)

        if (one := there()) and not one.work:
            return one
        if model.makes == "transcript" and self.settings["listen"] == "card":
            await self._look()
        way = self._listens(model) if model.makes == "transcript" else None
        async with self.turn if not way or way.card else self.aside:
            if one := there():
                if not one.work or await self._room_to_work(one, still):
                    return one
                way = way and next((way for way in model.ways if not way.card), way)
            still()
            return await self._load(model, chosen, by_user, anyway, still, way)

    async def _load(self, model, chosen, by_user, anyway, still, way=None, again=2):
        """`way` is how one runs that has settled that already. `again`: how often it may be tried once more, with all the room there is or with less, when it gets too little."""
        engine = self.engine_of(model, chosen)
        build = self.build_of(engine)
        if self.sandbox_trouble:
            raise Problem(f"Kite can't lock programs in on this PC, so it runs none: {self.sandbox_trouble}")
        if not build:
            raise Problem(f"{model.title} still needs its engine. Open Kite to get it.")
        if model.lacks:
            raise Problem(f"{model.title} needs {model.lacks} beside its file, and that isn't here. Get {model.title} again under Add a model: what is here already stays.")
        if not all(file.exists() for file in [*model.files, *filter(None, [model.adapter])]):
            await self.scan()
            raise Problem(f"The file of {model.title} is gone.", 404)
        recent = [then for then in self.crashes.get(model.id, []) if time.monotonic() - then < 600]
        if len(recent) >= 3 and not by_user:
            raise Problem(f"{model.title} stopped by itself three times, so Kite doesn't load it for apps any more. Load it in Kite to try again.")
        if by_user:
            self.crashes.pop(model.id, None)
        settings, labels, flags, need = self.plan(model, chosen)
        self.troubles.pop(model.id, None)
        self.troubles.pop("card", None)
        while not way:   # a setting may be changed while others make way
            before = labels
            await self._make_room(model, chosen, need, anyway, by_user, still)
            still()
            settings, labels, flags, need = self.plan(model, chosen)
            engine = self.engine_of(model, chosen)
            build = self.build_of(engine)
            if labels == before:
                break
        # It can't do with less, and the whole PC would stand still. Strata took 3.5 GB besides the experts, and the desktop needs some.
        if engine.spread and (spare := addons.free_memory()) and spare < (wants := model.experts + engine.beside):
            raise Problem(f"{engine.title} needs {gb(wants)} of normal memory for {model.title}, and only {gb(spare)} is free. Close something large, or choose {self.engine_for(model.kind).title}, which can do with less.")
        if model.makes:
            if way:
                need = {**need, "total": way.card, "least": way.card}
                if (spare := addons.free_memory()) and spare < way.memory + (1 << 29):
                    raise Problem(f"{model.title} needs {gb(way.memory)} of normal memory, and only {gb(spare)} is free. Close something large, or choose a smaller size.")
            settled = way or self._way(model)
            flags = {"threads": threads(), **model.media.facts, **settled.flags}
        else:
            self.displaced = None            # apps have a language model again
        # Nothing waits between here and the list of what is running, so going to sleep can't miss it.
        self.count += 1
        one = engines.Running(self.count, model, engine, build, flags, labels, need)
        one.work, one.room = settled.card if model.makes else 0, self._spare()
        one.wish, one.loads, one.asked_by_user = False, {"engine", *(setting.key for setting in settings if setting.args)}, by_user
        self.running[one.number] = one
        self.tell_door()
        self.notes.pop(model.id, None)
        self.failed.pop(model.id, None)
        self.changed()
        try:
            await one.start(self.paths.running, self._ended)
        except Exception as problem:
            if not one.ending:       # it never ran, so nobody else clears it away
                self.running.pop(one.number, None)
                one.state = "gone"
                one.gone.set()
                shutil.rmtree(one.folder, ignore_errors=True)
            if one.state == "leaving" or one.given_up:
                raise Problem(f"Loading {model.title} was stopped.") from None
            if again and getattr(problem, "code", "") == FULL and await self._more_room(one, still):
                return await self._load(model, chosen, by_user, anyway, still, way and self._listens(model), again - 1)
            if not isinstance(problem, Problem):
                problem = Problem(f"The add-on with its engine has a mistake: {told(problem)}")
            if engine.command and isinstance(engine.source, Release) and number(build.version) > number(engine.source.tag) and self.previous([engine]):
                problem.text += f" {engine.title} {build.version} is newer than the one Kite was tried with. If this began with it, go back to the one before in Settings."
            if problem.code == FULL:
                problem.text += await self._who_has_it()
            self.troubles[model.id] = {"title": f"{model.title} didn't load", "text": problem.text, "detail": problem.detail, "actions": [{"do": "load", "model": model.id, "chosen": dict(chosen), "label": "Try again"}]}
            self.crashes.setdefault(model.id, []).append(time.monotonic())
            self.changed()
            raise Shown(f"{model.title} didn't load. {problem.text}", code=problem.code) from None
        await self._look()
        self.facts["loads"][model.id] = round(one.took, 1)
        if not model.makes:
            self.settings["last"] = model.id
        self._save_facts()
        self.save()
        self.tell_door()
        self._rest(one)
        self.changed()
        return one

    async def _look(self):
        """At the card, and at what Kite's own models have of it now. Some give a part back while they rest."""
        await self.card.look()
        for one in self.running.values():
            if one.state == "ready" and one.need["total"]:
                ours = one.pids()
                one.on_card = sum(used for pid, used in self.card.programs if pid in ours) or one.on_card

    @staticmethod
    def _still_takes(one):
        """One at work may not have all of it yet, and nobody else can count on that part."""
        return max(0, one.work - one.on_card) if one.busy and one.on_card else 0

    def _spare(self):
        return max(0, self.card.free - sum(map(self._still_takes, self.running.values())))

    def _room(self, free, ones):
        return free + sum((one.on_card or one.need["least"]) + self._still_takes(one) for one in ones)

    def _first_to_go(self, running, need, free):
        """Those that aren't writing, if they are enough. Of them the one that
        hasn't been used for longest, but no more than it takes."""
        others = sorted(running, key=lambda one: (one.busy > 0, one.last_used))
        idle = [one for one in others if not one.busy]
        others = idle if self._room(free, idle) >= need["total"] else others
        return next((one for one in others if self._room(free, [one]) >= need["total"]), others[0])

    def _on_card(self):
        """Those that could make room there. What runs on the processor can't."""
        return [one for one in self.running.values() if one.need["total"]]

    def _would_go(self, model, need):
        """The other models that would leave the card for this one, as _make_room has it."""
        running, free = [one for one in self._on_card() if one.state != "gone"], self._spare()
        if not self.card.total or not need["total"]:
            return []
        other = self.card.biggest(but=self._our_pids())
        if other and other[1] >= BIG and self._room(free, running) < need["least"]:
            return []              # another program is in the way, and Kite asks first
        gone = [one for one in running if one.model.id == model.id]
        free, others = self._room(free, gone), [one for one in running if one not in gone]
        gone = []
        while need["total"] > free and others:
            one = self._first_to_go(others, need, free)
            others.remove(one)
            gone.append(one)
            free = self._room(free, [one])
        return [one.model.title for one in gone]

    async def _make_room(self, model, chosen, need, anyway, by_user, still):
        """The same model with other settings leaves, Kite's own idle models make
        way, and other programs only when the user says so."""
        async def switch():
            for one in [one for one in self.running.values() if one.model.id == model.id]:
                await self.leave(one, still=still)
                if not by_user:
                    self.switches.append(time.monotonic())

        await self._look()
        if not self.card.total:
            return await switch()

        def room(ones):
            return self._room(self._spare(), ones)

        async def make_way():
            while need["total"] > self._spare() and (running := self._on_card()):
                await self._give_way(self._first_to_go(running, need, self._spare()), model, still)
                if not by_user:
                    self.switches.append(time.monotonic())

        freed = []
        while True:
            other = self.card.biggest(but=self._our_pids())
            taken = other is not None and other[1] >= BIG
            title, free = await self._called(other[0]) if taken else ("", None)
            ours = room(self._on_card())
            # One that would only like more room gets it from a neighbour that may be sent away.
            likes = ours < need["total"] and free and self.settings["free_card"] and free not in freed
            if anyway or not taken or ours >= need["least"] and not likes:   # else they would leave for nothing
                await switch()
                await make_way()
                if need["least"] <= self._spare() or anyway:
                    return
            if not taken:
                break
            if free and self.settings["free_card"] and free not in freed:
                freed.append(free)
                await self._free(free)
                still()
                continue                         # and look again at who has it now
            text = f"{title} is using {gb(other[1])}. {model.title} needs {gb(need['least'])}, and {gb(room(self._on_card()))} is left for it."
            actions = [{"do": "load", "model": model.id, "free": True, "label": f"Unload {title}'s model and load {model.title}"}] if free else [{"do": "load", "model": model.id, "label": "Try again"}]
            actions.append({"do": "load", "model": model.id, "anyway": True, "label": "Load it anyway, slower"})
            for action in actions:
                action["chosen"] = dict(chosen)      # what was asked for, which may not be what is saved
            self.troubles["card"] = {"title": f"{title} has the card", "text": text, "actions": actions, "always": bool(free)}
            self.changed()
            if not by_user and time.monotonic() - self.warned > 600:
                self.warned = time.monotonic()
                self.notify(f"{model.title} needs the card", text)
            raise Shown(f"{model.title} can't load: the graphics card is full. {text} Open Kite to make room.", code=FULL)
        # A model larger than the card may run partly from normal memory, but not nearly all of it.
        if self._spare() < min(need["least"], self.card.total) * 0.5:
            raise Problem(f"{model.title} needs {gb(need['least'])} of the card and only {gb(self._spare())} is free.{await self._who_has_it()} Close something that uses it.", code=FULL)

    async def _called(self, pid):
        """What a person would call another program on the card, and the command that has it let go of its model, if there is one."""
        unit, name = await asyncio.to_thread(program, pid)
        return next(((title, free) for known, title, free in self.kite.neighbours if known == unit), (name, None))

    async def _who_has_it(self):
        """A sentence on the other programs on the card. The card only names those that reckon on it, and not what the desktop takes."""
        other, rest = self.card.biggest(but=self._our_pids()), self.card.total - self.card.free - self._ours()
        if other and other[1] >= max(NOISE, rest // 2):
            return f" {(await self._called(other[0]))[0]} is using {gb(other[1])} of it."
        return f" Other programs, such as the desktop and the browser, are using {gb(rest)} of it." if rest >= NOISE else ""

    async def _give_way(self, one, model, still):
        """A picture or a song waits for as long as a reply takes, and a chat for a song: neither cuts the other off."""
        was = one.chosen
        await self.leave(one, patience=None if model.makes or one.model.makes else 120, still=still)
        if model.makes in MAKERS and not one.model.makes:
            self.displaced = (one.model, was)

    async def _room_to_work(self, one, still):
        """One that rests has given back what it only needs while it works, and another may have come there since.
        Then that one goes. Whether this one can work where it is."""
        await self._look()
        if self.card.total and one.on_card:          # else nobody can tell
            while (room := self._room(self._spare(), [one])) < one.work:
                if self._steps_aside(one.model):
                    await self.leave(one, still=still)
                    return False
                others = [other for other in self._on_card() if other is not one]
                if not others:
                    break                            # it may do, and what happens if not is in _start_over
                await self._give_way(self._first_to_go(others, {"total": one.work}, room), one.model, still)
            one.room = room
        still()
        return one.state == "ready" and not one.wish

    async def _start_over(self, model, broken, waits):
        """Ends that engine and has Kite's other models leave, so the next one has all the room there is, or goes by what wasn't enough.
        After the second time only when that changes anything."""
        def still():
            if self.asleep:
                raise Problem("The PC is going to sleep.")
            if waits and not waits():
                raise Problem("The app has left.")

        one, sure = self._engine(int(broken["engine"])), broken.get("sure") is True
        if self._steps_aside(model):
            await self._end_broken(one, sure)
            return
        async with self.turn:
            full = await self._end_broken(one, sure)
            if not await self._clear(model, still) and full and broken.get("times", 1) > 1 and not self._smaller(one):
                raise await self._no_room(one)

    def _engine(self, number):
        """One that runs, or has until just now."""
        return self.running.get(number) or next((one for one in self.over if one.number == number), None)

    @staticmethod
    def _smaller(one):
        """Whether there is a way to run it that needs less of the card."""
        return one.model.makes and any(way.card < one.work for way in one.model.ways)

    async def _clear(self, model, still):
        """Kite's other models leave, the one used last at the end: that is the one to come back. Gives how many there were."""
        others = sorted((one for one in self._on_card() if one.model.id != model.id), key=lambda one: one.last_used)
        for one in others:
            await self._give_way(one, model, still)
        return len(others)

    async def _end_broken(self, one, sure):
        """Whether it was the card that had no room. Without the engine's word for it (`sure`), the room there was tells."""
        if one and one.number in self.running:
            one.wish, one.had = True, one.pids()
            await one.stop()
        if not one or not one.work:
            return False
        await self._freed(one)
        return self._was_tight(one, sure)

    def _was_tight(self, one, sure):
        """Remembers with how much room this way of running it didn't work, so that it is only tried again with more."""
        room = min(one.room, self._spare())
        if not sure and (not self.card.total or room >= one.work):
            return False
        if self.card.total:
            self.tight[one.model.id, one.work] = room
        return True

    async def _more_room(self, one, still):
        """After a model found no room while it loaded: whether it is worth another try."""
        await self._freed(one)
        if one.work:
            self._was_tight(one, True)
        if self._steps_aside(one.model):
            return bool(one.work)
        return await self._clear(one.model, still) > 0 or self._smaller(one)

    async def _give_up(self, number, sure):
        """A job that had no room again. The reason in plain words, and nothing when it wasn't that."""
        one = self._engine(number)
        full = await self._end_broken(one, sure)
        self._soon_back()
        if full or one and sure:
            raise await self._no_room(one)

    async def _no_room(self, one):
        cannot = f"{one.model.title} can't {'write this down' if one.model.makes == 'transcript' else 'make this'}"
        if one.work:
            return Problem(f"{cannot}: the graphics card is too full for it.{await self._who_has_it()} Close what uses the card, or choose a smaller size.", code=FULL)
        return Problem(f"{cannot}: there isn't enough normal memory for it. Close something large, or choose a smaller size.")

    async def _free(self, command):
        try:
            run = await asyncio.create_subprocess_exec(*[os.path.expanduser(word) for word in command], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            await asyncio.wait_for(run.wait(), 20)
        except (OSError, asyncio.TimeoutError):
            pass
        before = self.card.free
        for _ in range(20):
            await self.card.look()
            if self.card.free > before + BIG:
                return
            await asyncio.sleep(0.4)

    async def _freed(self, one):
        """The card gives memory back a moment after a program ends."""
        ours = one.pids() | one.had
        for _ in range(40):
            await self.card.look()
            if not any(pid in ours for pid, _ in self.card.programs):
                return
            await asyncio.sleep(0.15)

    async def leave(self, one, patience=120, still=None):
        """Off the card, once the replies under way are finished. Without `patience` it waits for as long as they take."""
        if still:
            still()
        one.wish = True
        deadline = time.monotonic() + patience if patience else float("inf")
        try:
            while one.busy and one.state == "ready":
                if time.monotonic() > deadline:
                    raise Problem(f"{one.model.title} is still writing for another app.")
                if still:
                    still()
                await asyncio.sleep(0.1)
        except Problem:
            one.wish = False
            raise
        one.had = one.pids()
        await one.stop()
        await self._freed(one)

    async def unload(self, model=None):
        """Now, whatever it is doing. This is the user's own wish."""
        gone = []
        if not model or self.displaced and self.displaced[0].id == model.id:
            self.displaced = None
        for each in [model] if model else self.library.models:
            self.stopped[each.id] = time.monotonic()     # also for those still waiting in line
        for one in list(self.running.values()):
            if model is None or one.model.id == model.id:
                one.given_up, one.had = True, one.pids()
                self.to_door(end=one.number)
                await one.stop()
                await self._freed(one)
                gone.append(one)
        self.troubles.pop("card", None)
        self.changed()
        return gone

    def _rest(self, one):
        """Starts the clock when nobody uses it."""
        if one.busy or one.state != "ready":
            return
        self.live.pop(one.number, None)
        if one.quiet:
            one.quiet.cancel()
        minutes = int(self.settings["quiet"])
        one.quiet = self.loop.call_later(minutes * 60, lambda: self.spawn(self._leave_quietly(one))) if minutes else None
        if one.model.makes in MAKERS:
            self._soon_back()

    def _soon_back(self):
        if self.displaced and self.settings["after"] == "back":
            self.loop.call_later(1.5, lambda: self.spawn(self._bring_back()))        # the next picture may be on its way

    async def _bring_back(self):
        """The language model that made way, once nothing is being made any more."""
        if not self.displaced or self.settings["after"] != "back" or self.wanted or self.ending or any(one.busy for one in self.running.values() if one.model.makes in MAKERS):
            return
        (model, chosen), self.displaced = self.displaced, None
        if model in self.models():
            try:
                await self.ready(model, chosen)
            except Problem:
                pass                         # the window says so by itself

    async def _leave_quietly(self, one):
        if one.busy or one.state != "ready":
            return
        async with self.turn:
            if not one.busy and one.state == "ready":
                await self.leave(one)
                self.notes[one.model.id] = f"Left the card after {QUIET[self.settings['quiet']]} without a request. It comes back when an app asks."
                self.changed()

    def _ended(self, one, state, code):
        """An engine is gone, by our wish or not."""
        self.running.pop(one.number, None)
        self.over.append(one)
        if not self.ending:
            self.tell_door()
        self.live.pop(one.number, None)
        if waiting := self.measured.pop(one.number, None):
            if not waiting.done():
                waiting.set_result({})
        if state == "ready" and not self.ending and time.monotonic() - one.stopped > 20:      # some end over being stopped, and the next request starts them again
            self.failed.pop(one.model.id, None)        # said below, and better
            self.crashes.setdefault(one.model.id, []).append(time.monotonic())
            sign = f"signal {code - 128}" if code > 128 else f"code {code}"
            reason = "The graphics card ran full." if self.card.total and self.card.free < 200 << 20 else f"Its program ended with {sign}."
            self.troubles[one.model.id] = {"title": f"{one.model.title} stopped by itself", "text": reason, "actions": [{"do": "load", "model": one.model.id, "label": "Load it again"}]}
        self.changed()

    async def compare(self, model):
        """The speed of each engine this model has here, one after the other. Then all is as it was."""
        self._writes(model)
        engines_, was = [one for one in self.engines_for(model) if self.build_of(one)], any(one.model.id == model.id for one in self.running.values())
        began, found = time.monotonic(), {}
        try:
            for engine in engines_:
                if self.stopped.get(model.id, 0) > began:
                    raise Problem("The test was stopped.")
                found[engine.title] = await self.measure(model, {**self.saved(model), "engine": engine.title}, times=5)
        finally:
            if self.stopped.get(model.id, 0) < began:      # else the user wants it off the card
                if was:
                    self.spawn(self._again(model))
                else:
                    for one in [one for one in self.running.values() if one.model.id == model.id and not one.busy]:
                        await self.leave(one)
        return found

    @staticmethod
    def _writes(model):
        if model.makes:
            raise Problem(f"{model.title} doesn't write, so there is no such speed. Kite learns how long it takes from what it makes.", 400)

    async def _again(self, model):
        """On the card with the user's own choices, if it is there with others."""
        try:
            await self.ready(model, self.saved(model), by_user=True, own=True)
        except Problem:
            pass                       # the window says so by itself

    async def measure(self, model, chosen=None, times=1):
        """Has it read and write a made-up text. Gives tokens per second. Of more times it is the
        middle one: a model whose experts come and go writes one text twice as fast as another."""
        self._writes(model)
        one = await self.ready(model, chosen, by_user=True)
        if not self.door_writer:
            raise Problem("Kite isn't ready yet. Try again in a moment.")
        if one.measuring:
            raise Problem("It is being measured already.")
        one.busy, one.measuring = one.busy + 1, True
        self.changed()
        numbers = []
        try:
            for _ in range(times):
                waiting = self.measured[one.number] = self.loop.create_future()
                self.to_door(measure=one.number, socket=f"/run/kite/{one.folder.name}/e.sock", name=model.name)
                numbers.append(await asyncio.wait_for(waiting, 200))
        except asyncio.TimeoutError:
            pass
        finally:
            self.measured.pop(one.number, None)
            one.busy, one.measuring = max(0, one.busy - 1), False
            self._rest(one)
        speed, reads = (statistics.median([one.get(key) or 0 for one in numbers] or [0]) for key in ("predicted_per_second", "reads"))
        if not speed:
            raise Problem(f"{model.title} didn't answer, so there is no speed.")
        self.live.pop(one.number, None)      # it isn't a reply, so the last one's numbers stay
        rows = self.facts["speeds"].setdefault(model.id, [])
        rows[:] = [row for row in rows if row["with"] != one.chosen][-30:] + [{"with": one.chosen, "speed": round(speed, 1), "reads": round(reads)}]
        self._save_facts()
        self.changed()
        return speed

    def _save_facts(self):
        write_json(self.paths.data / "facts.json", self.facts)

    # -------------------------------------------------------------- the user

    def _sampling(self, model, engine, settings, labels):
        """What each request gets that doesn't say it itself: the user's own values first, and the maker's as far as the engine doesn't know them."""
        takes = [key for key in sampling.VALUES if engine.sampling is None or key in engine.sampling]
        makers, carried = sampling.makers(self.kite, model, labels, addons.arguments(self.kite, model, settings, labels), self._looked_up(model).get("values", {}))
        own = sampling.good(self.settings["sampling"].get(model.id) or {})
        return {"takes": takes, "makers": makers, "own": {key: own[key] for key in takes if key in own}, "carried": {key: carried[key] for key in takes if key in carried}}

    def _from(self, model):
        """Where on Hugging Face its file comes from: (repository, the model it was made from). The names of the
        user's own folders are nobody's business, so for a file in one of those only what the file itself says."""
        repo = "/".join(model.path.parent.parts[-2:]) if model.path.is_relative_to(self.paths.models) else ""
        base = re.search(r"huggingface\.co/([\w.-]+/[\w.-]+)", str(model.meta.get("general.base_model.0.repo_url", "")))
        return repo if re.fullmatch(r"[\w.-]+/[\w.-]+", repo) else "", base[1] if base else ""

    def _supported(self, kind):
        """One that Kite itself suggests. Its add-on has all its maker's values, so nothing has to be looked up."""
        return any(kind == one.kind for one in [*self.kite.suggestions, *self.kite.media_models])

    def _looked_up(self, model):
        if self._supported(model.kind):
            return {}
        found = self.facts["makers"].get(self._from(model)[0] or model.id)
        return found if isinstance(found, dict) and isinstance(found.get("values"), dict) else {}

    async def makers_values(self, model):
        """For a model from before Kite asked for them, or that the user put here."""
        repo, base = self._from(model)
        if repo and not base:
            try:
                base = (await asyncio.to_thread(hub.files, repo))["base"]
            except hub.Offline:
                raise
            except Problem:                      # a folder of the user's own, by the look of it
                pass
        found = await asyncio.to_thread(hub.recommended, repo, base) if repo or base else {"from": "", "values": {}}
        self.facts["makers"][repo or model.id] = found
        self._save_facts()
        self.changed()
        if not sampling.good(found["values"]):
            raise Problem(f"Hugging Face has no such values for {model.title}, so it goes on with llama.cpp's usual ones.", 404)

    async def _learn(self, repo, base):
        """With each download. It is no reason for that one to fail."""
        try:
            self.facts["makers"][repo] = await asyncio.to_thread(hub.recommended, repo, base)
            self._save_facts()
            self.changed()
        except (Problem, OSError):
            pass

    def _set_sampling(self, model, key, value):
        """One of the values, or with "sampling" all of them. An empty one is the maker's again. It counts from the next request."""
        own = dict(self.settings["sampling"].get(model.id) or {})
        if value.strip().lower() in ("", "default"):
            own = {} if key == "sampling" else {name: kept for name, kept in own.items() if name != key}
        elif key == "sampling":
            raise Problem("Say which one: " + ", ".join(sampling.VALUES) + ".", 400)
        else:
            own[key] = sampling.number(key, value)
        self.settings["sampling"].pop(model.id, None)
        if own:
            self.settings["sampling"][model.id] = own
        self.save()
        self.changed()

    async def set(self, model, key, label):
        """A setting. Those the engine starts with reload the model, after the reply under way."""
        if key == "sampling" or key in sampling.VALUES:
            return self._set_sampling(model, key, label)
        if key == "engine":
            return await self._set_engine(model, label)
        one = next((one for one in self.settings_of(model) if one.key == key), None)
        if not one or label not in one.labels(model):
            raise Problem(f"{model.title} has no such setting.", 404)
        self.settings["models"].setdefault(model.id, {})[key] = label
        self.save()
        self.tell_door()                         # apps ask for the context, and whether it sees pictures
        if one.args and (card := self.troubles.get("card")) and card["actions"][0]["model"] == model.id:
            self.troubles.pop("card")        # it was about the settings before
        for action in self.troubles.get(model.id, {}).get("actions", ()):
            action.get("chosen", {}).pop(key, None)      # trying again is with the new one
        self.changed()
        if one.args and any(run.model.id == model.id and run.chosen.get(key) != label for run in self.running.values()):
            # The saved choices themselves, not a copy: what is changed during the wait counts too.
            await self.ready(model, self.saved(model), by_user=True)

    async def _set_engine(self, model, title):
        """One that isn't here yet is fetched first, and until then the model runs on the one it had."""
        engine = next((one for one in self.engines_for(model) if one.title == title), None)
        if not engine:
            raise Problem(f"{model.title} has no such engine.", 404)
        if not self.build_of(engine):
            self.desk.add(model.name, engine.title, [], engine.key)        # first, as it may refuse
        self.settings["models"].setdefault(model.id, {})["engine"] = title
        for other in self.engines_for(model):
            if other is not engine and other.instead and (coming := self._coming(other.key)) and not coming.items:
                await self.desk.cancel(coming)
        self.save()
        self.needs.clear()
        self.tell_door()
        self.changed()
        if self.build_of(engine):
            await self.engine_here(model)

    async def engine_here(self, model=None):
        """An engine was chosen, or has just come: what runs on another one than it should changes over."""
        for one in list(self.running.values()):
            if (model is None or one.model.id == model.id) and one.state in ("ready", "starting") and one.engine.key != self.engine_of(one.model).key:
                await self.ready(one.model, self.saved(one.model), by_user=True, own=True)

    async def look(self, text):
        await self.card.look()
        found = await asyncio.to_thread(getting.look, text, self.kite, self.this_pc())
        if "list" not in found:
            self.found[found["repo"]] = found
            found["engine"] = self._engine_note(found["kind"])
        return getting.summary(found)

    def this_pc(self):
        """What there is for a model: all that is free, and what Kite's own would leave."""
        normal = self.pc["memory"] or {"total": memory.all_of_it(), "free": addons.free_memory(), "ours": 0}
        return fits.PC(self.card.free + self._ours() if self.card.total else 0, normal["free"] + normal["ours"], normal["total"], self.card.total)

    def _engine_note(self, kind):
        engine = self.engine_for(kind)
        build = self.build_of(engine)
        if engine.kinds and not build:
            return f"It needs {engine.title}. Kite makes that on this PC, once, in about 7 minutes." if isinstance(engine.source, Git) else f"It needs {engine.title}, which comes with it."
        if not engine.kinds and kind and build and build.kinds and kind not in build.kinds:
            return "This model is newer than your llama.cpp. Update it in Settings first."
        return ""

    async def get(self, repo, index=None, file=None):
        """`file` is what the user saw. The list itself may be another one by now."""
        def at():
            if not found or file is None:
                return found and (found["best"] if index is None else index)
            return next((i for i, size in enumerate(found["sizes"]) if size["file"] == file), None)

        found = self.found.get(repo)
        if at() is None:
            await self.look(repo)
            found = self.found.get(repo)
        if not found:
            raise Problem("That model isn't there any more.", 404)
        index = at()
        if index is None:
            raise Problem("That one isn't in the list any more. Look for it again.", 404)
        if not 0 <= index < len(found["sizes"]):
            raise Problem("There is no such size.", 404)
        size = found["sizes"][index]
        engine = self.engine_for(found["kind"])
        name = found.get("name") or re.sub(r"[\s_]+", "-", found["title"].lower())
        one = self.desk.add(name, found["title"], size["items"], None if self.build_of(engine) else engine.key)
        if not self._supported(found["kind"]):
            self.spawn(self._learn(size["items"][0]["repo"], size.get("base", "")))
        return one

    async def get_engine(self, model):
        for engine in (self.engine_of(model), self.engine_chosen(model)):
            if not self.build_of(engine):
                return self.desk.add(model.name, engine.title if engine.instead else model.title, [], engine.key)

    async def remove(self, model):
        """Out of sight at once; the file goes ten seconds later, so it can be undone."""
        if not model.makes and not any(Path(file).is_relative_to(self.paths.models) for file in model.files):
            raise Problem(f"It is in a folder of your own. Delete it there: {model.path}")
        entry = self.removed[model.id] = {"model": model, "timer": None}
        self.tell_door()
        self.changed()
        await self.unload(model)
        if self.removed.get(model.id) is entry:
            entry["timer"] = self.loop.call_later(10, lambda: self.spawn(self._delete(model)))

    def undo_remove(self, id_):
        if entry := self.removed.pop(id_, None):
            if entry["timer"]:
                entry["timer"].cancel()
            self.tell_door()
            self.changed()

    def undo_removes(self, files):
        """Someone wants these files again after all."""
        for id_ in [id_ for id_, entry in self.removed.items() if files & set(map(Path, entry["model"].files))]:
            self.undo_remove(id_)

    async def _delete(self, model):
        if entry := self.removed.get(model.id):
            entry["gone"] = True             # too late to undo
            self.changed()
        self.library.models = [other for other in self.library.models if other.id != model.id]
        # Another model may need some of the files of one that makes pictures, so those are only swept.
        sizes = {Path(file): Path(file).stat().st_size for file in (model.files if not model.makes else [model.path]) if Path(file).exists()}
        folder = Path(model.path).parent
        for file in model.files if not model.makes else ():
            Path(file).unlink(missing_ok=True)
        self.sweep(model.files if model.makes else ())
        self.sweep(filter(None, [model.pictures, model.adapter]))
        if not any("mmproj" not in file.name for file in folder.glob("*.gguf")):
            self.sweep(folder.glob("*mmproj*.gguf"))
        # What is still coming for it, such as its engine, isn't wanted any more
        # either. A new copy of a damaged file is, and so is an engine that another
        # model here needs, also one that is removed but can still be undone.
        left = [other for other in self.library.models if "gone" not in self.removed.get(other.id, {})]
        for one in list(self.desk.all.values()):
            if one.items and not any(sizes.get(self.desk.place(item)) == item["size"] for item in one.items) or not one.items and not self._runs_on(model, one.engine):
                continue
            other = next((other for other in left if self._runs_on(other, one.engine)), None) if one.engine else None
            if other and not one.items:
                if not any(one.name in (each.name, *each.also) for each in left):
                    one.name, one.title = other.name, other.title
                    self.desk.save()
                continue
            waits = any(each is not one and each.engine == one.engine and not each.paused and not each.error for each in self.desk.all.values())
            if other and not waits and not one.paused and not one.error:
                try:
                    await self.get_engine(other)
                except Problem:
                    pass                         # its page offers to get it
            await self.desk.cancel(one)
        self.settings["models"].pop(model.id, None)
        self.settings["sampling"].pop(model.id, None)
        for facts in self.facts.values():
            facts.pop(model.id, None)
        self.save()
        self._save_facts()
        self.tidy()
        await self.scan()
        self.removed.pop(model.id, None)
        self.tell_door()
        self.changed()

    def _runs_on(self, model, key):
        try:
            return any(one.key == key for one in self.engines_for(model))
        except Problem:
            return False

    def sweep(self, files):
        """Deletes those of Kite's own files that no model and no download needs."""
        used = {Path(file) for model in self.library.models for file in [*model.files, model.pictures, model.adapter] if file} | self.desk.places()
        for file in map(Path, files):
            if (file.is_relative_to(self.paths.models) or file.is_relative_to(self.paths.media)) and file not in used:
                file.unlink(missing_ok=True)

    def tidy(self):
        """Empty folders of models that are gone."""
        for folder in sorted((path for place in (self.paths.models, self.paths.media) for path in place.rglob("*") if path.is_dir()), key=lambda path: -len(path.parts)):
            try:
                folder.rmdir()
            except OSError:
                pass

    def families(self):
        """The engines that come ready-made, by the key of the first: those of one maker are updated
        together, as Strata's are. Only what is here counts, and what runs every model."""
        found = {}
        for engine in self.kite.engines:
            if isinstance(engine.source, Release) and any("*" in pattern for pattern in engine.source.files):      # without a * it is one exact version
                found.setdefault((engine.source.repo, engine.title), []).append(engine)
        found = {ones[0].key: [one for one in ones if one.kinds is None or self.build_of(one)] for ones in found.values()}
        return {key: ones for key, ones in found.items() if ones}

    def _family(self, key=""):
        found = self.families()
        key = key or next((one for one, engines_ in found.items() if engines_[0].kinds is None), "")
        if key not in found:
            raise Problem("There is no such engine here that could be updated." if key else "There is no add-on with an official engine.", 404)
        return key, found[key]

    def _versions_now(self, ones):
        return " and ".join(dict.fromkeys(self.engine_version(one.key) for one in ones))

    async def look_for_newer(self, key=""):
        """A newer version of an engine, if there is one that fits this PC: the official llama.cpp, or the one named."""
        key, ones = self._family(key)
        if (self.newer.get(key) or {}).get("step"):
            return self.newer[key]
        releases = await asyncio.to_thread(hub.get_json, f"https://api.github.com/repos/{ones[0].source.repo}/releases?per_page=20")
        if (self.newer.get(key) or {}).get("step"):       # it began in the meantime
            return self.newer[key]
        parts = []
        for engine in ones:          # a release may have files for one of them only
            best = None
            for release in releases:
                assets = {asset["name"]: asset["size"] for asset in release.get("assets", [])}
                files = [next((name for name in assets if fnmatch.fnmatch(name, pattern)), None) for pattern in engine.source.files]
                if all(files) and number(release["tag_name"]) > number(best["version"] if best else self.engine_version(engine.key)):
                    best = {"engine": engine.key, "version": release["tag_name"], "size": sum(assets[name] for name in files)}
            if best:
                parts.append(best)
        self.newer[key] = {"engine": key, "title": ones[0].title, "version": max((one["version"] for one in parts), key=number, default=""), "now": self._versions_now(ones),
                           "size": sum(one["size"] for one in parts), "step": "", "done": 0, "parts": parts}
        self.changed()
        return self.newer[key]

    async def look_for_newer_kite(self):
        """A newer release of Kite itself."""
        if not (self.kite_newer or {}).get("step"):
            self.kite_newer = await asyncio.to_thread(update.look)
            self.changed()
        return self.kite_newer

    async def get_newer_kite(self):
        """Gets it and installs it, which ends this service. The window opens again by itself."""
        newer = self.kite_newer
        if not newer or not newer["version"]:
            newer = await self.look_for_newer_kite()
        if not newer["version"] or newer["step"]:
            return newer

        def tell(_, done):
            newer["done"] = done
            self.changed_from_thread()

        newer["step"], self.stop_update = "getting", threading.Event()
        self.troubles.pop("update", None)
        try:
            new = await asyncio.to_thread(update.get, self.paths, newer, self.stop_update, tell)
            newer["step"] = "installing"
            self.changed()
            await update.install(self.paths, new)
        except BaseException as error:
            newer["step"], newer["done"] = "", 0
            if isinstance(error, Problem) and error.detail:
                self.troubles["update"] = {"title": f"Kite {newer['version']} couldn't be installed", "text": error.text, "detail": error.detail, "actions": []}
            self.changed()
            raise
        return newer

    async def get_newer(self, key=""):
        key, ones = self._family(key)
        newer = self.newer.get(key)
        if not newer or not newer["version"]:
            newer = await self.look_for_newer(key)
        if not newer["version"] or newer["step"]:
            return newer
        newer["step"] = "engine"
        before = 0
        try:
            while newer["parts"]:
                part = newer["parts"][0]

                def tell(step, done, total, before=before):
                    newer.update(step=step, done=before + done)
                    self.changed_from_thread()

                now = self.engine_version(part["engine"])
                await self.desk.engine(part["engine"], tell, threading.Event(), part["version"])
                self.settings["engines"][part["engine"]] = part["version"]
                self.settings["before"][part["engine"]] = now
                self.save()
                self._old_engines(part["engine"], keep=(part["version"], now))
                before += newer["parts"].pop(0)["size"]
        except BaseException:        # what came stays, and the rest can be tried again
            newer.update(step="", done=0, size=sum(one["size"] for one in newer["parts"]))
            self.changed()
            raise
        self.newer[key] = {"engine": key, "title": newer["title"], "version": "", "now": self._versions_now(ones), "step": "", "updated": True}
        self.changed()
        return self.newer[key]

    def previous_engine(self, key=""):
        """Back to the one before, when a new one turns out worse."""
        key, ones = self._family(key)
        for one, version in self.previous(ones).items():
            self.settings["engines"][one] = version
            self.settings["before"].pop(one)
        self.newer.pop(key, None)
        self.save()
        self.changed()

    def previous(self, ones):
        """What these engines can go back to: the versions before the last update that are still here."""
        before = {one.key: self.settings["before"].get(one.key) for one in ones}
        return {key: version for key, version in before.items() if version and version != self.settings["engines"].get(key) and version in self._versions(key)}

    def _updates(self):
        """A line in Settings for each engine that can be updated."""
        return [{"key": key, "title": ones[0].title, "version": self._versions_now([one for one in ones if self.build_of(one)]), "every": ones[0].kinds is None,
                 "previous": " and ".join(dict.fromkeys(self.previous(ones).values())), "newer": self.newer.get(key)} for key, ones in self.families().items()]

    def _old_engines(self, key, keep):
        in_use = {one.build.folder for one in self.running.values()}
        for version, folder in self._versions(key).items():
            if version not in keep and folder not in in_use:
                shutil.rmtree(folder, ignore_errors=True)

    def change(self, key, value):
        """The few settings of Kite itself."""
        if key == "quiet" and str(value) in QUIET:
            self.settings["quiet"] = str(value)
            for one in self.running.values():
                self._rest(one)
        elif key == "free_card":
            self.settings["free_card"] = bool(value)
        elif key == "network":
            if self.settings["network"] != bool(value):
                self.settings["network"] = bool(value)
                self.close_door()      # the next one listens where it should
        elif key == "key":             # for other devices: on, off, or "new" for another one
            self.settings["key"] = "" if not value else secrets.token_urlsafe(18) if value == "new" or not self.settings["key"] else self.settings["key"]
        elif key == "listen" and str(value) in LISTEN:
            self.settings["listen"] = str(value)
            for one in [one for one in self.running.values() if one.model.makes == "transcript" and not one.busy and one.state == "ready"]:
                self.spawn(self.leave(one))      # it comes back where it should
        elif key == "after" and str(value) in AFTER:
            self.settings["after"] = str(value)
            for one in self.running.values():
                self._rest(one)
        elif key == "look" and str(value) in LOOKS:
            self.settings["look"] = str(value)
        elif key == "folder_add":
            folder = Path(str(value)).expanduser()
            if not folder.is_dir():
                raise Problem("There is no such folder.", 404)
            if folder == Path.home() or folder == Path("/"):
                raise Problem("That is too much to look through. Choose the folder with the models in it.", 400)
            if str(folder) not in self.settings["folders"] and folder != self.paths.models:
                self.settings["folders"].append(str(folder))
        elif key == "folder_remove":
            self.settings["folders"] = [folder for folder in self.settings["folders"] if folder != value]
        elif key == "origin_add" and re.fullmatch(r"[a-z][a-z0-9+.-]*://[^\s/]{1,200}", str(value)):
            self.settings["origins"] = sorted({*self.settings["origins"], str(value)})
            self.refused = [one for one in self.refused if one != value]
        elif key == "origin_remove":
            self.settings["origins"] = [one for one in self.settings["origins"] if one != value]
        else:
            raise Problem("There is no such setting.", 404)
        self.save()
        self.tell_door()
        self.changed()

    # ----------------------------------------------------------------- sleep

    async def before_sleep(self):
        """Linux and the card's driver may write memory to the disk while the PC
        sleeps, so no chat may be in memory by then."""
        self.asleep = True
        self.close_door()
        for one in list(self.running.values()):
            one.given_up = True
        await asyncio.gather(*(one.stop() for one in list(self.running.values())), return_exceptions=True)
        for _ in range(100):
            if self.door is None:
                break
            await asyncio.sleep(0.05)

    def after_sleep(self):
        self.asleep = False
        self.changed()

    # --------------------------------------------------------- what is shown

    def notify(self, title, text):
        if os.environ.get("KITE_ROOT"):
            return
        try:
            subprocess.Popen(["notify-send", "--app-name=Kite", "--icon=kite", title, text], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        except OSError:
            pass

    def changed_from_thread(self):
        self.loop.call_soon_threadsafe(self.changed)

    def changed(self):
        if self.watchers and self.flush is None:
            self.flush = self.loop.call_later(0.08, self._show)

    def _show(self):
        self.flush = None
        try:
            text = json.dumps({"state": self.state()}, ensure_ascii=False)
        except Exception as error:
            self.inner.append(where(error))
            return
        if text != self.told:
            self.told = text
            for watcher in list(self.watchers):
                watcher(text)

    def state(self):
        models = [self._model(model) for model in self.models()]     # first, since this finds mistakes in add-ons
        return {
            "version": VERSION, "build": self.build, "address": f"http://127.0.0.1:{self.port}/v1", "port": self.port, "open": self.door_state == "open", "stays": self.stays, "network": self._network(),
            "card": {"name": self.card.name.replace("NVIDIA ", "").replace("GeForce ", ""), "total": self.card.total, "free": self.card.free, "ours": self._ours(),
                     "others": [{"name": name, "used": used} for name, used in self._others()]},
            **self.pc, "largest": fits.largest(self.this_pc()),
            "models": models,
            "removed": [{"id": id_, "title": entry["model"].title} for id_, entry in self.removed.items() if "gone" not in entry],
            "getting": [{**one.show(), "makes": next((each.makes for each in self.kite.media_models if each.name == one.name), "")} for one in self.desk.all.values() if one.items],
            "suggestions": [self._suggestion(one) for one in self.kite.suggestions], "studio": self._studio(),
            "troubles": self._troubles(),
            "notes": self._notes(),
            "updates": self._updates(), "kite_newer": self.kite_newer,
            "settings": {"quiet": self.settings["quiet"], "quiet_choices": QUIET, "folders": [str(self.paths.models)] + self.settings["folders"], "free_card": self.settings["free_card"],
                         "frees": [title for _, title, free in self.kite.neighbours if free and shutil.which(os.path.expanduser(free[0]))], "unreadable": [{"file": file, "why": why} for file, why in self.library.troubles],
                         "origins": self.settings["origins"], "refused": self.refused, "look": self.settings["look"], "looks": LOOKS, "after": self.settings["after"], "after_choices": list(AFTER.items()), "listen": self.settings["listen"], "listen_choices": list(LISTEN.items())},
            "engines": [{"key": one.key, "title": one.title, "version": build.version if (build := self.build_of(one)) else ""} for one in self.kite.engines],
            "addons": [{**row, "error": row["error"] or self.kite.wrong.get(row["name"], "")} for row in self.report], "addon_folder": str(self.paths.own_addons),
            "privacy": self._privacy(),
        }

    def _network(self):
        here = network.address() if self.settings["network"] else ""
        return {"on": self.settings["network"], "key": self.settings["key"], "address": f"http://{here}:{self.port}/v1" if here else "", "firewall": network.opening(self.port, here) if here else ""}

    def _our_pids(self):
        return set().union(*(one.pids() for one in self.running.values()))

    def _ours(self):
        """What Kite's models have of the card at this moment, also one that is still loading."""
        ours = self._our_pids()
        return sum(used for pid, used in self.card.programs if pid in ours)

    def _others(self):
        ours, found = self._our_pids(), {}
        for pid, used in self.card.programs:
            if pid not in ours and used >= 200 << 20:
                unit, name = program(pid)
                title = next((title for known, title, _ in self.kite.neighbours if known == unit), name)
                found[title] = found.get(title, 0) + used
        return sorted(found.items(), key=lambda one: -one[1])

    def _troubles(self):
        found = []
        if self.sandbox_trouble:
            found.append({"model": "", "title": "Kite can't lock programs in on this PC", "text": self.sandbox_trouble, "actions": []})
        if self.port_trouble:
            found.append({"model": "", "title": "Apps can't reach Kite", "text": self.port_trouble, "actions": []})
        if self.door_state not in ("", "open"):
            found.append({"model": "", "title": "Apps can't reach Kite", "text": self.door_state, "actions": []})
        return found + [{"key": key, "model": key, **value} for key, value in self.troubles.items()]

    def _notes(self):
        notes = []
        now = time.monotonic()
        if len([then for then in self.switches if now - then < 300]) >= 4:
            notes.append({"key": "switches", "text": "Apps keep asking for different models or settings, so Kite keeps reloading. Give them all the same name to stop that."})
        if self.asked_for and self.asked_for["answered"]:
            notes.append({"key": "asked", "text": f"An app asked for “{self.asked_for['called'][:60]}”, which Kite doesn't have. {self.asked_for['answered']} answered."})
        for origin in self.refused:
            notes.append({"key": origin, "text": f"{origin} tried to use Kite and was stopped.", "origin": origin})
        return notes

    def hide_note(self, key):
        if key == "switches":
            self.switches.clear()
        elif key == "asked":
            self.asked_for = None
        else:
            self.refused = [origin for origin in self.refused if origin != key]

    def _privacy(self):
        limits = sandbox.limits()
        gaps = []
        if not limits["no_swap"]:
            gaps.append("Linux may move parts of a chat to the swap file when memory runs short.")
        if not limits["no_dumps"]:
            gaps.append("If a program crashes, Linux may keep a copy of its memory.")
        if self.sleep_guard and self.sleep_guard.holds is False:
            gaps.append("Kite can't clear its memory before the PC sleeps. Stop it yourself first: systemctl --user stop kite")
        return {"gaps": gaps}

    def _suggestion(self, one):
        have = any(model.name.partition(":")[0] == one.name for model in self.models())
        free = self.card.free + self._ours()
        need = [bytes_ + (700 << 20) for _, _, bytes_, _ in one.sizes]
        fit, best = getting.advised(one, self.kite, self.this_pc())
        return {"name": one.name, "title": one.title, "by": one.by, "about": one.about, "warning": one.warning, "repo": one.repo, "have": have, "spread": one.spread,
                "best": best,
                "sizes": [{"title": title, "quant": hub.quant(place), "bytes": bytes_, "text": gb(bytes_), "note": note, "fit": fit[i], "over": max(0, need[i] - free) if free and not one.spread else 0} for i, (title, place, bytes_, note) in enumerate(one.sizes)]}

    def _studio(self):
        """The models for pictures, music and speech one can get, the one that suits this PC first, and then the best."""
        found, pc = {}, self.this_pc()
        for makes in addons.MAKES:
            models = sorted((one for one in self.kite.media_models if one.makes == makes), key=lambda one: -one.rank)
            advice = getting.advised_media(models, pc)
            level = {one.name: [fits.judge_ways(size.ways, pc) for size in one.sizes][getting.media_best(one, pc)] for one in models}
            models.sort(key=lambda one: (one.name != advice, (level[one.name] or {}).get("level") == "large", not one.advise))      # what can't run here comes last
            found[makes] = [{"name": one.name, "title": one.title, "by": one.by, "about": one.about, "makes": makes, "licence": one.licence, "warning": one.terms, "address": one.address, "edits": one.edits, "languages": one.languages, "credit": list(one.credit), "advised": one.name == advice,
                             "have": any(model.media is not None and model.media.name == one.name for model in self.models()), "best": getting.media_best(one, pc),
                             "sizes": [{"title": size.title, "quant": size.label, "bytes": size.bytes, "text": gb(size.bytes), "note": size.note, "fit": fits.judge_ways(size.ways, pc), "over": 0} for size in one.sizes]} for one in models]
        return found

    def _model(self, model):
        try:
            engine, wanted, choice = self.engine_of(model), self.engine_chosen(model), self.engines_for(model)
        except Problem:                # why not is said below
            engine = wanted = addons.Engine("", "", None)
            choice = []
        build = self.build_of(engine) if engine.source else None
        run = next((one for one in self.running.values() if one.model.id == model.id and one.state != "gone"), None)
        try:
            settings, labels, flags, need = self.plan(model)
            error = ""
        except Exception as problem:   # an add-on's mistake
            settings, labels, need, error = [], {}, {"weights": 0, "chat": 0, "total": 0, "least": 0}, problem.text if isinstance(problem, Problem) else told(problem)
        state = "off" if not run else {"starting": "loading", "ready": "ready", "leaving": "leaving"}[run.state]
        if state == "ready" and run.busy:
            state = "measuring" if run.measuring else "writing"
        if state == "ready" and run.wish:
            state = "leaving"
        spill, spread = 0, need["least"] < need["total"] and not model.makes
        if not spread and not model.makes and run and run.state == "ready" and run.on_card and run.need["total"] - run.on_card > 700 << 20:
            spill = run.need["total"] - run.on_card
        free = self.card.free + self._ours()      # Kite's other models would make way
        speeds = self.facts["speeds"].get(model.id, [])
        if len(choice) > 1:            # those from before there was a choice were the usual one's
            speeds = [{**row, "with": {"engine": choice[0].title, **row["with"]}} for row in speeds]
        rows = []
        for one in settings:
            table = [list(row) for row in one.table]
            if one.table and speeds:
                found = {row["with"].get(one.key): row["speed"] for row in speeds}
                if any(label in found for label in one.choices):
                    table.append(["Measured here"] + [f"{found[label]:.0f} tokens/s" if label in found else "–" for label in one.choices])
            needs = self._needs(model, engine, settings, labels, one) if one.args and self.card.total else {}
            rows.append({"key": one.key, "title": one.title, "help": one.help, "value": labels[one.key], "more": one.more, "table": table, "reloads": bool(one.args), "names": one.names,
                         "choices": [{"label": label, "note": one.notes.get(label, ""), "need": needs.get(label, 0), "over": max(0, needs.get(label, 0) - free)} for label in one.labels(model)]})
        if len(choice) > 1 and (settings or model.makes):
            rows.append(self._engine_row(choice, wanted, labels, speeds))
        measured = next((row["speed"] for row in reversed(speeds) if row["with"] == labels), None)
        picks, media = None, model.media
        if not error and not model.makes:
            of = self._sampling(model, engine, settings, labels)
            picks = {"from": self._looked_up(model).get("from", "") if of["carried"] else "", "known": bool(of["makers"]), "asked": bool(self._looked_up(model)),
                     "values": [{"key": key, "title": one.title, "help": one.help, "maker": f"{of['makers'].get(key, one.usual):g}", "own": f"{of['own'][key]:g}" if key in of["own"] else ""} for key in of["takes"] for one in [sampling.VALUES[key]]]}
        return {
            "makes": model.makes, **({"each": self.facts["each"].get(model.id), "fit": fits.judge_ways(model.ways, self.this_pc()), "licence": media.licence, "address": media.address, "credit": list(media.credit), "edits": media.edits, "likes": media.likes, "most": media.most, "lyrics": media.lyrics, "languages": media.languages, "on_processor": not run.need["total"] if run else model.makes == "transcript" and self.settings["listen"] == "processor"} if model.makes else {}),
            "id": model.id, "name": model.name, "also": model.also, "title": model.title, "maker": model.maker, "warning": model.warning, "scale": model.scale, "size": model.size, "bytes": model.bytes, "text": gb(model.bytes), "on_disk": model.table, "mixture": bool(model.fact("expert_count", 0)), "file": str(model.path),
            "state": state, "quiet_in": round(run.quiet.when() - self.loop.time()) if run and run.quiet else None, "note": self.notes.get(model.id, ""),
            "loading_for": round(time.monotonic() - run.started) if run and run.state == "starting" else 0, "loads_in": self.facts["loads"].get(model.id, 0),
            "last": self.speeds.get(model.id), "live": self.live.get(run.number) if run else None, "measured": measured, "failed": self.failed.get(model.id),
            "busy": run.busy if run and not run.measuring else 0, "used": self.used.get(model.id), "leaves": self._would_go(model, need) if state == "off" else [],
            "settings": rows, "sampling": picks, "running": run.chosen if run else None,
            "need": need, "spread": spread, "short": max(0, need["least"] - free) if self.card.total else 0, "spill": spill, "on_card": run.on_card if run else 0,
            "engine": {"title": engine.title, "size": engine.size, "version": build.version if build else "", "ready": bool(build), "made": isinstance(engine.source, Git),
                       "chosen": wanted.title, "here": len([one for one in choice if self.build_of(one)]),
                       "getting": coming.show() if (coming := wanted.key and (self._coming(engine.key) or self._coming(wanted.key))) else None}, "error": error, "pictures": bool(model.pictures) and (engine.llama or engine.pictures),
        }


    def _engine_row(self, choice, wanted, labels, speeds):
        """The choice of an engine, drawn like any other setting, with how fast each was here with the
        settings of now, or else with the last ones it was measured with."""
        def last(title):
            theirs = [row for row in speeds if row["with"]["engine"] == title]
            same = [row for row in theirs if all(row["with"].get(key, label) == label for key, label in labels.items() if key != "engine")]
            return (same or theirs or [{}])[-1]

        found = [last(one.title) for one in choice]
        table = [[title] + [f"{row[key]:,.0f} tokens/s" if row.get(key) else "–" for row in found] for title, key in (("Writes here", "speed"), ("Reads here", "reads")) if any(row.get(key) for row in found)]
        def note(one):
            return one.note + (f". A download of {one.size}, once" if one.size and not self.build_of(one) else "")
        return {"key": "engine", "title": "Engine", "help": "" if wanted.note else "The program that runs the model.", "value": wanted.title, "more": False, "table": table, "reloads": True, "names": False,
                "choices": [{"label": one.title, "note": note(one), "need": 0, "over": 0} for one in choice]}


def threads():
    """For what runs on the processor: half of what it has, so the PC goes on as usual."""
    return max(2, min(8, (os.cpu_count() or 4) // 2))


def number(tag):
    """b13712, v0.2.47 or master-1352-400a530 in a form that can be compared; nothing for what isn't a version."""
    found = re.fullmatch(r"(?:[bv]|master-)(\d+(?:\.\d+)*)(?:-[0-9a-f]{7,40})?", str(tag))
    return tuple(map(int, found[1].split("."))) if found else ()
