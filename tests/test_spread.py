"""A model far larger than the card: its experts are in normal memory, and the
busy ones on the card."""

import os
import tempfile
import unittest
from pathlib import Path

from world import GB, World, gguf

from kite import addons, gguf as reader, manager as manager_module, models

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
        [one] = [self.kite._suggestion(one) for one in self.kite.kite.suggestions if one.name == "nemochonk"]
        self.assertEqual((one["best"], one["have"], one["sizes"][0]["over"]), (0, True, 0))


class Parts(unittest.TestCase):
    def test_experts_in_every_part_are_counted(self):
        with tempfile.TemporaryDirectory() as folder:
            for i in (1, 2):
                gguf(Path(folder) / f"Big-00{'00'}{i}-of-00002.gguf", "nemochonk", 3 << 20, experts=1 << 20)
            [model] = models.Library([folder]).scan()
            self.assertEqual(model.experts, 2 << 20)

    def test_shared_experts_are_not_among_them(self):
        found = [bool(reader.EXPERTS.search(name)) for name in ("blk.1.ffn_up_exps.weight", "blk.1.ffn_gate_chexps.weight", "blk.1.ffn_up_shexp.weight", "blk.1.exp_probs_b.bias")]
        self.assertEqual(found, [True, True, False, False])
