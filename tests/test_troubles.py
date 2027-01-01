"""What goes wrong when several things happen at once, or an add-on has a mistake."""

import asyncio
import hashlib
import json
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

from world import GB, SOURCE, World, gguf, manager_module

from kite import addons, engines, fits, getting, hub
from kite.addons import Git, Release
from kite.common import Paths, Problem, write_json
from kite.control import Control
from kite.manager import Manager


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
        self.assertEqual([(one["key"], one["version"], one["previous"]) for one in self.kite.state()["updates"]], [("llama", "b13900", "b13800")])
        self.kite.previous_engine()
        self.assertEqual((self.kite.engine_version("llama"), self.kite.state()["updates"][0]["previous"]), ("b13800", ""))
        self.assertEqual((await self.chat("tiny-thinker-1b"))[0], 200)
        # A later Kite that names a newer one goes on with the one the user went back to.
        self.kite.engine_by_key("llama").source.tag = "b14000"
        self.assertEqual(self.kite.engine_version("llama"), "b13800")
        self.assertEqual((await self.chat("tiny-thinker-1b"))[0], 200)
        # The same when going back comes after it.
        self.kite.settings["engines"]["llama"], self.kite.settings["before"]["llama"] = "b13900", "b13800"
        self.assertEqual(self.kite.engine_version("llama"), "b13900")
        self.kite.previous_engine()
        self.assertEqual(self.kite.engine_version("llama"), "b13800")

    async def test_unloading_just_as_it_gets_ready(self):
        model, real = self.kite.model("tiny-thinker-1b"), engines.Running.get

        async def get(one, path):
            found = await real(one, path)
            if found is not None:
                leaving.append(asyncio.create_task(self.kite.unload()))
                await asyncio.sleep(0)
            return found

        engines.Running.get, leaving = get, []
        self.addCleanup(setattr, engines.Running, "get", real)
        with self.assertRaisesRegex(Exception, "was stopped"):
            await self.kite.ready(model)
        await asyncio.gather(*leaving)
        self.assertEqual((self.kite.running, self.kite.crashes, self.kite.state()["troubles"]), ({}, {}, []))

    async def test_a_model_stays_when_its_new_setting_does_not_fit(self):
        dory = self.kite.model("dory-2.0")
        await self.chat("dory-2.0@1")
        room = self.kite.plan(dory, {"loops": "1"})[3]["total"]
        self.card.others = [(os.getpid(), self.card.total - room - (100 << 20))]
        self.assertGreater(self.kite.plan(dory, {"loops": "4"})[3]["total"], room + (100 << 20))
        self.assertEqual((await self.chat("dory-2.0@4"))[0], 503)
        self.assertEqual((self.names(), (await self.chat("dory-2.0@1"))[0], self.kite.count), (["dory-2.0"], 200, 1))
        self.card.others = []
        self.assertEqual(((await self.chat("dory-2.0@4"))[0], self.names()), (200, ["dory-2.0"]))
        self.card.total = 0           # a card that tells nothing
        self.assertEqual(((await self.chat("dory-2.0@1"))[0], self.names()), (200, ["dory-2.0"]))

    async def test_the_buttons_for_a_setting_that_does_not_fit(self):
        control, dory = Control(self.kite), self.kite.model("dory-2.0")
        await control.do({"do": "set", "model": dory.id, "key": "loops", "value": "1"})
        await self.chat("dory-2.0")
        room = self.kite.plan(dory, {"loops": "1"})[3]["total"]

        async def loops():
            return next(part for part in (await self.chat("dory-2.0"))[1]["flags"] if "num_loops" in part).split("num_loops=int:")[1][0]

        def card():
            return next((one for one in self.kite.state()["troubles"] if one["key"] == "card"), None)

        self.card.others = [(os.getpid(), self.card.total - room - (100 << 20))]
        with self.assertRaisesRegex(Problem, "graphics card is full"):
            await control.do({"do": "set", "model": dory.id, "key": "loops", "value": "4"})
        self.assertEqual((await loops(), self.kite._model(dory)["running"]["loops"]), ("1", "1"))
        await control.do({"do": "set", "model": dory.id, "key": "loops", "value": "1"})     # never mind, then
        self.assertIsNone(card())
        with self.assertRaisesRegex(Problem, "graphics card is full"):
            await control.do({"do": "set", "model": dory.id, "key": "loops", "value": "4"})
        await control.do(card()["actions"][-1])
        self.assertEqual((await loops(), card()), ("4", None))
        # The same when it was an app that asked.
        self.card.others = []
        await control.do({"do": "set", "model": dory.id, "key": "loops", "value": "1"})
        self.card.others = [(os.getpid(), self.card.total - room - (100 << 20))]
        self.assertEqual((await self.chat("dory-2.0@3"))[0], 503)
        await control.do(card()["actions"][-1])
        self.assertEqual((await loops(), card(), self.names()), ("3", None, ["dory-2.0"]))

    async def test_trying_again_is_with_the_new_setting(self):
        control, dory, real = Control(self.kite), self.kite.model("dory-2.0"), engines.Running.start

        async def start(one, *about):
            if one.flags["--ctx-size"] > 40000:
                one.folder = self.paths.running / "x"
                raise Problem("The graphics card is too full for it.")
            await real(one, *about)

        engines.Running.start = start
        self.addCleanup(setattr, engines.Running, "start", real)
        await control.do({"do": "set", "model": dory.id, "key": "context", "value": "128K"})
        with self.assertRaisesRegex(Problem, "too full"):
            await control.do({"do": "load", "model": dory.id, "chosen": {"context": "128K"}})
        await control.do({"do": "set", "model": dory.id, "key": "context", "value": "8K"})
        [trouble] = self.kite.state()["troubles"]
        await control.do(trouble["actions"][0])
        [one] = self.kite.running.values()
        self.assertEqual((one.chosen["context"], self.kite.state()["troubles"]), ("8K", []))

    async def test_a_load_is_with_the_settings_that_are_shown(self):
        control, dory = Control(self.kite), self.kite.model("dory-2.0")

        async def load():
            await control.do({"do": "load", "model": dory.id})
            [one] = self.kite.running.values()
            return one.chosen["loops"], one.number

        await self.chat("dory-2.0@4")
        self.assertEqual(await load(), ("2", 2))                   # its default, though nobody ever chose it
        self.assertEqual((await self.chat("dory-2.0"))[0], 200)
        self.kite.settings["models"][dory.id] = {"loops": "8"}     # from an add-on that has changed since
        self.assertEqual((await load(), await load()), (("2", 2), ("2", 2)))
        self.card.others = [(os.getpid(), 14 * GB)]
        await self.kite.unload()
        self.assertEqual((await self.chat("dory-2.0"))[0], 503)
        await control.do({"do": "set", "model": dory.id, "key": "thinking", "value": "Off"})      # not about the card
        self.assertEqual([one["key"] for one in self.kite.state()["troubles"]], ["card"])

    async def test_another_program_lets_go_for_a_large_model(self):
        gguf(self.paths.models / "someone/Vast-90B-GGUF/Vast-90B-Q4_K_M.gguf", "llama", 20 * GB, block_count=4, embedding_length=256, context_length=131072, **{"attention.head_count": 4})
        await self.kite.scan()
        self.kite.settings["free_card"] = True
        asked = []

        async def free(command):
            asked.append(command)
            self.card.others = self.card.others[1:]
            await self.card.look()

        self.kite._free = free
        real, manager_module.program = manager_module.program, lambda pid: {1: ("example.service", "x"), 2: ("", "Blender")}[pid]
        self.kite.kite.neighbour("example.service", "Another app", "example unload")
        self.addCleanup(setattr, manager_module, "program", real)
        await self.chat("tiny-thinker-1b")
        self.card.others = [(1, 6 * GB), (2, 3 * GB)]
        status, found = await self.chat("vast-90b")
        self.assertEqual((status, len(asked), self.names()), (503, 1, ["tiny-thinker-1b"]))
        self.assertIn("Blender is using 3.0 GB", found["error"]["message"])       # not the one that left
        self.card.others = [(1, 6 * GB)]
        self.assertEqual((await self.chat("vast-90b"))[0], 200)
        self.assertEqual((len(asked), self.names()), (2, ["vast-90b"]))
        self.kite._free = lambda command: asyncio.sleep(0)                         # one that doesn't let go
        self.card.others = [(1, 6 * GB)]
        await self.kite.unload()
        status, found = await asyncio.wait_for(self.chat("vast-90b"), 5)
        self.assertEqual(status, 503)
        self.assertIn("Another app is using 6.0 GB", found["error"]["message"])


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


ODD = {     # what is declared or given back is of the wrong kind
    "keys": "def setup(kite):\n    kite.setting('n', 'N', {8: 'a', 16: 'b'}, names=True, request=lambda v, r: None)\n",
    "source": "def setup(kite):\n    kite.engine('nova', 'Nova', 'https://github.com/x/y', kinds=['llama'])\n",
    "sizes": "def setup(kite):\n    kite.suggest('x', 'X', repo='a/b', sizes=[('Best', 'X-1-Q8_0.gguf', 8000000000)])\n",
    "sizes2": "def setup(kite):\n    kite.suggest('x', 'X', repo='a/b', sizes=[('Best', 'X-1-Q8_0.gguf', '8 GB', 'note')])\n",
    "repo": "def setup(kite):\n    kite.suggest('x', 'X', repo='b', sizes=[('Best', 'X-1-Q8_0.gguf', 8, 'note')])\n",
    "notes": "def setup(kite):\n    kite.setting('o', 'O', ['x', 'y'], notes=['x', 'y'])\n",
    "table": "def setup(kite):\n    kite.setting('p', 'P', ['x', 'y'], table=5)\n",
    "row": "def setup(kite):\n    kite.setting('q', 'Q', ['x', 'y'], table=[None])\n",
    "none": "def setup(kite):\n    kite.setting('r', 'R', [])\n",
    "listed": "def setup(kite):\n    kite.setting('jinja', 'Jinja', ['On', 'Off'], args=lambda v, m: ['--jinja'])\n",
    "number": "def setup(kite):\n    kite.setting('kv', 'KV', ['1', '2'], args=lambda v, m: {'--override-kv': 5})\n",
    "context": "def setup(kite):\n    kite.setting('context', 'Context', ['little', 'much'], args=lambda v, m: {'--ctx-size': v})\n",
    "options": "def setup(kite):\n    kite.setting('cool', 'Cool', ['x'], request={'temperature': 0.2})\n",
    "hook": "def setup(kite):\n    kite.on_request({'temperature': 0.2})\n",
    "named": "def setup(kite):\n    kite.setting('named', 'Named', ['x'], names=lambda model: True)\n",
    "stems": "def setup(kite):\n    kite.suggest('x', 'X', repo='a/b', sizes=[('Best', 'X-1-Q8_0.gguf', 8, None)], stems=None, extra=None, about=None)\n",
    "short": "def setup(kite):\n    kite.setting('lock', 'Lock', {'On': True, 'Off': False}, args=lambda on, m: on and {'--mlock': True})\n    kite.flags(None, lambda m, chosen: m.fact('expert_count', 0) and {'--x': 1})\n    kite.flags(None, lambda m, chosen: [])\n",
    "sums": "def setup(kite):\n    kite.setting('batch', 'Batch', ['256', '512'], args=lambda v, m: {'--ubatch-size': v})\n    kite.flags(['llama'], lambda m, chosen: {'--ctx-size': 65536 / 2 + 0.0})\n",
    "dotted": "from kite.addons import Git\ndef setup(kite):\n    kite.engine('nova-1.5', 'Nova', Git('https://example.com/x.git', '%s'), kinds=['nova'])\n" % ("0123456789" * 4),
    "slash": "from kite.addons import Git\ndef setup(kite):\n    kite.engine('../nova', 'Nova', Git('https://example.com/x.git', '%s'), kinds=['nova'])\n" % ("0123456789" * 4),
    "maker": "def setup(kite):\n    kite.flags(None, lambda model, chosen: '--x')\n",
    "path": "import pathlib\ndef setup(kite):\n    kite.setting('path', 'Path', ['x'], help=pathlib.Path('/x'), notes={'x': None}, table=[['a', 1]])\n",
    "single": "def setup(kite):\n    kite.setting('single', 'Single', ['x'], models='llama')\n    kite.neighbour('x.service', 'X', 'x-control unload')\n",
}


class Odd(World):
    models = ("dory", "small")
    addons = ODD

    async def test_nothing_of_the_wrong_kind_stops_anything(self):
        for name in ("dory-2.0", "tiny-thinker-1b"):
            self.assertEqual((await self.chat(name))[0], 200, name)
        state = json.loads(json.dumps(self.kite.state()))
        errors = {row["name"]: row["error"] for row in state["addons"]}
        self.assertEqual({name for name, error in errors.items() if error}, set(ODD) - {"keys", "path", "single", "named", "stems", "short", "sums", "dotted"})
        settings = {one["name"]: {row["key"]: row for row in one["settings"]} for one in state["models"]}
        self.assertEqual([one["label"] for one in settings["dory-2.0"]["n"]["choices"]], ["8", "16"])
        self.assertIn("loops", settings["dory-2.0"])
        self.assertIn("context", settings["tiny-thinker-1b"])       # Kite's own, in place of the wrong one
        self.assertEqual((settings["tiny-thinker-1b"]["path"]["table"], settings["tiny-thinker-1b"]["path"]["choices"][0]["note"]), ([["a", "1"]], ""))
        flags = (await self.chat("tiny-thinker-1b"))[1]["flags"]
        self.assertEqual([flags[flags.index(name) + 1] for name in ("--ubatch-size", "--ctx-size")], ["256", "32768"])
        self.assertIn("--mlock", flags)
        self.assertEqual(state["suggestions"][-1]["about"], "")
        self.assertEqual(self.kite.engine_for("nova").key, "nova-1.5")
        self.assertEqual(("single" in settings["tiny-thinker-1b"], "single" in settings["dory-2.0"]), (True, False))
        self.assertEqual([one.error for one in self.kite.desk.all.values()], [])
        self.assertEqual(self.kite.kite.neighbours[-1][2], ["x-control", "unload"])


class Stuck(World):
    """Files that end the program that loads them, or never let it go on."""
    models = ("dory",)

    async def test_they_are_left_out_until_they_change(self):
        guard, own = self.paths.run / "loading-addon", self.paths.own_addons
        script = f"import sys; sys.path.insert(0, {str(SOURCE)!r})\nfrom kite import addons\nfrom kite.common import Paths\np = Paths()\nkite, report = addons.load(p, p.run / 'loading-addon')\nprint(sorted(row['name'] for row in report if row['stuck']), [one.key for one in kite.engines])"

        async def start():
            run = await asyncio.create_subprocess_exec("/usr/bin/python3", "-B", "-c", script, stdout=asyncio.subprocess.PIPE)
            return (await run.communicate())[0].decode().strip(), run.returncode

        rest = [one.key for one in self.kite.kite.engines if one.key != "dory"]
        (own / "dory.py").write_text("import os; os._exit(7)\n")
        (own / "zed.py").write_text("def setup(kite): pass\n")
        self.assertEqual((await start())[1], 7)
        for _ in range(3):
            self.assertEqual(await start(), (f"['dory'] {['dory', *rest]}", 0))
        (own / "yes.py").write_text("import os; os._exit(8)\n")
        self.assertEqual((await start())[1], 8)
        for _ in range(2):
            self.assertEqual(await start(), (f"['dory', 'yes'] {['dory', *rest]}", 0))
        # The door leaves them out as well.
        await self.kite.reload_addons()
        await self.until(lambda: self.kite.door_state == "")
        await self.until(lambda: self.kite.door_state == "open")
        self.assertIn("num_loops=int:4", str((await self.chat("dory-2.0@4"))[1]["flags"]))
        self.assertIn("Kite's own is used", next(row["error"] for row in self.kite.state()["addons"] if row["name"] == "dory"))
        later = time.time() + 5
        for name in ("dory", "yes"):
            (own / f"{name}.py").write_text("def setup(kite): pass\n")
            os.utime(own / f"{name}.py", (later, later))
        self.assertEqual(await start(), (f"[] {rest}", 0))
        self.assertFalse(guard.exists())


class Reading(World):
    addons = {name: f"import time\ntime.sleep(0.3)\ndef setup(kite): kite.setting('{name}', 'X', ['old'])\n" for name in ("one", "two")}

    async def test_reading_again_while_it_is_read(self):
        for gap in (0.1, 0.35, 0.45):
            first = asyncio.create_task(self.kite.reload_addons())
            await asyncio.sleep(gap)
            await asyncio.gather(first, self.kite.reload_addons(), self.kite.reload_addons())
            self.assertEqual({row["name"]: row["error"] for row in self.kite.report if row["own"]}, {"one": "", "two": ""}, gap)

    async def test_the_newest_reading_counts(self):
        real, begun = addons.load, []

        def load(*about):                        # the first one takes long
            begun.append(1)
            found = real(*about)
            time.sleep(1.5 if len(begun) == 1 else 0)
            return found

        addons.load = load
        self.addCleanup(setattr, addons, "load", real)
        real_wait, asyncio.wait = asyncio.wait, lambda tasks, timeout=None: real_wait(tasks, timeout=0.1 if timeout == 10 else timeout)
        self.addCleanup(setattr, asyncio, "wait", real_wait)
        first = asyncio.create_task(self.kite.reload_addons())
        await asyncio.sleep(0.8)
        (self.paths.own_addons / "one.py").write_text("def setup(kite): kite.setting('one', 'X', ['new'])\n")
        await self.kite.reload_addons()
        await first
        self.assertEqual([one.default for one in self.kite.kite.settings if one.key == "one"], ["new"])

    async def test_one_that_is_only_slow_is_not_left_out(self):
        (self.paths.own_addons / "one.py").write_text("import time\ntime.sleep(1.2)\ndef setup(kite): kite.setting('one', 'X', ['new'])\n")
        real_wait, asyncio.wait = asyncio.wait, lambda tasks, timeout=None: real_wait(tasks, timeout=0.1 if timeout == 10 else timeout)
        self.addCleanup(setattr, asyncio, "wait", real_wait)
        first = asyncio.create_task(self.kite.reload_addons())
        await asyncio.sleep(0.3)
        await self.kite.reload_addons()
        self.assertTrue(any(row["stuck"] for row in self.kite.report))
        await first
        self.assertEqual([row["error"] for row in self.kite.report if row["own"]], ["", ""])

    async def test_an_old_file_put_back_counts_as_changed(self):
        guard, file = self.paths.run / "loading-addon", self.paths.own_addons / "one.py"
        file.rename(kept := file.with_suffix(".old"))
        file.write_text("import os; os._exit(7)\n")
        guard.write_text("one")
        await self.kite.reload_addons()
        self.assertTrue(next(row["stuck"] for row in self.kite.report if row["name"] == "one"))
        await asyncio.sleep(0.05)                # the disk's clock isn't finer than a few milliseconds
        kept.rename(file)
        await self.kite.reload_addons()
        self.assertEqual([row["error"] for row in self.kite.report if row["own"]], ["", ""])


class WithoutEngine(World):
    models = ("dory", "small")
    addons = {"llama": "def setup(kite):\n    kite.setting('x', 'X', [1])\n"}

    async def test_the_window_gets_no_name_for_it(self):
        shown = next(one for one in self.kite.state()["models"] if one["name"] == "tiny-thinker-1b")
        self.assertEqual((shown["engine"]["title"], shown["engine"]["ready"]), ("", False))
        self.assertIn("no engine for this model", shown["error"])
        self.assertEqual((await self.chat("dory-2.0"))[0], 200)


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
        [trouble] = self.kite.state()["troubles"]
        self.assertEqual((trouble["model"], trouble["key"]), ("", str(self.kite.desk.place(item))))   # on every page
        self.kite.desk.place(item).unlink()
        self.kite.desk.add("odd-3b", "Odd 3B", [self.item("a/Odd-3B-GGUF", "Odd-3B-Q8_0.gguf")], None)
        await self.done()
        self.assertEqual((self.told[-1][0], self.kite.state()["troubles"]), ("Odd 3B is ready", []))

    async def test_there_is_always_the_download_or_the_model(self):
        real = self.kite.library.scan

        def scan(suggestions=()):
            time.sleep(0.2)                                # reading the words of a large model takes a moment
            return real(suggestions)

        self.kite.library.scan, missing = scan, []
        self.kite.desk.add("new-3b", "New 3B", [self.item("a/New-3B-GGUF", "New-3B-Q8_0.gguf")], None)
        while not self.told:
            state = self.kite.state()
            missing += [1] if not state["getting"] and len(state["models"]) < 2 else []
            await asyncio.sleep(0.01)
        self.assertEqual(missing, [])

    def without_dorys_engine(self):
        """Its engine is made as slowly as a test wants."""
        async def install(paths, engine, stop, tell, chosen=""):
            tell("building", 30, 100)
            while not self.going.is_set():
                if stop.is_set():
                    raise hub.Stopped
                await asyncio.sleep(0.02)
            (paths.engines / "dory-c7a2009584/away.json").rename(paths.engines / "dory-c7a2009584/kite.json")

        self.going = asyncio.Event()
        real, engines.install = engines.install, install
        self.addCleanup(setattr, engines, "install", real)
        real_tools, engines.missing_tools = engines.missing_tools, lambda source: []
        self.addCleanup(setattr, engines, "missing_tools", real_tools)
        (self.paths.engines / "dory-c7a2009584/kite.json").rename(self.paths.engines / "dory-c7a2009584/away.json")

    async def test_a_model_removed_while_its_engine_is_made(self):
        self.without_dorys_engine()
        desk = self.kite.desk
        one = desk.add("x-1b", "X 1B", [self.item("a/X-1B-GGUF", "X-1B-Q8_0.gguf", "dory2")], "dory")
        await self.until(lambda: one.what == "here")
        await self.kite.scan()
        model = self.kite.model("x-1b")
        await self.kite.remove(model)
        self.assertEqual(list(desk.all), [one.id])         # it can still be undone
        await self.kite._delete(model)
        self.assertEqual((desk.all, json.loads(self.paths.downloads.read_text()), self.told, self.kite.state()["troubles"]), ({}, [], [], []))
        # One that only waits for the engine.
        await self.kite.scan()
        gguf(self.paths.models / "a/Y-1B-GGUF/Y-1B-Q8_0.gguf", "dory2", 6000)
        await self.kite.scan()
        await self.kite.get_engine(self.kite.model("y-1b"))
        await self.kite._delete(self.kite.model("y-1b"))
        self.assertEqual((desk.all, self.told), ({}, []))

    async def test_an_engine_that_others_need_goes_on(self):
        self.without_dorys_engine()
        desk = self.kite.desk
        gguf(self.paths.models / "a/Y-1B-GGUF/Y-1B-Q8_0.gguf", "dory2", 6000)
        one = desk.add("x-1b", "X 1B", [self.item("a/X-1B-GGUF", "X-1B-Q8_0.gguf", "dory2")], "dory")
        await self.until(lambda: one.what == "here" and one.step == "building")
        await self.kite.scan()
        model = self.kite.model("x-1b")
        await self.kite.remove(self.kite.model("y-1b"))                 # that can still be undone
        await self.kite._delete(model)
        self.kite.undo_removes({self.paths.models / "a/Y-1B-GGUF/Y-1B-Q8_0.gguf"})
        self.assertEqual([other.name for other in desk.all.values()], ["y-1b"])
        # The same when only the engine was still coming, for the one that is removed.
        gguf(self.paths.models / "a/Z-1B-GGUF/Z-1B-Q8_0.gguf", "dory2", 6000)
        await self.kite.scan()
        await self.kite._delete(self.kite.model("y-1b"))
        self.assertEqual([other.name for other in desk.all.values()], ["z-1b"])
        self.going.set()
        await self.done()
        self.assertEqual(self.told, [("Z 1B is ready", "Apps can use it with the name z-1b.")])

    async def test_an_engine_nobody_needs_any_more_stops(self):
        """Both sizes of a model go. The second one's name changes when the first is gone."""
        self.without_dorys_engine()
        for i, size in enumerate(("Q8_0", "Q4_K_M")):
            file = gguf(self.paths.models / f"a/X-1B-GGUF/X-1B-{size}.gguf", "dory2", 6000 + i)
            os.utime(file, (1000 + i, 1000 + i))
        await self.kite.scan()
        one = await self.kite.get_engine(self.kite.model("x-1b"))
        await self.until(lambda: one.step == "building")
        await self.kite._delete(self.kite.model("x-1b"))
        self.assertEqual((len(self.kite.desk.all), self.kite.model("x-1b").size), (1, "Q4_K_M"))
        await self.kite._delete(self.kite.model("x-1b"))
        self.assertEqual((self.kite.desk.all, self.kite.desk.under_way, self.told), ({}, set(), []))

    async def test_two_wait_for_an_engine_and_one_is_removed(self):
        self.without_dorys_engine()
        desk = self.kite.desk
        first, second = (desk.add(f"{n}-1b", f"{n.upper()} 1B", [self.item(f"a/{n.upper()}-1B-GGUF", f"{n.upper()}-1B-Q8_0.gguf", "dory2")], "dory") for n in "xy")
        await self.until(lambda: first.what == second.what == "here" and first.step == second.step == "building")
        await self.kite.scan()
        await self.kite._delete(self.kite.model("x-1b"))
        self.assertEqual(list(desk.all.values()), [second])
        await self.until(lambda: desk.under_way)
        await desk.pause(second)
        self.assertEqual(desk.under_way, set())
        desk.start(second)
        self.going.set()
        await self.done()
        self.assertEqual([title for title, _ in self.told], ["Y 1B is ready"])

    async def test_a_new_copy_of_a_damaged_file_goes_on(self):
        item = self.item("a/New-3B-GGUF", "New-3B-Q8_0.gguf", slow=0.7)
        gguf(self.kite.desk.place(item), "llama", 3000, block_count=2, context_length=8192)
        await self.kite.scan()
        self.kite.desk.add("new-3b", "New 3B", [item], None)
        await asyncio.sleep(0.2)
        await self.kite._delete(self.kite.model("new-3b"))
        await self.done()
        self.assertEqual((self.told[-1][0], self.kite.model("new-3b").bytes), ("New 3B is ready", 6000))

    async def test_no_undo_once_the_file_is_gone(self):
        self.without_dorys_engine()
        one = self.kite.desk.add("x-1b", "X 1B", [self.item("a/X-1B-GGUF", "X-1B-Q8_0.gguf", "dory2")], "dory")
        await self.until(lambda: one.what == "here")
        await self.kite.scan()
        model, real = self.kite.model("x-1b"), self.kite.desk.cancel

        async def cancel(one):
            await asyncio.sleep(0.3)
            await real(one)

        self.kite.desk.cancel = cancel
        await self.kite.remove(model)
        self.assertEqual(len(self.kite.state()["removed"]), 1)
        deleting = asyncio.create_task(self.kite._delete(model))
        await asyncio.sleep(0.1)
        self.assertEqual((model.path.exists(), self.kite.state()["removed"], [one["name"] for one in self.kite.state()["models"]]), (False, [], ["tiny-thinker-1b"]))
        await deleting

    async def test_cancelling_sweeps_up_after_the_engine(self):
        self.without_dorys_engine()
        folder = self.paths.engines
        left = [folder / ".dory-0000000000.new", folder / ".dory-c7a2009584.new", folder / ".dory-nova-0000000000.new"]
        for one in left[1:]:
            one.mkdir()
        one = self.kite.desk.add("x-1b", "X 1B", [self.item("a/X-1B-GGUF", "X-1B-Q8_0.gguf", "dory2")], "dory")
        await self.until(lambda: one.step == "building")
        left[0].mkdir()
        self.kite.kite.engines[:] = [engine for engine in self.kite.kite.engines if engine.key != "dory"]    # its add-on is gone
        await self.kite.desk.cancel(one)
        self.assertEqual([one.exists() for one in left], [False, False, True])
        self.assertEqual((self.kite.desk.all, self.kite.model("x-1b").bytes), ({}, 6000))     # the model itself had arrived
        archive = folder / "llama-b13712-bin-ubuntu-cuda-13.1-x64.tar.gz.part"
        archive.write_text("half")
        source = Release("x/y", "b13712", ["llama-*-bin-ubuntu-cuda-13*-x64.tar.gz"])
        engines.forget(self.paths, "llama")
        self.assertTrue(archive.exists())
        engines.forget(self.paths, "llama", source)
        self.assertFalse(archive.exists())

    async def test_removing_from_the_terminal_while_another_size_comes(self):
        self.kite.desk.add("new-3b", "New 3B", [self.item("a/New-3B-GGUF", "New-3B-Q8_0.gguf")], None)
        await self.done()
        control = Control(self.kite)
        await control.start()
        self.addCleanup(control.server.close)

        async def kite(*words):
            run = await asyncio.create_subprocess_exec("/usr/bin/python3", "-B", "-c", f"import sys; sys.path.insert(0, {str(SOURCE)!r}); from kite import cli; cli.main(sys.argv[1:])", *words,
                                                       stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
            return (await run.communicate())[0].decode().strip()

        self.assertIn("isn't on its way", await kite("remove", "new-3b", "--coming"))
        second = self.item("a/New-3B-GGUF", "New-3B-Q4_K_M.gguf", slow=6)
        self.kite.desk.add("new-3b", "New 3B", [second], None)
        self.assertIn("--here", await kite("remove", "new-3b"))
        self.assertEqual((len(self.kite.desk.all), self.kite.removed), (1, {}))
        self.assertIn("isn't coming any more", await kite("remove", "new-3b", "--coming"))
        self.assertEqual((self.kite.desk.all, self.kite.model("new-3b").size), ({}, "Q8_0"))
        third = self.item("a/New-3B-GGUF", "New-3B-Q5_K_M.gguf", slow=6)
        Shop.slow["/a/New-3B-GGUF/New-3B-Q4_K_M.gguf"] = 20
        for item in (second, third):
            self.kite.desk.add("new-3b", "New 3B", [item], None)
        said = await kite("remove", "new-3b", "--coming")
        [command] = [line.split() for line in said.splitlines() if line.endswith("a/New-3B-GGUF/New-3B-Q5_K_M.gguf")]
        self.assertIn("isn't coming any more", await kite(*command[1:3]))
        self.assertEqual([one.items[0]["name"] for one in self.kite.desk.all.values()], ["New-3B-Q4_K_M.gguf"])
        self.kite.desk.add("new-3b", "New 3B", [third], None)
        self.assertIn("isn't coming any more", await kite("remove", "New-3B-Q5_K_M"))      # what kite add prints
        self.assertIn("is removed", await kite("remove", "new-3b:q8_0", "--here"))
        self.assertEqual(len(self.kite.desk.all), 1)

    async def test_kite_is_only_there_while_it_is_open(self):
        ending = asyncio.Event()
        control = Control(self.kite, ending, while_open=True)
        control.nobody = lambda seconds, usual=control.nobody: usual(seconds / 5)
        await control.start()
        self.addCleanup(control.server.close)

        class Other:                                       # who talks to it, over a line that is only made up
            transport = SimpleNamespace(get_write_buffer_size=lambda: 0)
            write = close = lambda *_: None
            is_closing = lambda _: False

        async def comes(**wish):
            line = asyncio.StreamReader()
            line.feed_data(json.dumps({"do": "watch", **wish}).encode() + b"\n")
            self.kite.spawn(control.serve(line, Other()))
            await asyncio.sleep(0.05)
            return line
        self.assertFalse(self.kite.state()["stays"])
        terminal = await comes()
        self.assertFalse(self.kite.state()["stays"])
        first, second = await comes(window=True), await comes(window=True)
        self.assertTrue(self.kite.state()["stays"])
        for one in (terminal, first):
            one.feed_eof()
        await asyncio.sleep(0.5)
        self.assertEqual((ending.is_set(), self.kite.state()["stays"]), (False, True))      # one window is still open
        second.feed_eof()
        await self.until(lambda: not self.kite.stays)
        again = await comes(window=True)                   # closed and opened at once
        await asyncio.sleep(0.5)
        self.assertFalse(ending.is_set())
        again.set_exception(ConnectionResetError())        # it crashed
        await asyncio.wait_for(ending.wait(), 3)

    async def test_nobody_came(self):
        ending = asyncio.Event()
        control = Control(self.kite, ending, while_open=True)
        control.nobody = lambda seconds, usual=control.nobody: usual(seconds / 100)
        await control.start()
        self.addCleanup(control.server.close)
        await asyncio.wait_for(ending.wait(), 3)

    async def test_what_was_removed_is_gone_when_kite_closes(self):
        self.kite.desk.add("new-3b", "New 3B", [self.item("a/New-3B-GGUF", "New-3B-Q8_0.gguf")], None)
        await self.done()
        model = self.kite.model("new-3b")
        await self.kite.remove(model)
        self.assertTrue(model.path.exists())               # it could still be undone
        await self.kite.stop()
        self.assertFalse(model.path.exists())

    async def test_the_key_from_the_terminal(self):
        control = Control(self.kite)
        await control.start()
        self.addCleanup(control.server.close)

        async def kite(*words):
            run = await asyncio.create_subprocess_exec("/usr/bin/python3", "-B", "-c", f"import sys; sys.path.insert(0, {str(SOURCE)!r}); from kite import cli; cli.main(sys.argv[1:])", *words,
                                                       stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
            return (await run.communicate())[0].decode().strip()

        await kite("network", "key")
        key = self.kite.settings["key"]
        self.assertGreaterEqual(len(key), 20)
        await kite("network", "key")
        self.assertNotEqual(self.kite.settings["key"], key)
        await kite("network", "no-key")
        self.assertEqual(self.kite.settings["key"], "")
        await self.kite.look_at_pc()
        said = await kite("status")
        self.assertRegex(said, r"(?m)^Memory\b")
        self.assertRegex(said, r"(?m)^Disk\b")
        self.assertNotIn("once Kite is open", said)
        self.kite.stays = False
        self.assertIn("once Kite is open", await kite("status"))
        self.assertIn("Kite isn't open", await kite("load", "tiny-thinker-1b"))
        self.assertEqual(self.kite.running, {})

    async def test_the_file_that_was_shown_is_the_one_that_comes(self):
        def found(names, **more):
            return {"title": "Some 30B", "missing": "", "by": "a", "repo": "a/Some-30B-GGUF", "kind": "llama", "best": 0, **more,
                    "sizes": [{"title": name, "note": "", "file": f"Some-30B-{name}.gguf", "bytes": 6000, "items": [self.item("a/Some-30B-GGUF", f"Some-30B-{name}.gguf")]} for name in names]}

        lists = iter((found(["Q4_K_M"]), found(["BF16", "Q8_0", "Q4_K_M"]), found(["BF16"])))
        real, getting.look = getting.look, lambda text, kite, pc: next(lists)
        self.addCleanup(setattr, getting, "look", real)
        shown = (await self.kite.look("x"))["sizes"][0]["file"]
        self.kite.found.clear()                            # as after a restart
        one = await self.kite.get("a/Some-30B-GGUF", 0, shown)
        self.assertEqual(one.items[0]["name"], "Some-30B-Q4_K_M.gguf")
        await self.done()
        with self.assertRaisesRegex(Problem, "isn't in the list any more"):
            await self.kite.get("a/Some-30B-GGUF", 0, "Some-30B-Q2_K.gguf")

    async def test_a_size_its_maker_has_but_nobody_suggests(self):
        repo = self.kite.kite.suggestions[0].repo

        def files(which):
            sizes = [{"label": label, "bits": 8, "bytes": 5000, "files": [{"path": f"NVIDIA-Nemotron-Labs-Dory2.0-4B-{label}.gguf", "size": 5000, "sha256": "x"}]} for label in ("BF16", "Q4_K_M")]
            return {"repo": which, "commit": "abc", "sizes": sizes if which == repo else [], "pictures": [], "gated": False, "kind": "dory2"}

        real, hub.files = hub.files, files
        self.addCleanup(setattr, hub, "files", real)
        look = lambda text: getting.look(text, self.kite.kite, fits.PC(12 * GB, 40 * GB, 60 * GB))
        found = look(f"{repo}:Q4_K_M")
        self.assertEqual((found["missing"], [size["title"] for size in found["sizes"]]), ("", ["Q4_K_M"]))
        found = look(f"{repo}:Q3_K_M")
        self.assertEqual((found["missing"], len(found["sizes"])), ("Q3_K_M", 2))
        self.assertEqual(look(f"{repo}:BF16")["name"], "dory-2.0")

    async def test_a_build_goes_on_after_the_service_was_stopped(self):
        async def build(source, work, stop, tell):
            built.append((work / "half").exists())
            (work / engines.FETCHED).touch()
            (work / "half").touch()
            while True:
                if stop.is_set() and self.patient:
                    raise hub.Stopped
                await asyncio.sleep(0.02)

        built, engine = [], self.kite.engine_by_key("dory")
        real, engines._build = engines._build, build
        self.addCleanup(setattr, engines, "_build", real)
        real_tools, engines.missing_tools = engines.missing_tools, lambda source: []
        self.addCleanup(setattr, engines, "missing_tools", real_tools)
        (self.paths.engines / "dory-c7a2009584/kite.json").unlink()
        self.patient = True
        one = self.kite.desk.add("dory-2.0", "Dory 2.0", [], "dory")
        await self.until(lambda: built)
        began = time.monotonic()
        await self.kite.stop()
        self.assertLess(time.monotonic() - began, 2)
        self.assertEqual((one.task.done(), len(json.loads(self.paths.downloads.read_text()))), (True, 1))
        again = Manager(self.paths, self.kite.port, self.card)
        again.notify, self.patient = self.kite.notify, False
        self.kite = self.card.manager = again
        await again.start()
        await self.until(lambda: len(built) == 2)
        self.assertEqual(built, [False, True])
        [one] = again.desk.all.values()
        one.task.cancel()                                  # as when the wait for it runs out
        await asyncio.wait([one.task])
        self.assertTrue((self.paths.engines / f".dory-{engines.version_of(engine.source)}.new/half").exists())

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
        model = self.kite.model("qwen3-14b:q4_k_m-x")
        self.assertEqual((model.name, model.path.parent.name), ("qwen3-14b:q4_k_m-x", "c"))
        self.assertEqual(sorted(model.name for model in self.kite.models()), sorted(["mistral-7b-instruct-v0.3", "qwen3-14b", "qwen3-14b:q4_k_m", "qwen3-14b:q4_k_m-x", "llama-3.3-70b", "llama-3-8b"]))

    async def test_a_long_name_outlives_the_other_size(self):
        """An app was set up with it. The one that keeps the plain name goes."""
        made = [gguf(self.paths.models / path, "llama", 5000) for path in ("x/Qwen3-14B-GGUF/Qwen3-14B-Q8_0.gguf", "x/Qwen3-14B-GGUF/Qwen3-14B-Q4_K_M.gguf", "y/Qwen3-14B-GGUF/Qwen3-14B-Q4_K_M.gguf", "z/Tiny-1B-GGUF/Tiny-1B-Q8_0.gguf")]
        with open(made[2], "ab") as file:
            file.write(b"0" * 100)               # a little larger, so it comes first in the list
        for i, file in enumerate(made):
            os.utime(file, (1000 + i, 1000 + i))
        await self.kite.scan()

        async def answers(name):
            status, found = await self.chat(name)
            return found["flags"][found["flags"].index("-m") + 1].rsplit("/")[-1] if status == 200 else status

        self.assertEqual(await answers("qwen3-14b:q4_k_m"), "Qwen3-14B-Q4_K_M.gguf")
        await self.kite._delete(self.kite.model("qwen3-14b"))
        await self.chat("tiny-1b")
        for name in ("qwen3-14b", "qwen3-14b:q4_k_m"):
            self.assertEqual((self.kite.model(name).path, await answers(name)), (made[1], "Qwen3-14B-Q4_K_M.gguf"))
        self.assertEqual(self.kite.model("qwen3-14b:q4_k_m-y").path, made[2])
        await self.kite._delete(self.kite.model("qwen3-14b"))
        self.assertEqual(self.kite.model("qwen3-14b:q4_k_m-y").path, made[2])
        self.assertEqual((await self.chat("some-y"))[0], 200)
