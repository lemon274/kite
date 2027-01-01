"""Temperature and the like: the maker's values, unless the user or an app gives others."""

import json
import unittest
from pathlib import Path
from types import SimpleNamespace

from world import World, gguf

from kite import hub, sampling
from kite.common import Problem, read_json

NAMES = tuple(sampling.VALUES)


class Makers(unittest.TestCase):
    """What Hugging Face says, made up."""

    def setUp(self):
        self.there, self.asked, real = {}, [], hub.get_json

        def get(url, seconds=30):
            self.asked.append(url)
            for repo, answer in self.there.items():
                if f"/{repo}/resolve/main/generation_config.json" in url:
                    return answer
            raise Problem("It isn't there, or it isn't public.", 404)
        hub.get_json = get
        self.addCleanup(setattr, hub, "get_json", real)

    def test_the_one_who_made_the_model_is_asked_first(self):
        self.there = {"Qwen/Qwen4": {"temperature": 1.0, "top_k": 20, "top_p": 0.95, "do_sample": True, "eos_token_id": 5}, "a/Qwen4-GGUF": {"temperature": 0.1}}
        self.assertEqual(hub.recommended("a/Qwen4-GGUF", "Qwen/Qwen4"), {"from": "Qwen/Qwen4", "values": {"temperature": 1.0, "top_k": 20, "top_p": 0.95}})
        self.assertEqual(hub.recommended("a/Qwen4-GGUF")["values"], {"temperature": 0.1})

    def test_one_that_says_nothing(self):
        self.there = {"a/One": {"eos_token_id": 5}, "a/Two": ["odd"]}
        for repo in ("a/One", "a/Two", "a/Three"):
            self.assertEqual(hub.recommended(repo), {"from": "", "values": {}})

    def test_what_a_model_was_made_from(self):
        for said, base in (("Qwen/Qwen4", "Qwen/Qwen4"), (["Qwen/Qwen4", "b/c"], "Qwen/Qwen4"), (None, ""), ([], ""), ("../../x", ""), (5, "")):
            self.assertEqual(hub.base_of({"cardData": {"base_model": said}}), base)
        self.assertEqual(hub.base_of({"cardData": None}), "")

    def test_numbers(self):
        self.assertEqual([sampling.number("temperature", text) for text in ("0.7", "0,7", " 1 ", "1.0")], [0.7, 0.7, 1, 1])
        for key, text in (("temperature", "hot"), ("temperature", "nan"), ("temperature", "-1"), ("top_p", "1.1"), ("top_k", "2.5"), ("top_k", "inf")):
            with self.assertRaises(Problem, msg=(key, text)):
                sampling.number(key, text)
        self.assertEqual(sampling.good({"temperature": 99, "top_p": True, "top_k": "4", "min_p": 0.949999988, "repetition_penalty": 1.1}), {"min_p": 0.95, "repeat_penalty": 1.1})


class Sampling(World):
    models = ("small", "glimmer", "tabled")

    async def sent(self, name="tiny-thinker-1b", path="/v1/chat/completions", **more):
        _, answer = await self.ask(path, {"model": name, "messages": [{"role": "user", "content": "hello"}], **more})
        return {key: value for key, value in answer["body"].items() if key in (*NAMES, "repetition_penalty")}

    def shown(self, name="tiny-thinker-1b"):
        found = self.kite._model(self.kite.model(name))["sampling"]
        return found, {one["key"]: (one["maker"], one["own"]) for one in found["values"]}

    async def test_nobody_has_to_set_anything(self):
        self.assertEqual(await self.sent(), {})
        found, values = self.shown()
        self.assertEqual((found["known"], list(values), values["temperature"]), (False, list(NAMES), ("0.8", "")))
        found, values = self.shown("glimmer-1.5")            # its add-on knows
        self.assertEqual((found["known"], values["temperature"], values["top_k"]), (True, ("1", ""), ("64", "")))

    async def test_the_users_own_count_at_once_and_the_apps_win(self):
        await self.sent()
        [before] = self.kite.running
        await self.kite.set(self.kite.model("tiny-thinker-1b"), "temperature", "0,3")
        await self.kite.set(self.kite.model("tiny-thinker-1b"), "repeat_penalty", "1.1")
        self.assertEqual(await self.sent(), {"temperature": 0.3, "repeat_penalty": 1.1})
        self.assertEqual(await self.sent(temperature=0, repetition_penalty=1.2), {"temperature": 0, "repetition_penalty": 1.2})
        self.assertEqual(await self.sent(temperature=None), {"temperature": 0.3, "repeat_penalty": 1.1})
        self.assertEqual(await self.sent(path="/v1/messages"), {"temperature": 0.3, "repeat_penalty": 1.1})
        self.assertEqual(await self.sent(path="/v1/embeddings"), {})
        self.assertEqual(list(self.kite.running), [before])          # it wasn't loaded again
        self.assertEqual(self.shown()[1]["temperature"], ("0.8", "0.3"))
        self.assertEqual(await self.sent("glimmer-1.5"), {})         # each model has its own

    async def test_going_back(self):
        model = self.kite.model("tiny-thinker-1b")
        for key, value in (("temperature", "0.3"), ("top_k", "5"), ("min_p", "0.1")):
            await self.kite.set(model, key, value)
        await self.kite.set(model, "top_k", "default")
        self.assertEqual(await self.sent(), {"temperature": 0.3, "min_p": 0.1})
        self.assertEqual(read_json(self.paths.settings, {})["sampling"], {model.id: {"temperature": 0.3, "min_p": 0.1}})
        await self.kite.set(model, "sampling", "")
        self.assertEqual((await self.sent(), read_json(self.paths.settings, {})["sampling"]), ({}, {}))
        with self.assertRaisesRegex(Problem, "Top P is a number from 0 to 1"):
            await self.kite.set(model, "top_p", "7")

    async def test_what_hugging_face_said_goes_along(self):
        self.kite.facts["makers"]["someone/Tiny-Thinker-1B-GGUF"] = {"from": "someone/Tiny-Thinker-1B", "values": {"temperature": 0.6, "top_k": 20, "top_p": 9}}
        self.assertEqual(await self.sent(), {"temperature": 0.6, "top_k": 20})
        await self.kite.set(self.kite.model("tiny-thinker-1b"), "temperature", "0.2")
        self.assertEqual(await self.sent(), {"temperature": 0.2, "top_k": 20})
        found, values = self.shown()
        self.assertEqual((found["known"], found["from"], values["temperature"], values["min_p"]), (True, "someone/Tiny-Thinker-1B", ("0.6", "0.2"), ("0.05", "")))
        # An add-on knows better, and llama.cpp starts with what it says.
        self.kite.facts["makers"]["meta-models/Muse-Glimmer-1.5-30B-GGUF"] = {"from": "x/y", "values": {"temperature": 0.1, "top_k": 3}}
        self.assertEqual((await self.sent("glimmer-1.5"), self.shown("glimmer-1.5")[0]["from"]), ({}, ""))

    async def test_the_models_kite_suggests_have_theirs_built_in(self):
        for one in self.kite.kite.suggestions:
            model = SimpleNamespace(kind=one.kind, meta={"general.name": one.title}, path=Path(one.sizes[0][1]), table=0, drafts=0, experts=0, pictures=None, fact=lambda *_: None)
            flags = {}
            for kinds, make, _ in self.kite.kite.flag_makers:
                if kinds and one.kind in kinds:
                    flags.update(make(model, {}))
            values, carried = sampling.makers(self.kite.kite, model, {}, flags, {})
            self.assertTrue({"temperature", "top_p", "top_k", "min_p"} <= set(values), one.title)
            self.assertEqual(carried, {})
        self.kite.facts["makers"]["unsloth/Qwen4-35B-A3B-GGUF"] = {"from": "x/y", "values": {"repeat_penalty": 1.5}}
        self.assertEqual(await self.sent("qwen4"), {})

    async def test_what_the_file_says(self):
        gguf(self.paths.models / "someone/Says-1B-GGUF/Says-1B-Q8_0.gguf", "llama", block_count=4, embedding_length=256, context_length=4096, **{"attention.head_count": 4, "general.sampling.temp": 0.4, "general.sampling.top_k": 7})
        self.kite.facts["makers"]["someone/Says-1B-GGUF"] = {"from": "someone/Says-1B", "values": {"temperature": 0.9, "min_p": 0.2}}
        await self.kite.scan()
        name = next(one.name for one in self.kite.models() if "says" in one.name)
        values = self.shown(name)[1]
        self.assertEqual((values["temperature"], values["top_k"], values["min_p"]), (("0.4", ""), ("7", ""), ("0.2", "")))
        self.assertEqual(await self.sent(name), {"min_p": 0.2})      # llama.cpp reads the others in the file by itself

    async def test_the_makers_values_for_quick_answers(self):
        qwen = self.kite.model("qwen4")
        self.assertEqual(self.shown("qwen4")[1]["temperature"], ("1", ""))
        await self.kite.set(qwen, "thinking", "Off")
        values = self.shown("qwen4")[1]
        self.assertEqual((values["temperature"], values["presence_penalty"]), (("0.7", ""), ("1.5", "")))
        await self.kite.set(qwen, "temperature", "0.2")
        self.assertEqual(await self.sent("qwen4"), {"temperature": 0.2, "top_p": 0.8, "presence_penalty": 1.5})

    async def test_they_are_fetched_with_a_model_and_on_request(self):
        asked = []
        hub.recommended = lambda repo, base="": asked.append((repo, base)) or {"from": base or repo, "values": {"temperature": 0.5}}
        await self.kite._learn("a/New-GGUF", "a/New")
        self.assertEqual(self.kite.facts["makers"]["a/New-GGUF"]["from"], "a/New")
        real, hub.files = hub.files, lambda repo: {"base": "someone/Tiny-Thinker-1B"}
        self.addCleanup(setattr, hub, "files", real)
        await self.kite.makers_values(self.kite.model("tiny-thinker-1b"))
        self.assertEqual(asked, [("a/New-GGUF", "a/New"), ("someone/Tiny-Thinker-1B-GGUF", "someone/Tiny-Thinker-1B")])
        self.assertEqual(self.shown()[1]["temperature"], ("0.5", ""))
        self.assertTrue(json.dumps(self.kite.state()))

    async def test_the_users_own_folders_stay_private(self):
        gguf(self.root / "jo/secret/Mine-1B-Q8_0.gguf", "llama", block_count=4, embedding_length=256, context_length=4096, **{"attention.head_count": 4})
        self.kite.change("folder_add", str(self.root / "jo/secret"))
        await self.kite.scan()
        mine = next(one for one in self.kite.models() if "mine" in one.name)
        hub.recommended = hub.files = lambda *_: self.fail("it asked")
        with self.assertRaisesRegex(Problem, "has no such values"):
            await self.kite.makers_values(mine)
        self.assertTrue(self.shown(mine.name)[0]["asked"])


if __name__ == "__main__":
    unittest.main()
