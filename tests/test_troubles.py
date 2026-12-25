"""What goes wrong when several things happen at once, or an add-on has a mistake."""

import asyncio
import hashlib
import json
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from world import GB, World, gguf

from kite import engines, hub
from kite.common import write_json


class AtOnce(World):
    models = ("dory", "glimmer", "small", "slowly")

    async def slow(self, model):
        reader, writer = await asyncio.open_connection("127.0.0.1", self.kite.port)
        writer.write(self.request(body={"model": model, "x": "SLOW"}))
        await reader.readuntil(b"w3")
        return reader, writer

    def names(self):
        return sorted(one.model.name for one in self.kite.running.values())

    async def test_nothing_loads_while_the_pc_goes_to_sleep(self):
        self.card.total = 10 * GB
        _, writer = await self.slow("dory-2.0")
        waiting = [asyncio.create_task(self.chat("slowly-2b")) for _ in range(2)]
        await asyncio.sleep(0.3)
        await asyncio.wait_for(self.kite.before_sleep(), 5)
        await asyncio.sleep(2)
        self.assertEqual(self.kite.running, {})
        await asyncio.gather(*waiting)
        self.kite.after_sleep()
        await self.until(lambda: self.kite.door_state == "open")
        self.assertEqual((await self.chat("dory-2.0"))[0], 200)
        writer.close()

    async def test_a_new_door_gets_no_old_answers(self):
        await asyncio.sleep(5.1)       # a door that ends younger than this is started again more slowly
        first = asyncio.create_task(self.chat("slowly-2b"))
        await self.until(lambda: self.kite.running)
        await self.kite.reload_addons()
        await self.until(lambda: self.kite.door_state == "")
        await self.until(lambda: self.kite.door_state == "open")
        status, found = await self.chat("tiny-thinker-1b")
        self.assertEqual((status, found["flags"][found["flags"].index("--alias") + 1]), (200, "tiny-thinker-1b"))
        await asyncio.wait([first])
        await self.until(lambda: all(one.busy == 0 and one.quiet for one in self.kite.running.values()))

    async def test_an_answer_for_no_door_leaves_nothing_busy(self):
        asking = asyncio.create_task(self.chat("slowly-2b"))
        await self.until(lambda: self.kite.running)
        await asyncio.sleep(1)
        self.kite.door.kill()
        [one] = self.kite.running.values()
        await self.until(lambda: one.state == "ready")
        await self.until(lambda: self.kite.door_state == "open")
        await asyncio.wait([asking])
        self.assertEqual((one.busy, bool(one.quiet)), (0, True))

    async def test_unloading_at_any_moment_of_a_start(self):
        model = self.kite.model("tiny-thinker-1b")
        for i in range(14):
            loading = asyncio.create_task(self.kite.ready(model))
            await asyncio.sleep(i * 0.002)
            await asyncio.wait_for(self.kite.unload(), 5)
            await asyncio.wait([loading])
            loading.exception()
            await asyncio.wait_for(self.kite.unload(), 5)
            self.assertEqual(self.kite.running, {}, i)
        await asyncio.sleep(0.2)
        mine = [pid for pid in filter(str.isdigit, os.listdir("/proc")) if self.reads(pid).find(str(self.paths.running).encode()) >= 0 and b"llama-server" in self.reads(pid)]
        self.assertEqual(mine, [])

    @staticmethod
    def reads(pid):
        try:
            with open(f"/proc/{pid}/cmdline", "rb") as file:
                return file.read()
        except OSError:
            return b""

    async def test_unload_counts_for_everyone_in_line(self):
        asking = [asyncio.create_task(self.chat("slowly-2b")) for _ in range(3)]
        await self.until(lambda: self.kite.running)
        await asyncio.sleep(0.3)
        await self.kite.unload()
        self.assertEqual([status for status, _ in await asyncio.gather(*asking)], [503] * 3)
        self.assertEqual(self.kite.running, {})
        self.assertEqual((await self.chat("slowly-2b"))[0], 200)

    async def test_an_idle_model_makes_way_before_one_that_writes(self):
        self.card.total = 12 * GB
        reader, writer = await self.slow("dory-2.0")
        await self.chat("tiny-thinker-1b")
        began = time.monotonic()
        self.assertEqual((await self.chat("slowly-2b"))[0], 200)
        self.assertLess(time.monotonic() - began, 2.6)
        self.assertEqual(self.names(), ["dory-2.0", "slowly-2b"])
        self.assertTrue((await reader.read(-1)).endswith(b"0\r\n\r\n"))
        writer.close()

    async def test_nobody_makes_way_for_nothing(self):
        await self.chat("tiny-thinker-1b")
        self.card.others = [(os.getpid(), 11 * GB)]
        status, found = await self.chat("dory-2.0")
        self.assertEqual((status, self.names()), (503, ["tiny-thinker-1b"]))
        self.assertIn("graphics card is full", found["error"]["message"])

    async def test_a_setting_changed_while_others_make_way(self):
        self.card.total = 10 * GB
        _, writer = await self.slow("slowly-2b")
        dory = self.kite.model("dory-2.0")
        asking = asyncio.create_task(self.chat("dory-2.0"))
        await asyncio.sleep(0.3)
        await self.kite.set(dory, "loops", "3")
        await self.kite.set(dory, "loops", "4")
        self.assertIn("num_loops=int:4", str((await asking)[1]["flags"]))
        writer.close()

    async def test_no_model_is_loaded_for_an_app_that_left(self):
        self.card.total = 10 * GB
        reader, writer = await self.slow("dory-2.0")
        _, other = await asyncio.open_connection("127.0.0.1", self.kite.port)
        other.write(self.request(body={"model": "slowly-2b"}))
        await asyncio.sleep(0.4)
        other.close()
        await reader.read(-1)
        await asyncio.sleep(0.5)
        self.assertEqual((self.names(), self.kite.count), (["dory-2.0"], 1))
        writer.close()

    async def test_room_that_kites_own_models_would_give(self):
        await self.chat("dory-2.0")
        shown = {one["name"]: one for one in self.kite.state()["models"]}
        self.assertEqual((shown["glimmer-1.5"]["short"], self.kite.state()["card"]["ours"]), (0, self.card.programs[0][1]))

    async def test_a_model_larger_than_the_card(self):
        gguf(self.paths.models / "someone/Vast-90B-GGUF/Vast-90B-Q4_K_M.gguf", "llama", 40 * GB, block_count=4, embedding_length=256, context_length=131072, **{"attention.head_count": 4})
        await self.kite.scan()
        self.assertEqual((await self.chat("vast-90b"))[0], 200)

    async def test_going_back_after_two_updates(self):
        made = []

        async def install(paths, engine, stop, tell, chosen=""):
            made.append(chosen)
            here = paths.engines / "llama-b13712"
            there = paths.engines / f"{engine.key}-{chosen}"
            there.mkdir()
            (there / "llama-server").write_bytes((here / "llama-server").read_bytes())
            (there / "llama-server").chmod(0o755)
            write_json(there / "kite.json", {**json.loads((here / "kite.json").read_text()), "version": chosen})

        nova = self.paths.engines / "llama-nova-0123456789"
        nova.mkdir()
        write_json(nova / "kite.json", {"version": "0123456789", "program": "x"})
        real, engines.install = engines.install, install
        self.addCleanup(setattr, engines, "install", real)
        answers = iter(("b13800", "b13900"))
        real_json, hub.get_json = hub.get_json, lambda url, seconds=30: [{"tag_name": next(answers), "assets": [{"name": name.replace("*", "x"), "size": 5} for name in self.kite.engine_by_key("llama").source.files]}]
        self.addCleanup(setattr, hub, "get_json", real_json)
        for wanted in ("b13800", "b13900"):
            await self.kite.look_for_newer()
            await self.kite.get_newer()
            self.assertEqual(self.kite.engine_version("llama"), wanted)
        self.assertTrue(nova.exists())
        self.assertFalse((self.paths.engines / "llama-b13712").exists())
        self.assertEqual(self.kite.state()["previous"], "b13800")
        self.kite.previous_engine()
        self.assertEqual((self.kite.engine_version("llama"), self.kite.state()["previous"]), ("b13800", ""))
        self.assertEqual((await self.chat("tiny-thinker-1b"))[0], 200)
        # A later Kite that names a newer one goes on with what is here.
        self.kite.engine_by_key("llama").source.tag = "b14000"
        self.assertEqual(self.kite.engine_version("llama"), "b13900")
        self.assertEqual((await self.chat("tiny-thinker-1b"))[0], 200)


MISTAKES = {
    "one": "def setup(kite):\n    kite.setting('a', 'A', [1, 2], models=lambda model: model.fact('expert_count') > 0)\n",
    "two": "def setup(kite):\n    kite.setting('b', 'B', [1, 2], args=lambda v, model: {'--x': {'dory2': 1}[model.kind]})\n",
    "three": "def setup(kite):\n    kite.setting('c', 'C', [1, 2], offers=lambda v, model: v > None)\n",
    "four": "def setup(kite):\n    kite.flags(None, lambda model, chosen: 1 / 0)\n    kite.memory(None, lambda model, chosen, tokens: 1 / 0)\n",
    "five": "def setup(kite):\n    kite.setting('fine', 'Fine', ['x'], engine=None)\n",
    "llama": "def setup(kite)\n",
    "date": "import datetime\ndef setup(kite):\n    kite.on_request(look)\ndef look(request):\n    request.body['when'] = datetime.datetime.now()\n",
    "leave": "import sys\ndef setup(kite):\n    kite.on_request(look)\ndef look(request):\n    if 'LEAVE' in str(request.body): sys.exit(3)\n",
    "other": "def setup(kite):\n    kite.on_request(look)\ndef look(request):\n    if request.body.get('model') == 'coder': request.body['model'] = 'dory-2.0@3'\n",
}


class Mistakes(World):
    """The README promises that a mistake in an add-on never stops Kite."""
    models = ("dory", "small")
    addons = MISTAKES

    def errors(self):
        return {row["name"]: row["error"] for row in self.kite.state()["addons"]}

    async def test_each_is_named_and_the_rest_goes_on(self):
        door = self.kite.door.pid
        self.assertEqual((await self.chat("dory-2.0", "LEAVE"))[0], 200)
        status, found = await self.chat("tiny-thinker-1b")
        self.assertEqual((status, "when" in found["body"]), (200, False))
        await asyncio.sleep(0.1)
        found = self.errors()
        for name in ("one", "two", "three", "four", "date", "leave", "llama"):
            self.assertTrue(found[name], name)
        self.assertIn("Kite's own is used", found["llama"])
        self.assertIn("isn't JSON", found["date"])
        self.assertEqual([found[name] for name in ("five", "other", "dory", "glimmer")], [""] * 4)
        self.assertEqual(self.kite.door.pid, door)
        self.assertIn("fine", [one["key"] for one in self.kite.state()["models"][0]["settings"]])
        await self.kite.reload_addons()

    async def test_an_add_on_may_give_a_model_another_name(self):
        status, found = await self.chat("coder")
        self.assertIn("num_loops=int:3", str(found["flags"]))


OWN = """
from kite.addons import Git
def setup(kite):
    kite.engine("mine", "Mine", Git("https://example.com/x.git", "%s"), kinds=["dory2"], command=lambda model, socket, flags: flags["--nothing"])
""" % ("0123456789" * 4)


class OwnEngine(World):
    models = ("dory", "small")
    addons = {"mine": OWN}

    async def test_one_that_can_not_start(self):
        self.assertEqual(self.kite.engine_for("dory2").key, "mine")
        folder = self.paths.engines / "mine-0123456789"
        folder.mkdir()
        write_json(folder / "kite.json", {"version": "0123456789", "program": "x"})
        for _ in range(2):
            status, found = await asyncio.wait_for(self.chat("dory-2.0"), 5)
            self.assertEqual(status, 503)
            self.assertIn("KeyError", found["error"]["message"])
        self.assertEqual((await self.chat("tiny-thinker-1b"))[0], 200)
        await asyncio.wait_for(self.kite.unload(), 5)


class Shop(BaseHTTPRequestHandler):
    """Hugging Face, for as many files as a test needs."""
    files, slow, asked = {}, {}, []

    def do_GET(self):
        shop = type(self)
        shop.asked.append(self.path)
        data = shop.files.get(self.path)
        time.sleep(shop.slow.get(self.path, 0))
        self.send_response(200 if data else 404)
        self.send_header("Content-Length", str(len(data or b"")))
        self.end_headers()
        try:
            self.wfile.write(data or b"")
        except OSError:
            pass

    def log_message(self, *_):
        pass


class Getting(World):
    models = ("small",)

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.shop = ThreadingHTTPServer(("127.0.0.1", 0), Shop)
        self.shop.daemon_threads = True
        threading.Thread(target=self.shop.serve_forever, daemon=True).start()
        self.addCleanup(self.shop.server_close)
        self.addCleanup(self.shop.shutdown)
        Shop.files, Shop.slow, Shop.asked = {}, {}, []
        real, hub.link = hub.link, lambda repo, commit, path: f"http://127.0.0.1:{self.shop.server_port}/{repo}/{path}"
        self.addCleanup(setattr, hub, "link", real)
        real_room, hub.room_for = hub.room_for, lambda folder, count: folder.stat()
        self.addCleanup(setattr, hub, "room_for", real_room)

    def item(self, repo, name, kind="llama", size=6000, slow=0, there=True):
        data = gguf(self.root / "made" / repo / name, kind, size, block_count=2, context_length=8192).read_bytes()
        if there:
            Shop.files[f"/{repo}/{name}"] = data
        Shop.slow[f"/{repo}/{name}"] = slow
        return {"repo": repo, "commit": "abc", "path": name, "name": name, "size": len(data), "sha256": hashlib.sha256(data).hexdigest()}

    async def done(self):
        await self.until(lambda: not self.kite.desk.all, 12)

    async def test_the_name_told_is_the_real_one(self):
        self.kite.desk.add("tiny-thinker-1b", "Tiny Thinker 1B", [self.item("someone/Tiny-Thinker-1B-GGUF", "Tiny-Thinker-1B-Q4_K_M.gguf")], None)
        await self.done()
        self.assertEqual(self.told[-1], ("Tiny Thinker 1B is ready", "Apps can use it with the name tiny-thinker-1b:q4_k_m."))

    async def test_getting_what_was_just_removed(self):
        self.kite.desk.add("new-3b", "New 3B", [item := self.item("a/New-3B-GGUF", "New-3B-Q8_0.gguf")], None)
        await self.done()
        model = self.kite.model("new-3b")
        await self.kite.remove(model)
        self.kite.desk.add("new-3b", "New 3B", [item], None)
        await self.done()
        self.assertEqual((self.kite.removed, self.kite.model("new-3b").path.exists()), ({}, True))

    async def test_removing_one_while_another_begins(self):
        self.kite.desk.add("new-3b", "New 3B", [self.item("a/New-3B-GGUF", "New-3B-Q8_0.gguf", slow=1)], None)
        await asyncio.sleep(0.4)
        await self.kite._delete(self.kite.model("tiny-thinker-1b"))
        await self.done()
        self.assertEqual([model.name for model in self.kite.models()], ["new-3b"])

    async def test_two_makers_with_one_file_name(self):
        self.kite.desk.add("same-3b", "Same 3B", [self.item("a/Same-3B-GGUF", "Same-3B-Q8_0.gguf", there=False)], None)
        await self.until(lambda: self.told)
        self.kite.desk.add("same-3b", "Same 3B", [self.item("b/Same-3B-GGUF", "Same-3B-Q8_0.gguf")], None)
        await self.until(lambda: len(self.kite.desk.all) == 1)
        self.kite.desk.add("same-3b", "Same 3B", [self.item("c/Same-3B-GGUF", "Same-3B-Q8_0.gguf", size=6100)], None)
        await self.until(lambda: len(self.kite.desk.all) == 1)
        self.assertEqual({model.name for model in self.kite.models()}, {"tiny-thinker-1b", "same-3b", "same-3b:q8_0-c"})

    async def test_cancelling_leaves_nothing_behind(self):
        items = [self.item("a/Big-70B-GGUF", "Big-70B-Q8_0-00001-of-00002.gguf"), self.item("a/Big-70B-GGUF", "Big-70B-Q8_0-00002-of-00002.gguf", slow=1.5)]
        one = self.kite.desk.add("big-70b", "Big 70B", items, None)
        await self.until(lambda: self.kite.desk.place(items[0]).exists())
        await self.kite.desk.cancel(one)
        self.assertFalse((self.paths.models / "a").exists())
        self.assertEqual((self.kite.desk.all, self.told), ({}, []))

    async def test_pictures_go_with_the_last_model_that_uses_them(self):
        extra = "mmproj-Muse-Glimmer-1.5-30B-INT4.gguf"
        one = self.kite.kite.suggestions[1]
        for place, size in (("Muse-Glimmer-1.5-30B-INT4-Q4_K.gguf", 9000), ("unsloth/Muse-Glimmer-1.5-30B-GGUF/Muse-Glimmer-1.5-30B-UD-Q2_K_XL.gguf", 6000)):
            repo = "/".join(place.split("/")[:2]) if "/" in place else one.repo
            self.kite.desk.add("glimmer-1.5", "Glimmer 1.5", [self.item(repo, place.split("/")[-1], "muse-glimmer", size), self.item(one.repo, extra, "clip", slow=0.5)], None)
        await self.done()
        pictures = self.paths.models / one.repo / extra
        first, second = sorted((model for model in self.kite.models() if model.kind == "muse-glimmer"), key=lambda model: -model.bytes)
        self.assertEqual((first.pictures, second.pictures), (pictures, pictures))
        await self.kite._delete(first)
        self.assertTrue(pictures.exists())
        await self.kite._delete(second)
        self.assertFalse(pictures.parent.exists())

    async def test_a_file_that_is_no_model(self):
        item = self.item("a/Odd-3B-GGUF", "Odd-3B-Q8_0.gguf")
        data = b"nothing" * 1000
        Shop.files["/a/Odd-3B-GGUF/Odd-3B-Q8_0.gguf"] = data
        self.kite.desk.add("odd-3b", "Odd 3B", [{**item, "size": len(data), "sha256": ""}], None)
        await self.done()
        self.assertIn("can't be used", self.told[-1][0])
        self.assertEqual(len(self.kite.state()["settings"]["unreadable"]), 1)

    async def test_two_that_wait_for_one_engine(self):
        going, begun = asyncio.Event(), []

        async def install(paths, engine, stop, tell, chosen=""):
            begun.append(engine.key)
            tell("building", 30, 100)
            while not going.is_set():
                if stop.is_set():
                    raise hub.Stopped
                await asyncio.sleep(0.05)
            (paths.engines / "dory-c7a2009584/away.json").rename(paths.engines / "dory-c7a2009584/kite.json")

        real, engines.install = engines.install, install
        self.addCleanup(setattr, engines, "install", real)
        real_tools, engines.missing_tools = engines.missing_tools, lambda source: []
        self.addCleanup(setattr, engines, "missing_tools", real_tools)
        (self.paths.engines / "dory-c7a2009584/kite.json").rename(self.paths.engines / "dory-c7a2009584/away.json")
        desk = self.kite.desk
        first, second = (desk.add(f"x-{n}", f"X {n}", [self.item(f"a/X-{n}B-GGUF", f"X-{n}B-Q8_0.gguf", "dory2")], "dory") for n in (1, 2))
        await self.until(lambda: second.what == "here" and second.step == "building")
        self.assertEqual((begun, second.step_done), (["dory"], 30))
        await self.kite.scan()
        shown = next(one for one in self.kite.state()["models"] if one["name"] == "x-1b")
        self.assertEqual(shown["engine"]["getting"]["engine"]["step"], "building")
        await asyncio.wait_for(desk.pause(second), 1.5)
        desk.start(second)
        pausing = asyncio.create_task(desk.pause(second))
        await asyncio.sleep(0)
        desk.start(second)                       # pressed while it is still ending
        await pausing
        await self.until(lambda: not second.paused and second.step == "building")
        await desk.pause(first)                  # then the other one makes it
        await self.until(lambda: len(begun) == 2)
        going.set()
        await self.until(lambda: list(desk.all) == [first.id])

    async def test_an_engine_waits_for_the_connection_as_well(self):
        tries = []

        async def install(paths, engine, stop, tell, chosen=""):
            tries.append(1)
            if len(tries) < 2:
                raise hub.Offline()

        real, engines.install = engines.install, install
        self.addCleanup(setattr, engines, "install", real)
        one = self.kite.desk.add("tiny", "Tiny", [], "llama")
        (self.paths.engines / "llama-b13712/kite.json").unlink()
        await self.until(lambda: one.step == "waiting")
        await self.done()
        self.assertEqual((len(tries), one.error), (2, ""))


class Names(World):
    async def test_names_from_files(self):
        for path, name in (("a/Mistral-7B-Instruct-v0.3-Q4_K_M.gguf", "mistral-7b-instruct-v0.3"), ("a/Qwen_Qwen3-14B-Q8_0.gguf", "qwen3-14b"), ("b/Qwen3-14B-Q4_K_M.gguf", "qwen3-14b:q4_k_m"),
                           ("c/Qwen3-14B-Q4_K_M.gguf", "qwen3-14b:q4_k_m-x"), ("d/meta-llama_Llama-3.3-70B-Q8_0.gguf", "llama-3.3-70b"), ("d/Meta-Llama-3-8B-Q8_0.gguf", "llama-3-8b")):
            gguf(self.paths.models / "x" / path, "llama", 9000 if "Q8" in path else 5000)
        self.kite.settings["folders"] = [str(self.paths.models / "x/a")]
        await self.kite.scan()
        self.assertEqual(sorted(model.name for model in self.kite.models()), sorted(["mistral-7b-instruct-v0.3", "qwen3-14b", "qwen3-14b:q4_k_m", "qwen3-14b:q4_k_m-x", "llama-3.3-70b", "llama-3-8b"]))
