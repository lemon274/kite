"""A model far larger than the card: its experts are in normal memory, and the
busy ones on the card."""

import asyncio
import os
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace

from world import ENGINE, GB, World, gguf

from kite import addons, engines, gguf as reader, hub, manager as manager_module, models
from kite.common import Problem, write_json

NAME = "ISTA-DASLab/NemoChonk-Nano-95B-A7B-Preview-GSQ-RCO-GGUF"


class Spread(World):
    models = ("large", "small")

    def model(self):
        return next(one for one in self.kite.models() if one.name == "nemochonk")

    async def test_it_runs_with_its_experts_in_normal_memory(self):
        status, answer = await self.chat("nemochonk")
        self.assertEqual(status, 200)
        flags = answer["flags"]
        self.assertIn("--moe-cache-fit", flags)
        self.assertEqual(flags[flags.index("--fit-target") + 1], "2048")
        self.assertEqual(flags[flags.index("--min-p") + 1], "0.005")

    async def test_what_it_needs_of_the_card_is_not_its_whole_size(self):
        need = self.kite.plan(self.model())[3]
        self.assertGreater(need["total"], 32 * GB)
        self.assertLess(need["least"], 6 * GB)
        shown = self.kite._model(self.model())
        self.assertTrue(shown["spread"])
        self.assertEqual(shown["short"], 0)

    async def test_it_runs_beside_another_program(self):
        self.card.others = [(os.getpid(), 9 * GB)]
        self.assertEqual((await self.chat("nemochonk"))[0], 200)

    async def test_it_says_so_when_even_the_least_is_not_there(self):
        self.card.others = [(os.getpid(), 13 * GB)]
        status, answer = await self.chat("nemochonk")
        self.assertEqual(status, 503)
        self.assertIn("the graphics card is full", str(answer))
        self.assertNotIn("33", self.kite.troubles["card"]["text"])      # not its whole size

    async def test_the_others_make_way_for_it_and_it_for_them(self):
        await self.chat("tiny-thinker-1b")
        await self.chat("nemochonk")
        self.assertEqual([one.model.name for one in self.kite.running.values()], ["nemochonk"])
        self.card.others = [(os.getpid(), 3 * GB)]
        await self.chat("tiny-thinker-1b")
        self.assertIn("tiny-thinker-1b", [one.model.name for one in self.kite.running.values()])

    async def test_a_neighbour_leaves_for_it_when_that_is_allowed(self):
        real, manager_module.program = manager_module.program, lambda pid: ("example.service", "llama-server")
        self.kite.kite.neighbour("example.service", "Another app", "example unload")
        freed = []

        async def free(command):
            freed.append(command)
            self.card.others = []
            await self.card.look()
        self.kite._free = free
        try:
            self.card.others = [(os.getpid(), 8 * GB)]
            self.kite.settings["free_card"] = False
            self.assertEqual((await self.chat("nemochonk"))[0], 200)
            self.assertEqual(freed, [])
            await self.kite.leave(next(iter(self.kite.running.values())))
            self.kite.settings["free_card"] = True
            self.assertEqual((await self.chat("nemochonk"))[0], 200)
            self.assertEqual(len(freed), 1)
        finally:
            manager_module.program = real

    async def test_experts_that_stay_put_count_in_full(self):
        need = self.kite.plan(self.model(), {"experts": "Stay where they are"})
        self.assertNotIn("--moe-cache-fit", need[2])
        self.assertEqual(need[3]["least"], need[3]["total"])

    async def test_memory_is_only_held_when_enough_is_left_for_the_rest(self):
        real = addons.free_memory
        self.addCleanup(setattr, addons, "free_memory", real)
        self.assertGreater(real(), 0)
        for free, choice, mode in ((39, "Automatic", "mmap"), (41, "Automatic", "dio"), (34, "Hold on to it", "dio"), (32, "Hold on to it", "mmap"), (60, "Share it", "mmap")):
            addons.free_memory = lambda: free * GB
            self.assertEqual(self.kite.plan(self.model(), {"hold": choice})[2]["--load-mode"], mode, (free, choice))

    async def test_a_model_without_experts_has_no_such_setting(self):
        small = next(one for one in self.kite.models() if one.name == "tiny-thinker-1b")
        self.assertNotIn("experts", self.kite.plan(small)[1])

    async def test_how_long_it_thinks(self):
        for said, meant in (("none", "low"), ("minimal", "low"), ("medium", "high"), ("xhigh", "max"), ("max", "max"), ("nonsense", "high")):
            _, answer = await self.chat("nemochonk", reasoning_effort=said)
            self.assertEqual(answer["body"]["reasoning_effort"], meant, said)
        _, answer = await self.chat("nemochonk")
        self.assertEqual(answer["body"]["reasoning_effort"], "high")
        _, answer = await self.chat("nemochonk@longest")
        self.assertEqual(answer["body"]["reasoning_effort"], "max")

    async def test_it_is_suggested_without_a_warning(self):
        self.kite.pc = {"memory": {"total": 60 * GB, "free": 45 * GB, "ours": 0}, "disk": None}
        [one] = [self.kite._suggestion(one) for one in self.kite.kite.suggestions if one.name == "nemochonk"]
        self.assertEqual((one["best"], one["have"], one["sizes"][0]["over"]), (0, True, 0))


class Tabled(World):
    """A model in two files, of which the second is a table that stays on the disk."""
    models = ("tabled", "small")

    def model(self):
        return self.kite.model("qwen4")

    async def test_the_table_takes_no_memory(self):
        model, need = self.model(), self.kite.plan(self.model())[3]
        self.assertEqual((model.bytes, model.table, model.experts), (32 * GB, 11 * GB, 17 * GB))
        self.assertEqual(need["weights"], 21 * GB)
        self.assertLess(need["least"], 9 * GB)       # so it runs on a card of 8 or 16 GB
        self.assertEqual(self.kite._model(model)["on_disk"], 11 * GB)

    async def test_the_file_is_mapped_so_the_table_can_stay_there(self):
        real = addons.free_memory
        self.addCleanup(setattr, addons, "free_memory", real)
        addons.free_memory = lambda: 60 * GB         # enough to hold it all, which would read the table too
        flags = self.kite.plan(self.model())[2]
        self.assertEqual((flags["--load-mode"], flags["--lazy-mode"]), ("mmap", "on"))
        self.assertNotIn("--override-tensor", flags)     # with that, llama.cpp doesn't fit it to the card and can't start
        self.assertNotIn("hold", self.kite.plan(self.model())[1])
        self.assertNotIn("--lazy-mode", self.kite.plan(self.kite.model("tiny-thinker-1b"))[2])

    async def test_its_experts_are_sent_to_the_card(self):
        flags = self.kite.plan(self.model())[2]
        self.assertEqual((flags["--moe-cache-fit"], flags["--fit-target"], "--moe-cache-cpu-share" in flags), (True, 1024, False))
        self.assertNotIn("--moe-cache-fit", self.kite.plan(self.model(), {"experts": "Stay where they are"})[2])

    async def test_it_can_write_ahead(self):
        flags = self.kite.plan(self.model(), {"ahead": "On"})[2]
        self.assertEqual((flags["--spec-type"], flags["--spec-draft-n-max"]), ("draft-mtp", 2))
        self.assertNotIn("--spec-type", self.kite.plan(self.model())[2])      # it is slower while the experts come and go
        self.assertNotIn("ahead", self.kite.plan(self.kite.model("tiny-thinker-1b"))[1])

    async def test_how_long_it_thinks(self):
        for said, meant in ((None, "high"), ("none", None), ("minimal", None), ("low", "low"), ("medium", "high"), ("max", "xhigh"), ("nonsense", "high")):
            _, answer = await self.chat("qwen4", **({"reasoning_effort": said} if said else {}))
            self.assertEqual(answer["body"]["chat_template_kwargs"], {"enable_thinking": True, "reasoning_effort": meant} if meant else {"enable_thinking": False}, said)
            self.assertNotIn("reasoning_effort", answer["body"])

    async def test_an_app_that_only_knows_on_and_off(self):
        for app, name, meant in ((False, "qwen4", {"enable_thinking": False}), (True, "qwen4@off", {"enable_thinking": True, "reasoning_effort": "high"}), (True, "qwen4@longest", {"enable_thinking": True, "reasoning_effort": "xhigh"})):
            _, answer = await self.chat(name, chat_template_kwargs={"enable_thinking": app})
            self.assertEqual(answer["body"]["chat_template_kwargs"], meant)

    async def test_quick_answers_have_their_own_values_and_the_app_wins(self):
        _, answer = await self.chat("qwen4@off", temperature=0.1)
        self.assertEqual([answer["body"].get(key) for key in ("temperature", "top_p", "presence_penalty")], [0.1, 0.8, 1.5])
        _, answer = await self.chat("qwen4")
        self.assertNotIn("presence_penalty", answer["body"])

    async def test_the_size_that_suits_the_pc_is_advised(self):
        one = next(one for one in self.kite.kite.suggestions if one.name == "qwen4")
        for total, free, best, level in ((60, 45, 0, "fits"), (31, 25, 1, "fits")):
            self.kite.pc = {"memory": {"total": total * GB, "free": free * GB, "ours": 0}, "disk": None}
            shown = self.kite._suggestion(one)
            self.assertEqual((shown["best"], shown["sizes"][best]["fit"]["level"]), (best, level))

    async def test_it_can_run_on_strata_too(self):
        gguf(self.model().path.with_name("mmproj-BF16.gguf"), "clip")
        await self.kite.scan()
        engine, model = self.kite.engine_by_key("strata-qwen4"), self.model()
        folder = self.paths.engines / f"strata-qwen4-{engine.source.tag}"
        folder.mkdir()
        (folder / "llama-server").write_text(ENGINE)
        write_json(folder / "kite.json", {"version": engine.source.tag, "program": "llama-server", "kinds": [], "flags": []})
        await self.kite.set(model, "engine", "Strata")
        settings, labels, flags, need = self.kite.plan(model)
        self.assertEqual((self.kite.engine_of(model).key, set(labels) >= {"context", "thinking", "engine"}, "experts" in labels), ("strata-qwen4", True, False))
        line, read = engines.Running(1, model, engine, self.kite.build_of(engine), flags, labels, need).command()
        self.assertEqual(line[3:], ["/more/2/start.py", f"/model/{model.files[0].name}", "/run/kite/e.sock", "32768", "/more/6/mmproj-BF16.gguf"])
        self.assertEqual([place for _, place in read if place.startswith("/model/")], [f"/model/{file.name}" for file in model.files])      # its table too
        self.assertTrue(self.kite._model(model)["pictures"])
        real = addons.free_memory
        self.addCleanup(setattr, addons, "free_memory", real)
        addons.free_memory = lambda: 24 * GB             # of 17 GB of experts and 8 beside them
        with self.assertRaisesRegex(Problem, "Strata needs 25.0 GB of normal memory for Qwen4 35B, and only 24.0 GB is free"):
            await self.kite.ready(model, by_user=True)


class Agnes(World):
    """Of the same kind as Qwen4, with a few differences."""
    models = ("agnes", "tabled")

    def model(self):
        return self.kite.model("agnes-3.1")

    async def test_it_starts_as_qwen4_does(self):
        flags = self.kite.plan(self.model())[2]
        self.assertEqual((self.model().title, self.model().table), ("Agnes 3.1 Flash", 11 * GB))
        self.assertEqual({name: flags.get(name) for name in ("--moe-cache-fit", "--lazy-mode", "--load-mode", "--temp", "--top-p", "--top-k")},
                         {"--moe-cache-fit": True, "--lazy-mode": "on", "--load-mode": "mmap", "--temp": 1.0, "--top-p": 0.95, "--top-k": 20})

    async def test_it_thinks_longest_unless_told_otherwise(self):
        for name, said, meant in (("agnes-3.1", {}, "xhigh"), ("agnes-3.1", {"reasoning_effort": "medium"}, "high"), ("agnes-3.1@short", {}, "low"), ("agnes-3.1@off", {}, None), ("qwen4", {}, "high")):
            _, answer = await self.chat(name, **said)
            self.assertEqual(answer["body"]["chat_template_kwargs"], {"enable_thinking": True, "reasoning_effort": meant} if meant else {"enable_thinking": False}, name)
            self.assertNotIn("presence_penalty", answer["body"])      # that is Qwen's

    async def test_strata_is_for_qwen4_only(self):
        self.assertEqual([[one.key for one in self.kite.engines_for(model)] for model in (self.model(), self.kite.model("qwen4"))], [["llama"], ["llama", "strata-qwen4"]])


class Inkling(World):
    models = ("inkling",)

    async def test_it_starts_with_its_makers_values(self):
        model = self.kite.model("inkling-2")
        flags = self.kite.plan(model)[2]
        self.assertEqual(model.title, "Inkling 2 Mini")
        self.assertEqual({name: flags.get(name) for name in ("--moe-cache-fit", "--temp", "--top-p", "--top-k", "--min-p")},
                         {"--moe-cache-fit": True, "--temp": 1.0, "--top-p": 1.0, "--top-k": 0, "--min-p": 0})

    async def test_how_long_it_thinks(self):
        for name, said, meant in (("inkling-2", {}, "high"), ("inkling-2@shortest", {}, "none"), ("inkling-2", {"reasoning_effort": "max"}, "xhigh"), ("inkling-2", {"reasoning_effort": "off"}, "none"),
                                  ("inkling-2", {"reasoning_effort": "nonsense"}, "high"), ("inkling-2", {"chat_template_kwargs": {"enable_thinking": False}}, "none"),
                                  ("inkling-2@shortest", {"chat_template_kwargs": {"enable_thinking": True}}, "high")):
            _, answer = await self.chat(name, **said)
            self.assertEqual(answer["body"]["chat_template_kwargs"], {"reasoning_effort": meant}, (name, said))


class Ajax(World):
    """A model of which a part is in an adapter."""
    models = ("ajax", "small")

    async def test_it_never_runs_without_its_adapter(self):
        model = self.kite.model("ajax-9b")
        adapter = model.path.with_name("ajax-adapter-f32.gguf")
        self.assertEqual(([one.name for one in self.kite.models()], model.adapter, model.lacks), (["ajax-9b", "tiny-thinker-1b"], adapter, ""))
        for said in (self.kite._model(model), next(one for one in self.kite.state()["suggestions"] if one["name"] == "ajax-9b")):
            self.assertIn("Only for the app Odysseus", said["warning"])
        self.assertEqual(self.kite._model(self.kite.model("tiny-thinker-1b"))["warning"], "")
        _, answer = await self.chat("ajax-9b")
        flags = answer["flags"]
        self.assertTrue(flags[flags.index("--lora") + 1].endswith("/ajax-adapter-f32.gguf"))
        self.assertEqual(flags[flags.index("--temp") + 1], "1.0")
        self.assertEqual(flags[flags.index("--spec-draft-n-max") + 1], "3")
        self.assertNotIn("--lora", (await self.chat("tiny-thinker-1b"))[1]["flags"])
        await self.kite.unload()
        adapter.unlink()
        for _ in range(2):           # found gone at first, and known to be after that
            status, answer = await self.chat("ajax-9b")
            self.assertNotEqual(status, 200)
        self.assertIn("Ajax 9B needs ajax-adapter-f32.gguf beside its file", str(answer))

    async def test_what_it_takes_of_the_card(self):
        need = self.kite.plan(self.kite.model("ajax-9b"))[3]
        self.assertEqual(need["weights"], 6 * GB)
        self.assertEqual(need["chat"], 9 * 32768 * 4 * 512 * 2 + (200 << 20))      # nine of its 33 layers look back

    async def test_the_adapter_goes_with_it(self):
        model = self.kite.model("ajax-9b")
        await self.kite._delete(model)
        self.assertFalse(model.path.parent.exists())


class Parts(unittest.TestCase):
    @unittest.skipIf(os.name == "nt", "Windows has another list")
    def test_what_an_engine_started_from_a_second_thread_is_its_own(self):
        """Strata does, and it has the card. Linux lists it under that thread, for as long as there is one."""
        started, done, there = [], threading.Event(), threading.Event()

        def second():
            started.append(subprocess.Popen(["sleep", "20"]))
            there.set()
            done.wait()
        thread = threading.Thread(target=second)
        thread.start()
        there.wait()
        try:
            self.assertIn(started[0].pid, engines.Running.pids(SimpleNamespace(inside=os.getpid())))
        finally:
            done.set()
            thread.join()
            started[0].kill()
            started[0].wait()

    def test_experts_in_every_part_are_counted(self):
        with tempfile.TemporaryDirectory() as folder:
            for i in (1, 2):
                gguf(Path(folder) / f"Big-00{'00'}{i}-of-00002.gguf", "nemochonk", 3 << 20, experts=1 << 20)
            [model] = models.Library([folder]).scan()
            self.assertEqual(model.experts, 2 << 20)

    def test_shared_experts_are_not_among_them(self):
        found = [bool(reader.EXPERTS.search(name)) for name in ("blk.1.ffn_up_exps.weight", "blk.1.ffn_gate_chexps.weight", "blk.1.ffn_up_shexp.weight", "blk.1.exp_probs_b.bias")]
        self.assertEqual(found, [True, True, False, False])


QUICK = """
from kite.addons import Release
def setup(kite):
    kite.engine("quick", "Quick", Release("a/quick", "v1.2", ["quick.tar.gz"], program="llama-server", whole=True), kinds=["nemochonk"], llama=False, instead=True, spread=True, note="Quicker", size="5 MB",
                command=lambda model, socket, flags: ["-m", model, "--host", socket, "--alias", "quick", "--ctx-size", flags["--ctx-size"]])
"""


class Engines(World):
    """One model, two programs that can run it."""
    models = ("large", "small")
    addons = {"quick": QUICK}

    def model(self):
        return self.kite.model("nemochonk")

    async def asyncSetUp(self):
        real, self.spare = addons.free_memory, 60 * GB
        self.addCleanup(setattr, addons, "free_memory", real)
        addons.free_memory = lambda: self.spare
        await super().asyncSetUp()

    def row(self):
        return next((one for one in self.kite._model(self.model())["settings"] if one["key"] == "engine"), None)

    def comes(self, key="quick", version="v1.2"):
        """As if it had been downloaded."""
        folder = self.paths.engines / f"{key}-{version}"
        folder.mkdir()
        (folder / "llama-server").write_text(ENGINE)
        (folder / "llama-server").chmod(0o755)
        write_json(folder / "kite.json", {"version": version, "program": "llama-server", "kinds": [], "flags": []})

    async def test_the_usual_one_until_the_user_chooses(self):
        self.comes()
        self.assertIn("--moe-cache-fit", (await self.chat("nemochonk"))[1]["flags"])
        self.assertEqual((self.row()["value"], [one["label"] for one in self.row()["choices"]]), ("llama.cpp", ["llama.cpp", "Strata", "Quick"]))
        self.assertFalse([one for one in self.kite._model(self.kite.model("tiny-thinker-1b"))["settings"] if one["key"] == "engine"])

    async def test_changing_over_and_back(self):
        self.comes()
        await self.chat("nemochonk")
        await self.kite.set(self.model(), "engine", "Quick")
        status, answer = await self.chat("nemochonk", reasoning_effort="low")
        self.assertEqual((status, answer["flags"][::2], answer["flags"][5:]), (200, ["-m", "--host", "--alias", "--ctx-size"], ["quick", "--ctx-size", "32768"]))
        shown = self.kite._model(self.model())
        self.assertEqual((shown["engine"]["title"], shown["running"]["engine"], shown["spread"], shown["short"]), ("Quick", "Quick", True, 0))
        self.assertNotIn("experts", shown["running"])                 # that is llama.cpp's
        self.assertEqual(len(self.kite.running), 1)
        await self.kite.set(self.model(), "engine", "llama.cpp")
        self.assertIn("--moe-cache-fit", (await self.chat("nemochonk"))[1]["flags"])

    async def test_it_says_so_when_normal_memory_is_short(self):
        self.comes()
        self.spare = 12 * GB
        with self.assertRaisesRegex(Problem, "Quick needs .* of normal memory for NemoChonk Nano, and only 12.0 GB is free.* or choose llama.cpp"):
            await self.kite.ready(self.model(), {"engine": "Quick"}, by_user=True)
        self.assertEqual((await self.chat("nemochonk"))[0], 200)       # which reads it from the disk then

    async def test_an_app_can_ask_for_one(self):
        self.comes()
        await self.kite.scan()
        await self.until(lambda: self.kite.door_state == "open")
        self.assertIn("quick", (await self.chat("nemochonk@quick"))[1]["flags"])
        self.assertIn("quick", (await self.chat("nemochonk"))[1]["flags"])       # whatever is loaded
        self.assertEqual((await self.chat("nemochonk@strata"))[0], 404)           # it isn't here

    async def test_one_that_is_not_here_is_fetched_first(self):
        came = asyncio.Event()

        async def install(paths, engine, stop, tell, chosen=""):
            tell("engine", 1, 2)
            await came.wait()
            if stop.is_set():
                raise hub.Stopped
            self.comes()
        real, engines.install = engines.install, install
        try:
            await self.chat("nemochonk")
            await self.kite.set(self.model(), "engine", "Quick")
            shown = self.kite._model(self.model())
            self.assertEqual((shown["engine"]["title"], shown["engine"]["chosen"], self.row()["value"]), ("llama.cpp", "Quick", "Quick"))
            self.assertTrue(shown["engine"]["getting"])
            self.assertIn("--moe-cache-fit", (await self.chat("nemochonk"))[1]["flags"])      # it goes on meanwhile
            came.set()
            await self.until(lambda: any(one.engine.key == "quick" and one.state == "ready" for one in self.kite.running.values()))
            self.assertIsNone(self.kite._model(self.model())["engine"]["getting"])
        finally:
            engines.install = real

    async def test_choosing_the_old_one_again_stops_the_download(self):
        async def install(paths, engine, stop, tell, chosen=""):
            while not stop.is_set():
                await asyncio.sleep(0.02)
            raise hub.Stopped
        real, engines.install = engines.install, install
        try:
            await self.kite.set(self.model(), "engine", "Quick")
            self.assertEqual(len(self.kite.desk.all), 1)
            await self.kite.set(self.model(), "engine", "llama.cpp")
            self.assertEqual((len(self.kite.desk.all), self.row()["value"]), (0, "llama.cpp"))
            await self.kite.set(self.model(), "engine", "Quick")
            await self.kite.desk.cancel(next(iter(self.kite.desk.all.values())))
            self.assertEqual(self.row()["value"], "llama.cpp")        # a wish that was given up doesn't count
        finally:
            engines.install = real

    async def test_comparing(self):
        self.comes()
        self.assertEqual(await self.kite.compare(self.model()), {"llama.cpp": 50.5, "Quick": 50.5})
        self.assertEqual(len(self.kite.running), 0)                   # as it was before
        self.assertEqual(self.row()["table"], [["Writes here", "50 tokens/s", "–", "50 tokens/s"], ["Reads here", "200 tokens/s", "–", "200 tokens/s"]])
        self.assertEqual((self.row()["value"], self.kite._model(self.model())["measured"]), ("llama.cpp", 50.5))
        await self.chat("nemochonk")
        await self.kite.compare(self.model())
        await self.until(lambda: any(one.engine.key == "llama" and one.state == "ready" for one in self.kite.running.values()))
        await self.kite.unload()

    async def test_a_comparison_takes_the_middle_of_five(self):
        """One text goes much faster than another, so once would say little."""
        self.comes()
        speeds, real = [40, 94, 84, 82, 92, 110, 100, 126, 117, 113], self.kite.to_door

        def to_door(**message):
            if "measure" not in message:
                return real(**message)
            self.kite.measured[message["measure"]].set_result({"predicted_per_second": speeds.pop(0), "reads": 1500})
        self.kite.to_door = to_door
        self.assertEqual(await self.kite.compare(self.model()), {"llama.cpp": 84, "Quick": 113})
        self.assertEqual(speeds, [])

    async def test_stopping_a_comparison(self):
        self.comes()
        test = asyncio.create_task(self.kite.compare(self.model()))
        await self.until(lambda: self.kite.running)
        await self.kite.unload(self.model())
        with self.assertRaises(Problem):
            await test
        await asyncio.sleep(0.1)
        self.assertEqual(len(self.kite.running), 0)

    async def test_speeds_from_before_there_was_a_choice(self):
        labels = self.kite.plan(self.model())[1]
        self.kite.facts["speeds"][self.model().id] = [{"with": {key: label for key, label in labels.items() if key != "engine"}, "speed": 61.5}]
        self.assertEqual(self.kite._model(self.model())["measured"], 61.5)
        self.assertEqual(self.row()["table"], [["Writes here", "62 tokens/s", "–", "–"]])

    def releases(self, *them):
        """What GitHub says of Strata: of each release its version, and the engines it has files for."""
        found = [{"tag_name": tag, "assets": [{"name": name.replace("*", "0.1.x"), "size": 5} for key in keys for name in self.kite.engine_by_key(key).source.files]} for tag, *keys in them]
        real, self.asked = hub.get_json, []
        hub.get_json = lambda url, seconds=30: self.asked.append(url) or found
        self.addCleanup(setattr, hub, "get_json", real)

    def fetched(self, fails=""):
        """Getting an engine, without the getting."""
        async def install(paths, engine, stop, tell, chosen=""):
            if engine.key == fails:
                raise Problem("No connection.")
            tell("engine", 3, 5)
            self.comes(engine.key, chosen)
        real = engines.install
        engines.install = install
        self.addCleanup(setattr, engines, "install", real)

    def line(self):
        return next((one for one in self.kite.state()["updates"] if one["key"] == "strata"), None)

    async def test_strata_is_updated_as_one(self):
        tag = self.kite.engine_by_key("strata").source.tag
        self.assertIsNone(self.line())                  # it isn't here
        with self.assertRaises(Problem):
            await self.kite.look_for_newer("strata")
        self.comes("strata", tag)
        self.comes("strata-qwen4", tag)
        self.assertEqual((self.line()["version"], self.line()["previous"], self.line()["newer"]), (tag, "", None))
        self.releases(("v0.9.10", "strata"), ("v0.9.9", "strata", "strata-qwen4"), ("v0.1.99", "strata"))
        self.fetched()
        found = await self.kite.look_for_newer("strata")
        self.assertIn("/Niko1221/Strata/", self.asked[0])
        self.assertEqual((found["version"], found["size"], [(one["engine"], one["version"]) for one in found["parts"]]), ("v0.9.10", 20, [("strata", "v0.9.10"), ("strata-qwen4", "v0.9.9")]))
        await self.kite.get_newer("strata")
        self.assertEqual((self.line()["version"], self.line()["previous"], self.line()["newer"]["updated"]), ("v0.9.10 and v0.9.9", tag, True))
        self.assertEqual((await self.kite.look_for_newer("strata"))["version"], "")
        self.assertEqual(self.kite.engine_version("llama"), self.kite.engine_by_key("llama").source.tag)
        self.kite.previous_engine("strata")
        self.assertEqual((self.line()["version"], self.line()["previous"], self.line()["newer"]), (tag, "", None))

    async def test_what_came_of_an_update_stays(self):
        tag = self.kite.engine_by_key("strata").source.tag
        self.comes("strata", tag)
        self.comes("strata-qwen4", tag)
        self.releases(("v0.9.9", "strata", "strata-qwen4"))
        self.fetched(fails="strata-qwen4")
        with self.assertRaisesRegex(Problem, "No connection"):
            await self.kite.get_newer("strata")
        newer = self.line()["newer"]
        self.assertEqual((self.line()["version"], newer["version"], newer["size"], newer["step"]), (f"v0.9.9 and {tag}", "v0.9.9", 10, ""))

    async def test_a_new_strata_that_gives_trouble(self):
        engine = self.kite.engine_by_key("strata")
        self.comes("strata", engine.source.tag)
        await self.kite.set(self.model(), "engine", "Strata")
        for version in ("", "v0.9.9"):
            if version:
                self.releases((version, "strata"))
                self.fetched()
                await self.kite.get_newer("strata")
            program = self.kite.build_of(engine).folder / "llama-server"
            program.write_text("#!/usr/bin/python3\nraise SystemExit(1)\n")
            with self.assertRaises(Problem):
                await self.kite.ready(self.model(), by_user=True)
            self.assertEqual("v0.9.9 is newer than the one Kite was tried with" in self.kite.troubles[self.model().id]["text"], bool(version))

    async def test_a_file_of_an_add_on_is_shown_to_the_engine(self):
        """Strata's own way in: a small program beside the add-on."""
        engine = self.kite.engine_by_key("strata")
        self.comes("strata", engine.source.tag)
        await self.kite.set(self.model(), "engine", "Strata")
        settings, labels, flags, need = self.kite.plan(self.model())
        one = engines.Running(1, self.model(), engine, self.kite.build_of(engine), flags, labels, need)
        line, read = one.command()
        self.assertEqual(line, ["/engine/llama-server", "-I", "-B", "/more/2/start.py", "/model/NemoChonk-Nano-IQ2_S.gguf", "/run/kite/e.sock", "32768"])
        self.assertIn((self.paths.addons / "strata/start.py", "/more/2/start.py"), read)
        self.assertTrue((self.paths.addons / "strata/start.py").exists())
        self.assertEqual(set(labels), {"context", "thinking", "engine"})
