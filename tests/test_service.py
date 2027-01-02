"""The whole service, with everything real but the engine and the card."""

import asyncio
import hashlib
import json
import os
import shutil
import subprocess
import time
import types
import unittest

from world import GB, SOURCE, World, manager_module

from kite import VERSION, control, door, getting, hub, update
from kite.common import Problem


class Answering(World):
    models = ("dory", "glimmer", "small")

    async def test_lists_models_without_loading(self):
        status, found = await self.ask("/v1/models", method="GET")
        names = [row["id"] for row in found["data"]]
        self.assertEqual(status, 200)
        self.assertTrue({"dory-2.0", "dory-2.0@4", "glimmer-1.5", "glimmer-1.5@low", "tiny-thinker-1b"} <= set(names), names)
        self.assertEqual(len(self.kite.running), 0)

    async def test_apps_learn_what_a_model_can_do(self):
        async def told(name):
            status, row = await self.ask(f"/v1/models/{name}", method="GET")
            self.assertEqual(status, 200, name)
            return row
        row = await told("glimmer-1.5")
        self.assertEqual((row["id"], row["name"], row["context_length"], row["architecture"]["input_modalities"]), ("glimmer-1.5", "Glimmer 1.5", 32768, ["text"]))
        self.assertIn("Low", row["thinking"])
        self.assertIn(row, (await self.ask("/v1/models", method="GET"))[1]["data"])
        self.assertEqual([(row["id"], row["name"]) for row in (await told("glimmer-1.5@low"), await told("glimmer-1.5%40low"))], [("glimmer-1.5@low", "Glimmer 1.5 @low")] * 2)
        self.assertEqual((await told("tiny-thinker-1b"))["thinking"], ["On", "Off"])
        await self.kite.set(self.kite.model("glimmer-1.5"), "context", "64K")
        for _ in range(100):           # the door is told, which takes a moment
            if (row := await told("glimmer-1.5"))["context_length"] == 65536:
                break
            await asyncio.sleep(0.02)
        self.assertEqual(row["context_length"], 65536)
        status, found = await self.ask("/v1/models/nothing", method="GET")
        self.assertEqual(status, 404)
        self.assertIn("nothing", found["error"]["message"])
        self.assertEqual(len(self.kite.running), 0)

    async def test_pi_on_another_pc(self):
        node = shutil.which("node")
        if not node or tuple(map(int, subprocess.run([node, "--version"], capture_output=True, text=True).stdout.strip("v\n").split(".")[:2])) < (23, 6):
            self.skipTest("there is no Node here that reads TypeScript")
        await self.kite.set(self.kite.model("glimmer-1.5"), "context", "128K")
        script = f"const {{ default: start }} = await import({json.dumps((SOURCE / 'extensions/kite.ts').as_uri())}); await start({{ registerProvider: (_, one) => console.log(JSON.stringify(one.models)), on() {{}} }});"
        run = await asyncio.create_subprocess_exec(node, "--input-type=module", "-e", script, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env={**os.environ, "KITE_URL": f"http://127.0.0.1:{self.kite.port}/v1"})
        said, wrong = await asyncio.wait_for(run.communicate(), 30)
        self.assertTrue(said, wrong.decode())
        found = {one["id"]: one for one in json.loads(said)}
        self.assertEqual(set(found), {"dory-2.0", "glimmer-1.5", "tiny-thinker-1b"})
        self.assertEqual([found["glimmer-1.5"][key] for key in ("name", "contextWindow", "reasoning", "input")], ["Glimmer 1.5", 131072, True, ["text"]])

    async def test_a_short_reply_says_little_about_the_speed(self):
        await self.chat("tiny-thinker-1b")
        await self.until(lambda: self.kite.speeds)
        [one] = self.kite.running.values()

        def after(wrote, speed, read=20):
            self.kite._speed(one, {"cache_n": 1000, "prompt_n": read, "prompt_ms": 14.0, "predicted_n": wrote, "predicted_per_second": speed})
            last = self.shown("tiny-thinker-1b")["last"]
            return last["speed"], last["wrote"], last["long"]
        self.assertEqual(after(30, 236), (50.5, 40, False))      # the first one was longer
        self.assertEqual(after(60, 180), (180, 60, False))
        self.assertEqual(after(500, 147), (147, 500, True))
        self.assertEqual(after(40, 236, read=7), (147, 500, True))
        last = self.shown("tiny-thinker-1b")["last"]
        self.assertEqual((last["wait"], last["read"], last["filled"], last["room"]), (0.014, 7, 1047, 32768))        # these are the last one's
        self.assertEqual(after(120, 150), (150, 120, True))
        await self.kite.unload()
        await self.chat("tiny-thinker-1b")                       # loaded anew, maybe with other settings
        await self.until(lambda: self.shown("tiny-thinker-1b")["last"]["wrote"] == 40)

    async def test_a_request_that_fails_is_said(self):
        failed = lambda: (self.shown("tiny-thinker-1b")["failed"] or {}).get("text", "")       # noqa: E731
        status, found = await self.chat("tiny-thinker-1b", "TOOLONG")
        self.assertEqual((status, found["error"]["n_prompt_tokens"]), (400, 71204))              # the app still gets all of it
        await self.until(failed)
        self.assertEqual(failed(), "It was 71,204 tokens long, and the context has room for 32,768. Choose a longer context, or start a new chat in the app.")
        await self.chat("tiny-thinker-1b")
        await self.until(lambda: not failed())                   # it goes well again
        await self.chat("tiny-thinker-1b", "REFUSE")
        await self.until(failed)
        self.assertEqual(failed(), "llama.cpp answered /v1/chat/completions with error 400. The app was told why.")
        await self.raw(self.request(body={"model": "tiny-thinker-1b", "stream": True, "messages": "CRASH"}))
        await self.until(lambda: self.kite.troubles)
        await asyncio.sleep(0.1)
        self.assertEqual(failed(), "")                           # that is said by itself
        [one] = [await self.kite.ready(self.kite.model("tiny-thinker-1b"), by_user=True)]
        for asked, status, said in ((30000, 400, "It was 30,000 tokens long. With the reply it asked for, that is more than the 32,768"), (0, 501, "llama.cpp can't do /v1/embeddings with this model."), (0, 0, "llama.cpp broke off")):
            self.kite._heard({"failed": one.number, "path": "/v1/embeddings", "status": status, "asked": asked})
            self.assertIn(said, failed())
        await self.kite.unload()
        await self.kite.ready(self.kite.model("tiny-thinker-1b"), by_user=True)
        self.assertEqual(failed(), "")

    def test_how_engines_say_that_it_is_too_long(self):
        for said, asked in ((b'{"error":{"code":400,"message":"request (2854 tokens) exceeds the available context size (1024 tokens), try increasing it","type":"exceed_context_size_error","n_prompt_tokens":2854,"n_ctx":1024}}', 2854),
                            (b'{"error":{"message":"request exceeds the context window: prompt (70123 tokens) leaves no room to answer in the context (65536); requests are never truncated"}}', 70123),
                            (b'{"error":{"message":"prompt is too long: 9 tokens > 8 maximum; request exceeds the context window: the prompt (65000 tokens) leaves 528 of the 65536-token context"}}', 65000),
                            (b'{"error":{"message":"he said \\"n_prompt_tokens\\": 5"}}', None)):
            found = door.TOO_LONG.search(said)
            self.assertEqual(int(found[1] or found[2]) if found else None, asked, said)

    async def test_a_chat(self):
        status, found = await self.chat("dory-2.0@4", temperature=0.5, tools=[{"x": "ü\ud800"}])
        self.assertEqual((status, found["path"]), (200, "/v1/chat/completions"))
        self.assertEqual((found["body"]["temperature"], found["body"]["tools"]), (0.5, [{"x": "ü\ud800"}]))
        self.assertEqual(found["body"]["chat_template_kwargs"], {"enable_thinking": True})
        self.assertIn("dory2.num_loops=int:4,dory2.recurrent_kv_cache_mode=str:per_loop", found["flags"])
        self.assertEqual(found["reach"], [])      # the engine can neither write nor connect
        self.assertFalse([name for name in found["env"] if name.startswith(("KITE", "XDG", "DBUS"))])
        self.assertNotIn("Access-Control-Allow-Origin", self.head)
        await self.until(lambda: self.kite.speeds)
        self.assertEqual(next(iter(self.kite.speeds.values()))["speed"], 50.5)

    async def test_effort(self):
        for name, sent, wanted in (("dory-2.0", "none", {"enable_thinking": False}), ("dory-2.0", "low", {"enable_thinking": True, "medium_effort": True}), ("dory-2.0", "high", {"enable_thinking": True}),
                                   ("tiny-thinker-1b", "none", {"enable_thinking": False})):
            _, found = await self.chat(name, reasoning_effort=sent)
            self.assertEqual(found["body"]["chat_template_kwargs"], wanted, (name, sent))
        for sent, wanted in (("none", "low"), ("minimal", "low"), ("medium", "medium"), ("xhigh", "xhigh"), ("max", "xhigh"), ("odd", "high")):
            _, found = await self.chat("glimmer-1.5", reasoning_effort=sent)
            self.assertEqual(found["body"]["reasoning_effort"], wanted, sent)
        self.assertEqual((await self.chat("glimmer-1.5"))[1]["body"]["reasoning_effort"], "high")
        self.assertEqual((await self.chat("glimmer-1.5@low"))[1]["body"]["reasoning_effort"], "low")

    async def test_names(self):
        self.assertEqual((await self.chat("tiny-thinker-1b"))[0], 200)
        status, found = await self.chat("gpt-4o")
        self.assertIn("tiny-thinker-1b", found["flags"])     # whatever is loaded
        self.assertEqual(self.kite.asked_for["called"], "gpt-4o")
        status, found = await self.chat("glimer-1.5")
        self.assertEqual(status, 404)
        self.assertIn("glimmer-1.5", found["error"]["message"])
        self.assertEqual(len(self.kite.running), 1)

    async def test_plain_name_takes_what_is_loaded(self):
        await self.chat("dory-2.0@4")
        first = next(iter(self.kite.running))
        await self.chat("dory-2.0")
        self.assertEqual(list(self.kite.running), [first])
        await self.chat("dory-2.0@3")
        self.assertNotEqual(list(self.kite.running), [first])

    async def test_several_on_the_card_and_making_room(self):
        await self.chat("tiny-thinker-1b")
        await self.chat("dory-2.0")
        self.assertEqual(len(self.kite.running), 2)          # they fit together
        await self.chat("glimmer-1.5")
        self.assertEqual([one.model.name for one in self.kite.running.values()], ["tiny-thinker-1b", "glimmer-1.5"])

    async def test_many_at_once_load_once(self):
        found = await asyncio.gather(*(self.chat("dory-2.0") for _ in range(12)))
        self.assertEqual([status for status, _ in found], [200] * 12)
        self.assertEqual(self.kite.count, 1)

    async def test_settings_reload_and_last(self):
        await self.chat("dory-2.0")
        model = self.kite.model("dory-2.0")
        await self.kite.set(model, "loops", "3")
        self.assertIn("dory2.num_loops=int:3,dory2.recurrent_kv_cache_mode=str:per_loop", (await self.chat("dory-2.0"))[1]["flags"])
        count = self.kite.count
        await self.kite.set(model, "thinking", "Off")
        self.assertEqual((await self.chat("dory-2.0"))[1]["body"]["chat_template_kwargs"], {"enable_thinking": False})
        self.assertEqual(self.kite.count, count)
        self.assertEqual(json.loads(self.paths.settings.read_text())["models"][model.id], {"loops": "3", "thinking": "Off"})

    async def test_other_places(self):
        for path in ("/v1/embeddings", "/tokenize", "/v1/messages", "/v1/responses", "/chat/completions"):
            status, found = await self.ask(path, {"model": "tiny-thinker-1b", "input": "x"})
            self.assertEqual((status, found["path"].removeprefix("/v1")), (200, path.removeprefix("/v1")))
        for path in ("/slots", "/props", "/v1/stream", "/v1/streams/lookup", "/lora-adapters", "/tools", "/cors-proxy", "/v1/chat/completions/control", "/metrics", "//v1/chat/completions"):
            self.assertEqual((await self.ask(path, {}))[0], 404, path)
            self.assertEqual((await self.ask(path, method="GET"))[0], 404, path)
        self.assertEqual((await self.ask("/health", method="GET"))[0], 200)

    async def test_only_some_headers_go_on(self):
        _, found = await self.ask(body={"model": "tiny-thinker-1b"}, X_Conversation_Id="7", Authorization="Bearer key", Cookie="a=b", Referer="x")
        self.assertEqual(set(found["headers"]), {"host", "connection", "content-type", "content-length"})

    async def test_uploads_go_through_as_they_are(self):
        body = b"--b\r\nContent-Disposition: form-data; name=\"file\"\r\n\r\n\x00\xff\r\n--b--\r\n"
        status, found = await self.ask("/v1/audio/transcriptions", body, Content_Type="multipart/form-data; boundary=b")
        self.assertEqual((status, found["headers"]["content-length"], found["headers"]["content-type"]), (200, str(len(body)), "multipart/form-data; boundary=b"))

    async def test_chunked_requests(self):
        body = json.dumps({"model": "tiny-thinker-1b", "n": 7}).encode()
        data = self.request(body=None, Content_Length=None, Transfer_Encoding="chunked") + b"5\r\n" + body[:5] + b"\r\n%x;x=y\r\n" % len(body[5:]) + body[5:] + b"\r\n0\r\n\r\n"
        answer = await self.raw(data)
        self.assertEqual(json.loads(answer.partition(b"\r\n\r\n")[2])["body"]["n"], 7)

    async def test_a_stream_and_its_speed(self):
        answer = await self.raw(self.request(body={"model": "tiny-thinker-1b", "stream": True, "messages": "SLOW"}))
        self.assertTrue(answer.endswith(b"data: [DONE]\n\n\r\n0\r\n\r\n"))
        self.assertEqual(answer.count(b'"delta"'), 60)
        await self.until(lambda: self.kite.speeds)

    async def test_measuring(self):
        self.assertEqual(await self.kite.measure(self.kite.model("dory-2.0")), 50.5)
        state = next(one for one in self.kite.state()["models"] if one["name"] == "dory-2.0")
        self.assertEqual((state["measured"], state["state"]), (50.5, "ready"))
        self.assertIn(["Measured here", "–", "50 tokens/s", "–", "–"], next(one["table"] for one in state["settings"] if one["key"] == "loops"))
        self.assertEqual((state["last"], state["used"], state["busy"]), (None, None, 0))      # it wasn't a reply, nor an app
        await self.chat("dory-2.0")
        await self.until(lambda: self.kite.speeds)
        self.kite.speeds[self.kite.model("dory-2.0").id]["wrote"] = 7
        await self.kite.measure(self.kite.model("dory-2.0"))
        self.assertEqual(self.shown("dory-2.0")["last"]["wrote"], 7)     # still the reply's own

    def shown(self, name):
        return next(one for one in self.kite.state()["models"] if one["name"] == name)

    async def test_who_makes_way_is_said_before_it_happens(self):
        await self.chat("tiny-thinker-1b")
        await self.chat("dory-2.0")
        self.assertEqual((self.shown("glimmer-1.5")["leaves"], self.shown("dory-2.0")["leaves"]), (["Dory 2.0"], []))
        await self.chat("glimmer-1.5")
        self.assertEqual([one.model.name for one in self.kite.running.values()], ["tiny-thinker-1b", "glimmer-1.5"])
        self.assertEqual(self.shown("dory-2.0")["leaves"], ["Glimmer 1.5"])
        await self.kite.unload(self.kite.model("glimmer-1.5"))
        self.card.others = [(1, 13 * GB)]                    # another program is in the way: Kite asks first
        await self.card.look()
        self.assertEqual(self.shown("dory-2.0")["leaves"], [])
        self.assertIn("card is full", (await self.chat("dory-2.0"))[1]["error"]["message"])
        self.assertEqual(len(self.kite.running), 1)

    async def test_what_each_choice_needs(self):
        model = self.kite.model("dory-2.0")
        rows = {one["key"]: one["choices"] for one in self.shown("dory-2.0")["settings"]}
        needs = [one["need"] for one in rows["context"]]
        self.assertEqual(needs, sorted(set(needs)))
        for one in rows["context"]:
            need = self.kite.plan(model, {"context": one["label"]})[3]["least"]
            self.assertEqual((one["need"], one["over"]), (need, max(0, need - self.card.free)))
        self.assertEqual({one["need"] for one in rows["thinking"]}, {0})        # makes no difference
        before = self.shown("dory-2.0")["need"]["total"]
        await self.kite.set(model, "loops", "4")
        rows = {one["key"]: one["choices"] for one in self.shown("dory-2.0")["settings"]}
        self.assertGreater(self.shown("dory-2.0")["need"]["total"], before)
        self.assertGreater(rows["context"][-1]["need"], needs[-1])              # not what it was with other loops

    async def test_requests_under_way_and_the_last_one(self):
        talks = [asyncio.create_task(self.chat("tiny-thinker-1b", "SLOW", stream=True)) for _ in range(3)]
        await self.until(lambda: self.shown("tiny-thinker-1b")["busy"] == 3)
        self.assertEqual(self.shown("tiny-thinker-1b")["state"], "writing")
        await asyncio.gather(*talks)
        await self.until(lambda: self.shown("tiny-thinker-1b")["busy"] == 0)
        self.assertLess(abs(self.shown("tiny-thinker-1b")["used"] - time.time()), 10)
        await self.kite.unload()
        self.assertTrue(self.shown("tiny-thinker-1b")["used"])                  # also off the card

    async def test_the_pc_itself(self):
        await self.chat("tiny-thinker-1b")
        await self.kite.look_at_pc()
        state = self.kite.state()
        self.assertTrue(0 < state["memory"]["free"] < state["memory"]["total"], state["memory"])
        self.assertTrue(1 << 20 < state["memory"]["ours"] < GB, state["memory"])       # a small Python
        disk = state["disk"]
        self.assertEqual(disk["models"], sum(model.bytes for model in self.kite.models()))
        self.assertEqual(disk["room"], max(0, disk["free"] - disk["spare"]))
        self.kite.desk._keep(getting.Getting({"name": "x", "title": "X", "paused": True, "items": [{"repo": "a/b", "path": "x.gguf", "name": "x.gguf", "size": GB, "sha256": ""}]}))
        part = self.paths.models / "a/b/x.gguf.part"
        part.parent.mkdir(parents=True)
        part.write_bytes(b"x" * 1000)
        await self.kite.look_at_pc()
        disk = self.kite.state()["disk"]
        self.assertEqual(disk["room"], max(0, disk["free"] - disk["spare"] - GB + 1000))       # what is still coming needs its place

    def release(self, version, says=None, **more):
        """One on a GitHub that is only made up, with a real archive."""
        inside, packed = self.root / f"kite-{version}", self.root / f"kite-{version}.{update.KIND}"
        for name, text in (("kite/__init__.py", f'VERSION = "{says or version}"\n'), ("bin/install", "#!/bin/sh\n")):
            (inside / name).parent.mkdir(parents=True, exist_ok=True)
            (inside / name).write_text(text)
        shutil.make_archive(str(self.root / f"kite-{version}"), "zip" if update.KIND == "zip" else "gztar", self.root, inside.name)
        data = packed.read_bytes()
        found = {"tag_name": f"v{version}", "body": "Words\n- One is new.\n- Two is better.\r\n", "assets": [
            {"name": packed.name, "size": len(data), "digest": "sha256:" + hashlib.sha256(data).hexdigest(), "browser_download_url": f"https://github.com/lemon274/kite/releases/download/v{version}/{packed.name}"}]}
        found["assets"][0].update(more)

        def fetch(url, path, size, sha256, stop, tell):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
            tell("getting", size)
            return path
        for name, new in (("get_json", lambda url, seconds=30: found), ("fetch", fetch)):
            self.addCleanup(setattr, hub, name, getattr(hub, name))
            setattr(hub, name, new)

    async def test_which_kite_is_newer(self):
        first, second = (int(part) for part in VERSION.split("."))
        for version, newer in ((VERSION, False), ("0.9", False), (f"{first}.{second}.1", True), (f"{first}.{second + 9}", True), (f"{first + 1}.0", True)):
            self.release(version)
            self.assertEqual(bool((await self.kite.look_for_newer_kite())["version"]), newer, version)
        self.assertEqual(self.kite.state()["kite_newer"]["news"], ["One is new.", "Two is better."])
        for more in ({"digest": None}, {"digest": "sha256:12"}, {"name": "other"}, {"browser_download_url": "https://github.com/someone/kite/releases/download/v99.0/x"}):
            self.release("99.0", **more)
            with self.assertRaisesRegex(Problem, "aren't complete"):
                await self.kite.look_for_newer_kite()

        def none(url, seconds=30):
            raise Problem("It isn't there.", 404)
        hub.get_json = none
        self.assertEqual((await self.kite.look_for_newer_kite())["version"], "")

    async def test_installing_a_newer_kite(self):
        done = []

        async def install(paths, new):
            done.append((self.kite.state()["kite_newer"]["step"], (new / "bin/install").exists(), new.name))
            raise Problem("It didn't work.", detail="the last words")
        self.addCleanup(setattr, update, "install", update.install)
        update.install = install
        self.release("99.0")
        with self.assertRaises(Problem):
            await self.kite.get_newer_kite()
        self.assertEqual(done, [("installing", True, "kite-99.0")])
        self.assertEqual((self.kite.kite_newer["step"], self.kite.troubles["update"]["detail"]), ("", "the last words"))      # it can be tried again
        self.release("99.1", says="1.0")
        self.kite.kite_newer = None
        with self.assertRaisesRegex(Problem, "isn't the version"):
            await self.kite.get_newer_kite()
        self.assertEqual(len(done), 1)

        # The Kite that starts after it says how it went, once.
        wanted = update.folder(self.paths) / "wanted"
        for version, here in (("99.0", False), (VERSION, True)):
            wanted.write_text(version)
            self.assertEqual((update.outcome(self.paths), update.outcome(self.paths)), ((version, here), None))

    async def test_the_colours(self):
        self.kite.change("look", "light")
        self.assertEqual((self.kite.state()["settings"]["look"], json.loads(self.paths.settings.read_text())["look"]), ("light", "light"))
        self.assertRaises(Problem, self.kite.change, "look", "pink")


class Strangers(World):
    """Web pages, and requests made to be read in two ways."""
    models = ("small",)

    async def test_web_pages(self):
        body = {"model": ""}
        for headers in ({"Origin": "https://example.com"}, {"Origin": "null"}, {"Origin": "http://localhost.example.com"}, {"Origin": "chrome-extension://abc"}, {"Sec-Fetch-Site": "cross-site"},
                        {"Host": "example.com"}, {"Host": f"127.0.0.1.example.com:{self.kite.port}"}, {"Host": "127.0.0.1:1"}, {"Host": None}):
            self.assertEqual((await self.ask(body=body, **headers))[0], 403, headers)
            self.assertNotIn("Access-Control", self.head)
        self.assertEqual(len(self.kite.running), 0)
        self.assertIn("https://example.com", self.kite.refused)
        self.kite.change("origin_add", "https://example.com")
        await asyncio.sleep(0.1)
        self.assertEqual((await self.ask(body=body, Origin="https://example.com"))[0], 200)

    async def test_apps_made_like_web_pages(self):
        for origin in ("app://obsidian.md", "http://localhost:3000", "http://127.0.0.1:5173", "file://", "vscode-webview://x1", "tauri://localhost"):
            self.assertEqual((await self.ask(body={}, Origin=origin))[0], 200, origin)
            self.assertIn(f"Access-Control-Allow-Origin: {origin}", self.head)
            status, _ = await self.ask(method="OPTIONS", Origin=origin, Access_Control_Request_Headers="authorization, content-type")
            self.assertEqual(status, 204)
            self.assertIn("Access-Control-Allow-Headers: authorization, content-type", self.head)
        self.assertEqual((await self.ask(method="OPTIONS", Origin="https://example.com"))[0], 403)

    async def test_a_request_inside_a_request(self):
        inner = self.request(body={"model": ""})
        outer = self.request(body=inner, Origin="https://example.com", Content_Type="text/plain")
        answer = await self.raw(outer + inner)
        self.assertEqual(answer.count(b"HTTP/1.1"), 1)
        self.assertTrue(answer.startswith(b"HTTP/1.1 403"))
        self.assertEqual(len(self.kite.running), 0)
        answer = await self.raw(self.request("/health", method="GET") + inner)
        self.assertEqual((answer.count(b"HTTP/1.1"), len(self.kite.running)), (1, 0))

    async def test_two_lengths(self):
        host = f"Host: 127.0.0.1:{self.kite.port}\r\n".encode()
        for middle in (b"Content-Length: 5\r\nTransfer-Encoding: chunked\r\n", b"Content-Length: 5\r\nContent-Length: 6\r\n", b"Content-Length: +5\r\n", b"Transfer-Encoding: gzip, chunked\r\n", b"Content-Length: 5\nX: y\r\n"):
            answer = await self.raw(b"POST /v1/completions HTTP/1.1\r\n" + host + middle + b"\r\n0\r\n\r\n")
            self.assertTrue(answer.startswith(b"HTTP/1.1 400"), (middle, answer[:80]))
        self.assertTrue((await self.raw(b"POST /v1/completions HTTP/1.0\r\n" + host + b"\r\n")).startswith(b"HTTP/1.1 505"))
        self.assertTrue((await self.raw(b"GET / HTTP/1.1\r\n" + host + b"X: " + b"a" * 70000 + b"\r\n\r\n")).startswith(b"HTTP/1.1 431"))
        self.assertTrue((await self.raw(self.request(body=b"", Content_Length=200 << 20))).startswith(b"HTTP/1.1 413"))
        self.assertEqual((await self.ask(body=b"not json"))[0], 400)
        self.assertEqual((await self.ask(body=b"[" * 100000))[0], 400)

    async def test_the_control_socket_is_private(self):
        line = control.Control(self.kite)
        await line.start()
        self.assertEqual(os.stat(self.paths.control).st_mode & 0o777, 0o600)
        self.assertEqual(os.stat(self.paths.run).st_mode & 0o777, 0o700)
        line.server.close()


class Trouble(World):
    models = ("dory", "small", "slowly", "broken")

    async def test_a_model_that_does_not_load(self):
        status, found = await self.chat("broken-9b")
        self.assertEqual(status, 503)
        self.assertIn("newer than this version of llama.cpp", found["error"]["message"])
        self.assertIn("unknown model architecture", str(self.kite.troubles))
        self.assertEqual((await self.chat("tiny-thinker-1b"))[0], 200)

    async def test_crashes(self):
        for i in range(3):
            answer = await self.raw(self.request(body={"model": "dory-2.0", "x": "CRASH"}))
            self.assertFalse(answer.endswith(b"0\r\n\r\n"))   # it must not look finished
            await self.until(lambda: not self.kite.running)
        self.assertIn("stopped by itself", str(self.kite.troubles))
        status, found = await self.chat("dory-2.0")
        self.assertEqual(status, 503)
        self.assertIn("three times", found["error"]["message"])
        await self.kite.ready(self.kite.model("dory-2.0"), by_user=True)
        self.assertEqual((await self.chat("dory-2.0"))[0], 200)

    async def slow(self, model):
        reader, writer = await asyncio.open_connection("127.0.0.1", self.kite.port)
        writer.write(self.request(body={"model": model, "x": "SLOW"}))
        await reader.readuntil(b"w3")
        return reader, writer

    async def test_unloading_while_it_writes(self):
        reader, writer = await self.slow("dory-2.0")
        began = time.monotonic()
        await self.kite.unload()
        self.assertLess(time.monotonic() - began, 2)
        with self.assertRaises((ConnectionError, AssertionError)):
            rest = await reader.read(-1)
            assert rest.endswith(b"0\r\n\r\n")
        self.assertEqual((self.kite.running, self.kite.troubles), ({}, {}))
        self.assertEqual(list(self.paths.running.iterdir()), [])
        writer.close()

    async def test_an_app_that_leaves_frees_the_model(self):
        _, writer = await self.slow("dory-2.0")
        [one] = self.kite.running.values()
        self.assertEqual(one.busy, 1)
        writer.close()
        await self.until(lambda: one.busy == 0, 1.5)

    async def test_an_app_that_leaves_while_it_loads(self):
        _, writer = await asyncio.open_connection("127.0.0.1", self.kite.port)
        writer.write(self.request(body={"model": "slowly-2b"}))
        await self.until(lambda: self.kite.running)
        writer.close()
        [one] = self.kite.running.values()
        await self.until(lambda: one.state == "ready")
        await asyncio.sleep(0.2)
        self.assertEqual(one.busy, 0)

    async def test_another_model_waits_for_the_reply(self):
        self.card.total = 10 * GB
        reader, writer = await self.slow("dory-2.0")
        asking = asyncio.create_task(self.chat("slowly-2b"))
        rest = await reader.read(-1)
        self.assertTrue(rest.endswith(b"0\r\n\r\n"))
        self.assertEqual((await asking)[0], 200)
        self.assertEqual([one.model.name for one in self.kite.running.values()], ["slowly-2b"])
        writer.close()

    async def test_stopping_a_load(self):
        asking = asyncio.create_task(self.chat("slowly-2b"))
        await self.until(lambda: self.kite.running)
        await asyncio.sleep(0.3)
        await self.kite.unload()
        self.assertIn("stopped", (await asking)[1]["error"]["message"])
        self.assertEqual((self.kite.running, self.kite.troubles), ({}, {}))

    async def test_it_says_so_right_after_the_pc_started_too(self):
        begun = time.monotonic()
        manager_module.time = types.SimpleNamespace(**{**vars(time), "monotonic": lambda: time.monotonic() - begun + 30})
        self.addCleanup(setattr, manager_module, "time", time)
        self.card.others = [(os.getpid(), 12 * GB)]
        self.assertEqual((await self.chat("dory-2.0"))[0], 503)
        self.assertEqual(len(self.told), 1)

    async def test_the_card_is_taken(self):
        self.card.others = [(os.getpid(), 12 * GB)]
        status, found = await self.chat("dory-2.0")
        self.assertEqual(status, 503)
        self.assertIn("graphics card is full", found["error"]["message"])
        self.assertEqual((len(self.told), self.kite.troubles["card"]["actions"][-1]["anyway"]), (1, True))
        await self.chat("dory-2.0")
        self.assertEqual(len(self.told), 1)              # said once, not each time
        await self.kite.ready(self.kite.model("dory-2.0"), by_user=True, anyway=True)
        self.assertEqual(((await self.chat("dory-2.0"))[0], self.kite.troubles), (200, {}))

    async def test_quiet(self):
        await self.chat("dory-2.0")
        [one] = self.kite.running.values()
        await self.until(lambda: one.quiet)
        self.assertGreater(one.quiet.when() - self.kite.loop.time(), 800)
        await self.kite._leave_quietly(one)
        self.assertEqual(self.kite.running, {})
        self.assertIn("Left the card", str(self.kite.notes))
        self.assertEqual((await self.chat("dory-2.0"))[0], 200)

    async def test_sleep(self):
        reader, writer = await self.slow("dory-2.0")
        [one] = self.kite.running.values()
        inside, door = one.inside, self.kite.door.pid
        await self.kite.before_sleep()
        for pid in (inside, door):
            self.assertFalse(os.path.exists(f"/proc/{pid}") and "Z" not in open(f"/proc/{pid}/stat").read().split(")")[1][:3])
        self.kite.after_sleep()
        await self.until(lambda: self.kite.door_state == "open" and self.kite.door)
        self.assertEqual((await self.chat("dory-2.0"))[0], 200)
        writer.close()

    async def test_the_door_comes_back(self):
        self.kite.door.kill()
        await self.kite.door.wait()
        for _ in range(5):                   # what was inside it ends a moment later, and may still take a connection along
            if (status := (await self.chat("dory-2.0"))[0]):
                break
        self.assertEqual(status, 200)

    async def test_removing_and_undoing(self):
        model = self.kite.model("tiny-thinker-1b")
        await self.kite.remove(model)
        self.assertNotIn("tiny-thinker-1b", str((await self.ask("/v1/models", method="GET"))[1]))
        self.kite.undo_remove(model.id)
        await asyncio.sleep(0.1)
        self.assertEqual((await self.chat("tiny-thinker-1b"))[0], 200)
        await self.kite.remove(model)
        await self.kite._delete(model)
        self.assertFalse(model.path.exists() or model.path.parent.exists())


HOOKS = """
def setup(kite):
    kite.on_request(look)
    kite.setting("shout", "Shout", {"No": 0, "Yes": 1}, request=shout, engine=None)
def look(request):
    text = str(request.body.get("messages"))
    if "MAKE-ERROR" in text:
        request.body["ruined"] = True
        int(text)
    if "MAKE-LATE" in text:
        import time; time.sleep(9)
    request.body["seen"] = True
def shout(on, request):
    if "SHOUT-ERROR" in str(request.body):
        raise KeyError(str(request.body))
    request.body["shout"] = on
"""


class NothingStays(World):
    """A marker goes through every way a request can go wrong. It may turn up nowhere."""
    models = ("dory", "small", "broken")
    addons = {"hooks": HOOKS}

    async def test_add_on_errors_do_not_stop_a_request(self):
        status, found = await self.chat("dory-2.0", "fine")
        self.assertEqual((status, found["body"]["seen"], found["body"]["shout"]), (200, True, 0))
        for word in ("MAKE-ERROR", "MAKE-LATE", "MAKE-LATE", "SHOUT-ERROR"):
            status, found = await self.chat("dory-2.0", word)
            self.assertEqual((status, found["body"].get("ruined")), (200, None), word)
        self.assertIn("hooks.py", next(row["error"] for row in self.kite.report if row["name"] == "hooks"))

    async def test_nothing_is_kept(self):
        mark = "my-secret-7391"
        for word in ("", "REFUSE ", "TOOLONG ", "CRASH ", "MAKE-ERROR ", "SHOUT-ERROR ", "SLOW "):
            await self.chat("dory-2.0", word + mark)
        await self.until(lambda: not any(one.busy for one in self.kite.running.values()))
        await self.chat("broken-9b", mark)
        await self.ask(body=b'{"model": "dory-2.0", "x": ' + mark.encode())
        await self.ask(body={"model": "dory-2.0", "messages": mark, "chat_template_kwargs": mark, "reasoning": mark})
        await self.raw(self.request(body=mark.encode() + b"\r\n", Transfer_Encoding="chunked", Content_Length=None))
        reader, writer = await asyncio.open_connection("127.0.0.1", self.kite.port)
        writer.write(self.request(body={"model": "dory-2.0", "x": "SLOW " + mark}))
        await asyncio.sleep(0.5)
        writer.close()
        await self.kite.unload()
        await asyncio.sleep(0.2)
        everything = json.dumps(self.kite.state()) + str(vars(self.kite)) + str(self.told)
        for path in self.root.rglob("*"):
            if path.is_file() and path.suffix != ".gguf":
                everything += path.read_text(errors="replace")
        self.assertNotIn(mark, everything)


if __name__ == "__main__":
    unittest.main()
