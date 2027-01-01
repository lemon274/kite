"""The parts by themselves."""

import io
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from world import SOURCE, gguf

import hashlib
import os

from kite import addons, fits, getting, gguf as reader, http1, hub, memory, models
from kite.common import Paths, Problem


class Files(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.root = Path(self.folder.name)
        self.addCleanup(self.folder.cleanup)

    def paths(self):
        paths = Paths(self.root)
        paths.make()
        return paths

    def test_reads_a_model(self):
        path = gguf(self.root / "a/Some-Model-7B-Q4_K_M.gguf", "llama", 9000, block_count=2, context_length=8192)
        found = models.Library([self.root]).scan()
        self.assertEqual([(m.name, m.title, m.size, m.scale, m.longest, m.path) for m in found], [("some-model-7b", "Some Model 7B", "Q4_K_M", "7B", 8192, path)])

    def test_damaged_files_are_only_left_out(self):
        gguf(self.root / "Good-Q8_0.gguf", "llama")
        whole = gguf(self.root / "Whole-Q8_0.gguf", "llama", block_count=3).read_bytes()
        (self.root / "Cut.gguf").write_bytes(whole[:60])
        (self.root / "Not.gguf").write_bytes(b"<html>")
        (self.root / "Empty.gguf").write_bytes(b"")
        (self.root / "Huge.gguf").write_bytes(whole[:8] + b"\xff" * 16 + whole[24:])
        library = models.Library([self.root])
        self.assertEqual({m.name for m in library.scan()}, {"good", "whole"})
        self.assertEqual(len(library.troubles), 4)

    def test_two_sizes_of_one_model(self):
        gguf(self.root / "x/Thing-3B-Q4_K_M.gguf", "llama", 4000)
        os.utime(self.root / "x/Thing-3B-Q4_K_M.gguf", (5, 5))
        gguf(self.root / "x/Thing-3B-Q8_0.gguf", "llama", 8000)
        self.assertEqual({m.name: m.size for m in models.Library([self.root]).scan()}, {"thing-3b": "Q4_K_M", "thing-3b:q8_0": "Q8_0"})

    def test_parts_and_companions(self):
        for i in (1, 2):
            gguf(self.root / f"x/Big-70B-Q4_K_M-0000{i}-of-00002.gguf", "llama", 5000)
        gguf(self.root / "x/mmproj-Big-70B-F16.gguf", "clip")
        [model] = models.Library([self.root]).scan()
        self.assertEqual((model.name, len(model.files), model.bytes, model.pictures.name), ("big-70b", 2, 10000, "mmproj-Big-70B-F16.gguf"))

    def test_add_ons(self):
        paths = self.paths()
        (paths.own_addons / "good.py").write_text("def setup(kite):\n    kite.setting('style', 'Style', ['a', 'b'], args=lambda v, m: {'--x': v})\n")
        (paths.own_addons / "bad.py").write_text("def setup(kite):\n    kite.setting('half', 'Half', [1])\n    raise ValueError('no')\n")
        (paths.own_addons / "leaves.py").write_text("import sys\nsys.exit(3)\n")
        (paths.own_addons / "typo.py").write_text("def setup(kite)\n")
        kite, report = addons.load(paths, self.root / "guard")
        errors = {row["name"]: row["error"] for row in report}
        self.assertEqual({name for name, error in errors.items() if error}, {"bad", "leaves", "typo"})
        self.assertIn("style", [one.key for one in kite.settings])
        self.assertNotIn("half", [one.key for one in kite.settings])

    def test_an_add_on_that_took_kite_down_is_left_out(self):
        paths = self.paths()
        (paths.own_addons / "fatal.py").write_text("raise SystemError('not reached')\n")
        (self.root / "guard").write_text("fatal")
        _, report = addons.load(paths, self.root / "guard")
        self.assertIn("left out", next(row["error"] for row in report if row["name"] == "fatal"))

    def test_settings_become_one_command_line(self):
        kite, _ = addons.load(self.paths())
        gguf(self.root / "nvidia/NVIDIA-Nemotron-Labs-Dory2.0-4B-GGUF/x-BF16.gguf", "dory2", context_length=262144)
        [model] = models.Library([self.root / "nvidia"]).scan(kite.suggestions)
        settings = addons.settings_for(kite, model)
        chosen = addons.chosen_for(model, settings, {"loops": "4", "nonsense": "1"}, {"context": "64K"})
        flags = addons.arguments(kite, model, settings, chosen)
        self.assertEqual(model.name, "dory-2.0")
        self.assertEqual(flags["--override-kv"], "dory2.num_loops=int:4,dory2.recurrent_kv_cache_mode=str:per_loop")
        self.assertEqual((flags["--ctx-size"], chosen["thinking"]), (65536, "Full"))

    def test_a_short_model_gets_no_longer_context_than_it_has(self):
        kite, _ = addons.load(self.paths())
        gguf(self.root / "m/Old-1B-Q8_0.gguf", "llama", context_length=16384)
        [model] = models.Library([self.root / "m"]).scan()
        self.assertEqual(addons.chosen_for(model, addons.settings_for(kite, model))["context"], "16K")


class Sums(unittest.TestCase):
    def test_chat_memory(self):
        """Glimmer 1.5: 13 layers over everything and 39 over the last 2,048 tokens."""
        meta = {"general.architecture": "g", "g.block_count": 52, "g.attention.head_count": 32, "g.attention.head_count_kv": [2] * 52, "g.embedding_length": 4096,
                "g.attention.key_length": 128, "g.attention.value_length": 128, "g.attention.sliding_window": 2048, "g.attention.sliding_window_pattern": [1, 1, 1, 0] * 13}
        self.assertAlmostEqual(memory.chat(meta, 32768) / (1 << 20), 513.5, delta=0.1) if memory.chat(meta, 32768) else None
        self.assertGreater(memory.chat(meta, 65536), memory.chat(meta, 32768))

    def test_names(self):
        rows = [{"name": "dory-2.0", "also": ["Dory 2.0", "NVIDIA-Nemotron-Labs-Dory2.0-4B-BF16"], "options": {"loops": ["1", "2", "3", "4"], "thinking": ["Full", "Shorter", "Off"]}},
                {"name": "glimmer-1.5", "also": ["Glimmer 1.5"], "options": {"thinking": ["Low", "High"]}}]
        find = lambda name: (lambda found: (found[0] and found[0]["name"], found[1]))(models.find(rows, name))
        self.assertEqual(find("dory-2.0"), ("dory-2.0", {}))
        self.assertEqual(find("Dory 2.0"), ("dory-2.0", {}))
        self.assertEqual(find("dory-2.0:latest"), ("dory-2.0", {}))
        self.assertEqual(find("dory-2.0@4"), ("dory-2.0", {"loops": "4"}))
        self.assertEqual(find("dory-2.0@4,off"), ("dory-2.0", {"loops": "4", "thinking": "Off"}))
        self.assertEqual(find("gpt-4o"), (None, {}))
        self.assertEqual(find(""), (None, {}))
        for wrong in ("glimer-1.5", "dory", "dory-3", "dory-2.0@9"):
            with self.assertRaises(Problem, msg=wrong):
                find(wrong)

    def test_links(self):
        for text, found in {
            "https://huggingface.co/nvidia/Some-Model": ("nvidia/Some-Model", None),
            "huggingface.co/a/b/blob/main/sub/x%20y.gguf?download=true": ("a/b", "sub/x y.gguf"),
            "hf.co/a/b:Q4_K_M": ("a/b", "Q4_K_M"), "a/b": ("a/b", None), "just words": (None, None), "../../etc": (None, None),
        }.items():
            self.assertEqual(hub.parse(text), found, text)

    def test_effort_in_three_dialects(self):
        for body in ({"reasoning_effort": "low"}, {"reasoning": {"effort": "low"}}, {"output_config": {"effort": "low"}}, {"chat_template_kwargs": {"reasoning_effort": "low"}}):
            self.assertEqual(addons.take_effort(body), "low")
            self.assertNotIn("low", str(body))
        self.assertEqual(addons.take_effort({"thinking": {"type": "disabled"}}), "none")
        self.assertEqual(addons.take_effort({}), "")

    def test_best_size(self):
        sizes = [{"bytes": gb << 30, "bits": bits} for gb, bits in ((60, 16), (14, 6), (9, 4), (5, 2))]
        self.assertEqual(hub.best(sizes, 12 << 30)["bits"], 4)
        self.assertEqual(hub.best(sizes, 2 << 30)["bits"], 4)

    def test_heads(self):
        good = http1.parse_head(b"POST /x HTTP/1.1\r\nHost: a\r\nContent-Length: 3")
        self.assertEqual(good, (["POST", "/x", "HTTP/1.1"], {"host": "a", "content-length": "3"}))
        for bad in (b"POST /x HTTP/1.1\nHost: a", b"POST /x HTTP/1.1\r\nHost: a\r\n folded: b", b"POST /x HTTP/1.1\r\nHost : a", b"POST  /x HTTP/1.1\r\nHost: a",
                    b"POST /x HTTP/1.1\r\nHost: a\r\nHost: b", b"POST /x HTTP/1.1\r\nContent-Length: 1\r\ncontent-length: 1", b"nonsense"):
            with self.assertRaises(http1.Bad, msg=bad):
                http1.parse_head(bad)


class Shop(BaseHTTPRequestHandler):
    """Hugging Face, on a bad day."""
    data, cuts, wrong, seen = b"", 0, 0, []

    def do_GET(self):
        shop = type(self)
        begin = int(self.headers.get("Range", "bytes=0-")[6:].split("-")[0])
        shop.seen.append(begin)
        data = shop.data if shop.wrong <= 0 else b"x" * len(shop.data)
        self.send_response(206 if begin else 200)
        self.send_header("Content-Length", str(len(data) - begin))
        self.end_headers()
        rest = data[begin:]
        if shop.cuts > 0:
            shop.cuts -= 1
            rest = rest[:len(rest) // 2]
        elif shop.wrong > 0:
            shop.wrong -= 1
        try:
            self.wfile.write(rest)
        except ConnectionError:      # the test had enough
            pass

    def log_message(self, *_):
        pass


class Fetching(unittest.TestCase):
    def setUp(self):
        self.shop = ThreadingHTTPServer(("127.0.0.1", 0), Shop)
        threading.Thread(target=self.shop.serve_forever, daemon=True).start()
        self.addCleanup(self.shop.server_close)
        self.addCleanup(self.shop.shutdown)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.addCleanup(setattr, hub, "SPARE", hub.SPARE)
        hub.SPARE = 0                  # the tests may run where there isn't much room
        self.path = Path(folder.name) / "m/x.gguf"
        Shop.data, Shop.cuts, Shop.wrong, Shop.seen = os.urandom(3 << 20), 0, 0, []
        self.sha, self.stop, self.told = hashlib.sha256(Shop.data).hexdigest(), threading.Event(), []

    def fetch(self, sha=None):
        return hub.fetch(f"http://127.0.0.1:{self.shop.server_port}/x", self.path, len(Shop.data), sha or self.sha, self.stop, lambda what, done: self.told.append((what, done)))

    def test_whole(self):
        self.fetch()
        self.assertEqual(self.path.read_bytes(), Shop.data)
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])

    def test_goes_on_after_a_cut(self):
        Shop.cuts = 1
        self.fetch()
        self.assertEqual(self.path.read_bytes(), Shop.data)
        self.assertGreater(Shop.seen[1], 0)
        self.assertIn("waiting", [what for what, _ in self.told])

    def test_goes_on_after_a_restart(self):
        self.path.parent.mkdir()
        self.path.with_name("x.gguf.part").write_bytes(Shop.data[:1 << 20])
        self.fetch()
        self.assertEqual((self.path.read_bytes(), Shop.seen), (Shop.data, [1 << 20]))

    def test_damaged_once_and_twice(self):
        Shop.wrong = 1
        self.fetch()
        self.assertEqual(self.path.read_bytes(), Shop.data)
        self.path.unlink()
        Shop.wrong = 5
        with self.assertRaises(Problem):
            self.fetch()
        self.assertEqual(list(self.path.parent.iterdir()), [])

    def test_pause(self):
        self.stop.set()
        with self.assertRaises(hub.Stopped):
            self.fetch()
        self.assertFalse(self.path.exists())

    def test_disk_too_small(self):
        with self.assertRaises(Problem) as caught:
            hub.room_for(self.path.parent.parent, 1 << 60)
        self.assertIn("Not enough room", caught.exception.text)


def pc(card, free, total=0):
    return fits.PC(card << 30, free << 30, (total or free + 10) << 30)


class Fits(unittest.TestCase):
    """What Kite says of a size before it is downloaded."""

    def judge(self, size, this, experts=0, table=0, longest=1 << 20, each=25600):
        meta = fits.facts_of("x", {"context_length": longest, **({"expert_count": experts, "expert_used_count": 8} if experts else {})})
        return fits.judge(meta, int(size * (1 << 30)), int(table * (1 << 30)), this, lambda tokens: tokens * each)

    def test_one_that_is_on_the_card_as_a_whole(self):
        one = self.judge(9, pc(12, 30))
        self.assertEqual((one["level"], one["text"], one["context"]), ("fits", "Fits on your card. Room for 64K of context.", 65536))
        self.assertEqual(self.judge(9, pc(12, 30), longest=8192)["context"], 8192)       # it has no more itself
        self.assertEqual(self.judge(9, pc(12, 30), longest=5000)["context"], 5000)
        self.assertEqual((self.judge(11, pc(12, 30))["level"], self.judge(11, pc(12, 30))["context"]), ("tight", 16384))

    def test_one_that_is_larger_than_the_card(self):
        self.assertEqual((self.judge(14, pc(12, 30))["level"], self.judge(14, pc(12, 30))["context"]), ("slow", 0))
        self.assertEqual(self.judge(60, pc(12, 30))["level"], "large")
        one = self.judge(12, fits.PC(12 << 30, 30 << 30, 60 << 30, 16 << 30))        # others have 4 GB of the card
        self.assertEqual((one["level"], one["context"]), ("tight", 32768))
        self.assertIn("needs 13.4 GB of your card, and 12.0 GB is free now", one["more"])

    def test_a_mixture_of_experts_needs_normal_memory(self):
        for this, level, words in ((pc(12, 50), "fits", "about 28.0 GB of normal memory"), (pc(12, 30), "tight", "leaves 2.0 GB for everything else"),
                                   (pc(12, 20, 60), "tight", "close other programs first"), (pc(12, 20, 30), "large", "this PC can spare 26.0 GB at most")):
            one = self.judge(28.41 + 20, this, experts=256, table=20)
            self.assertEqual(one["level"], level, one)
            self.assertIn(words, one["more"])
        self.assertIn("20.0 GB of the download is a word table. It stays on the disk", one["more"])

    def test_it_says_nothing_when_it_knows_too_little(self):
        self.assertIsNone(fits.judge({}, 5 << 30, 0, pc(12, 30), lambda tokens: 0))
        self.assertIsNone(self.judge(9, pc(0, 30)))              # the card can't be seen

    def test_the_largest_this_pc_is_good_for_does_fit(self):
        for card, total in ((16, 60), (8, 31), (24, 125), (12, 15)):
            most = fits.largest(fits.PC(0, 0, total << 30, card << 30))
            idle = fits.PC(card - 1 << 30, total - 4 << 30, total << 30, card << 30)      # with the rest closed
            self.assertEqual(self.judge(most["whole"]["bytes"] / (1 << 30), idle)["level"], "fits")
            if most["experts"]:
                self.assertGreater(most["experts"]["bytes"], most["whole"]["bytes"])
                self.assertEqual(self.judge(most["experts"]["bytes"] / (1 << 30) - 0.01, idle, experts=256)["level"], "fits", (card, total))
        self.assertIsNone(most["experts"])                       # too little normal memory for more than the card has
        self.assertIsNone(fits.largest(fits.PC(0, 0, 60 << 30, 0)))

    def test_which_is_best(self):
        of = lambda *levels: [level and {"level": level} for level in levels]
        self.assertEqual(fits.best(of("large", "fits", "fits"), [9, 5, 3]), 1)
        self.assertEqual(fits.best(of("large", "tight", "slow"), [9, 5, 3]), 1)
        self.assertEqual(fits.best(of("large", "slow", "slow"), [9, 5, 3]), 2)
        self.assertIsNone(fits.best(of(None, None), [9, 5]))

    def test_the_first_bytes_of_a_file_are_enough(self):
        with tempfile.TemporaryDirectory() as place:
            whole = gguf(Path(place) / "a.gguf", "x", context_length=4096, expert_count=8, **{"tokenizer.ggml.tokens": list(range(500))}).read_bytes()
        self.assertEqual(reader.begin(io.BytesIO(whole[:400])), {"general.architecture": "x", "x.context_length": 4096, "x.expert_count": 8})
        self.assertEqual(reader.begin(io.BytesIO(b"<html>")), {})

    def test_what_is_suggested_says_enough_of_itself(self):
        with tempfile.TemporaryDirectory() as folder:
            kite, _ = addons.load(Paths(folder))
        found = {one.name: [fit["level"] for fit in getting.advised(one, kite, pc(14, 50))[0]] for one in kite.suggestions}
        self.assertEqual(found, {"ajax-9b": ["fits", "fits"], "dory-2.0": ["fits", "fits"], "glimmer-1.5": ["slow", "fits"], "nemochonk": ["fits", "fits"], "qwen4": ["fits", "fits"], "agnes-3.1": ["fits", "fits"], "inkling-2": ["fits", "fits"]})


class Looking(unittest.TestCase):
    """What a link or a name leads to, with Hugging Face's answers made up."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.kite, _ = addons.load(Paths(folder.name))
        self.answers = {}
        real = hub.get_json
        hub.get_json = lambda url, seconds=30: next(answer for part, answer in self.answers.items() if part in url)
        self.addCleanup(setattr, hub, "get_json", real)

    def repo(self, name, *files):
        self.answers[f"/api/models/{name}?"] = {"id": name, "sha": "abc", "siblings": [{"rfilename": file, "size": size, "lfs": {"sha256": "1"}} for file, size in files]}

    def look(self, text):
        return getting.look(text, self.kite, pc(12, 50))

    def test_a_link_to_a_model_in_another_form_finds_the_suggestion(self):
        one = next(one for one in self.kite.suggestions if one.name == "dory-2.0")
        for _, place, size, _ in one.sizes:
            repo, file = (one.repo, place) if "/" not in place else ("/".join(place.split("/")[:2]), place.split("/")[2])
            self.repo(repo, (file, size))
        for text in ("https://huggingface.co/nvidia/NVIDIA-Nemotron-Labs-Dory2.0-4B-NVFP4", "dory-2.0", "Dory 2.0", one.repo):
            self.assertEqual(self.look(text)["name"], "dory-2.0", text)

    def test_a_suggestion_of_which_one_size_is_gone(self):
        one = next(one for one in self.kite.suggestions if one.name == "dory-2.0")
        self.repo(one.repo, (one.sizes[0][1], one.sizes[0][2]))
        self.repo("netprojects/Nemotron-Labs-Dory2.0-4B-GGUF", ("other.gguf", 5))
        self.assertEqual([size["title"] for size in self.look("dory-2.0")["sizes"]], ["Best answers"])

    def test_an_adapter_comes_with_every_size_and_is_none(self):
        one = next(one for one in self.kite.suggestions if one.name == "ajax-9b")
        files = [(file, size) for _, file, size, _ in one.sizes] + [(one.adapter, 300), (one.extra[0], 900)]
        self.repo(one.repo, *files)
        for text, count in ((one.repo, 2), (f"{one.repo}:all", 2)):
            found = self.look(text)
            self.assertEqual([[item["name"] for item in size["items"]] for size in found["sizes"]], [[file, one.adapter, one.extra[0]] for file, _ in files[:count]], text)
            self.assertIn("Odysseus", found["warning"])
        self.repo(one.repo, *files[:2])         # without it, it would be another model
        with self.assertRaisesRegex(Problem, "ajax-adapter-f32.gguf isn't on Hugging Face"):
            self.look(one.repo)

    def test_what_exactly_a_size_is(self):
        one = next(one for one in self.kite.suggestions if one.name == "glimmer-1.5")
        own, other = one.sizes[0], one.sizes[1]
        self.repo(one.repo, (own[1], own[2]), (one.extra[0], 1 << 30))
        self.repo("unsloth/Muse-Glimmer-1.5-30B-GGUF", (other[1].split("/")[2], other[2]))
        for name in (one.repo, "unsloth/Muse-Glimmer-1.5-30B-GGUF"):
            self.answers[f"/api/models/{name}?"]["gguf"] = {"total": 27854794240}
        first, second = getting.summary(self.look("glimmer-1.5"))["sizes"]
        self.assertEqual((first["quant"], first["bits_each"], first["from"], first["file"], first["pictures"]), ("INT4-Q4_K", 4.5, one.repo, own[1], 1 << 30))
        self.assertEqual((second["quant"], second["bits_each"], second["from"]), ("UD-Q2_K_XL", 3.6, "unsloth/Muse-Glimmer-1.5-30B-GGUF"))
        [size] = getting.summary(self.look("unsloth/Muse-Glimmer-1.5-30B-GGUF"))["sizes"]
        self.assertEqual((size["title"], size["quant"], size["bits_each"], size["pictures"]), ("UD-Q2_K_XL", "UD-Q2_K_XL", 3.6, 0))
        self.repo("a/One-7B-GGUF", ("deep/One-7B-Q8_0-00001-of-00002.gguf", 4 << 30), ("deep/One-7B-Q8_0-00002-of-00002.gguf", 3 << 30), ("One.gguf", 5))
        self.assertEqual([(size["quant"], size["bits_each"]) for size in getting.summary(self.look("a/One-7B-GGUF"))["sizes"]], [("Q8_0", 0), ("", 0)])   # nothing is made up

    def two_files(self):
        """Qwen4 as it is there: a folder for each size, and the last file of each is its table."""
        folder = "unsloth/Qwen4-35B-A3B-GGUF"
        self.repo(folder, *((f"{size}/Qwen4-35B-A3B-{size}-0000{i}-of-00002.gguf", length) for size, *parts in (("UD-Q6_K_XL", 30 << 30, 21 << 30), ("UD-IQ4_XS", 20 << 30, 11 << 30), ("UD-Q4_K_XL", 24 << 30, 11 << 30)) for i, length in enumerate(parts, 1)),
                  ("mmproj-BF16.gguf", 1 << 30))
        self.answers[f"/api/models/{folder}?"]["gguf"] = {"architecture": "qwen4exp"}
        asked, real = [], hub.urllib.request.urlopen
        self.addCleanup(setattr, hub.urllib.request, "urlopen", real)

        def header(request, timeout):
            asked.append(request.full_url)
            with tempfile.TemporaryDirectory() as place:
                return io.BytesIO(gguf(Path(place) / "a.gguf", "qwen4exp", 1 << 20, table=1 << 19, context_length=1 << 20, expert_count=256, expert_used_count=8).read_bytes()[:1 << 18])
        hub.urllib.request.urlopen = header
        return folder, asked

    def test_a_suggestion_in_two_files_comes_whole(self):
        self.two_files()
        found = getting.look("qwen4", self.kite, pc(14, 50))
        self.assertEqual((found["best"], [(size["bytes"] >> 30, len(size["items"])) for size in found["sizes"]]), (0, [(51, 3), (31, 3)]))
        self.assertEqual(getting.look("qwen4", self.kite, pc(7, 26))["best"], 1)

    def test_every_size_of_a_suggestion_can_be_seen(self):
        folder, asked = self.two_files()
        found = getting.look(f"{folder}:all", self.kite, pc(7, 26))
        self.assertEqual(len(asked), 3)              # what it is, and the tables: two of them share one
        self.assertEqual([size["title"] for size in found["sizes"]], ["UD-Q6_K_XL", "UD-Q4_K_XL", "UD-IQ4_XS"])
        self.assertEqual((found["sizes"][found["best"]]["title"], found["missing"]), ("UD-IQ4_XS", ""))
        self.assertEqual([size["fit"]["level"] for size in found["sizes"]], ["tight", "tight", "fits"])
        self.assertIn("it has 256, and each word uses 8", found["mixture"])
        [size] = getting.look(f"https://huggingface.co/{folder}/tree/main/UD-Q4_K_XL", self.kite, pc(7, 26))["sizes"]
        self.assertEqual(size["title"], "UD-Q4_K_XL")

    def test_something_like_a_suggestion_is_not_it(self):
        self.repo("someone/Muse-Glimmer-1.5-30B-Example", ("Muse-Glimmer-1.5-30B-Example-Q4_K_M.gguf", 5 << 30))
        self.assertEqual(self.look("someone/Muse-Glimmer-1.5-30B-Example")["repo"], "someone/Muse-Glimmer-1.5-30B-Example")
        one = next(one for one in self.kite.suggestions if one.name == "dory-2.0")
        self.repo(one.repo, (one.sizes[0][1], one.sizes[0][2]), ("Dory2.0-4B-Q4_K_M.gguf", 3 << 30))
        found = self.look(f"https://huggingface.co/{one.repo}/blob/main/Dory2.0-4B-Q4_K_M.gguf")
        self.assertEqual(([size["title"] for size in found["sizes"]], found["missing"]), (["Q4_K_M"], ""))

    def test_a_size_that_is_not_there_is_said(self):
        self.repo("a/One-7B-GGUF", ("One-7B-Q8_0.gguf", 7 << 30), ("One-7B-Q4_K_M.gguf", 4 << 30))
        self.assertEqual(self.look("a/One-7B-GGUF:Q5_K_M")["missing"], "Q5_K_M")
        self.assertEqual(self.look("a/One-7B-GGUF:q4_k_m")["missing"], "")
        self.assertEqual(self.look("https://huggingface.co/a/One-7B-GGUF/blob/main/README.md")["missing"], "")

    def test_sizes_parts_and_pictures(self):
        self.repo("me/Thing-7B-GGUF", ("Thing-7B-Q8_0.gguf", 7 << 30), ("sub/Thing-7B-F16-00001-of-00002.gguf", 8 << 30), ("sub/Thing-7B-F16-00002-of-00002.gguf", 7 << 30),
                  ("mmproj-Thing-F16.gguf", 1 << 30), ("Thing-imatrix.gguf", 5), ("../evil.gguf", 5), ("README.md", 5))
        found = self.look("https://huggingface.co/me/Thing-7B-GGUF")
        self.assertEqual([(size["title"], len(size["items"])) for size in found["sizes"]], [("F16", 3), ("Q8_0", 2)])
        self.assertEqual((found["title"], found["best"]), ("Thing 7B", 1))

    def test_words_give_a_list(self):
        self.answers["/api/models?"] = [{"id": "a/b", "downloads": 5}]
        self.assertEqual(self.look("some words"), {"list": [{"repo": "a/b", "downloads": 5}]})
