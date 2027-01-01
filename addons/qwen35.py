"""PewDiePie's Ajax 9B: Alibaba's Qwen 3.5 9B, trained further to search the web and to work
with tools. The official llama.cpp runs it. What it learned is in a file of its own, an adapter,
which Kite gets with either size and always gives to llama.cpp."""

from kite import memory
from kite.addons import called

KINDS = ["qwen35"]


def setup(kite):
    # Its maker names the temperature, and leaves the others as llama.cpp has them.
    kite.flags(KINDS, lambda model, chosen: {"--temp": 1.0, "--top-p": 0.95, "--top-k": 40, "--min-p": 0.05} if ajax(model) else {})

    # As in llama.py, but on, as its maker has it: it wrote 113 tokens/s with it, and 66 without.
    kite.setting("ahead", "Write ahead", {"Off": None, "On": 3}, default="On", models=ajax, more=True,
                 help="A small part of the model guesses the next words, and the rest only checks them. The answers stay as good, and it is much quicker when the whole model is on the card.",
                 args=lambda words, model: {"--spec-type": "draft-mtp", "--spec-draft-n-max": words} if words else {})

    # One of every four layers looks back over the chat; the others keep one short summary.
    # The part that guesses words is one layer more.
    kite.memory(KINDS, count)

    kite.suggest("ajax-9b", "Ajax 9B", by="PewDiePie", kind="qwen35", about="For searching the web and work with tools in Odysseus, and it can look at pictures. 9B",
                 warning="Only for the app Odysseus. It was trained for the tools there, and its maker advises against using it in any other app. In ordinary chat apps, such as Open WebUI, its tools may not work.",
                 repo="pewdsiepie/Ajax-9B-GGUF", stems=["ajax-9b", "ajax-base"], adapter="ajax-adapter-f32.gguf", extra=["mmproj-ajax-f16.gguf"],
                 sizes=[("Best answers", "ajax-base-Q8_0.gguf", 9786068640, "Practically the original"),
                        ("Lighter", "ajax-base-Q4_K_M.gguf", 5780098720, "The one its maker tested. For a card of 8 GB")],
                 facts={"context_length": 1 << 18, "block_count": 33, "embedding_length": 4096, "attention.head_count": 16, "attention.head_count_kv": 4,
                        "attention.key_length": 256, "attention.value_length": 256, "full_attention_interval": 4})


def ajax(model):
    return called(model, "ajax")


def count(model, chosen, tokens):
    layers, every, looking = model.fact("block_count"), model.fact("full_attention_interval"), model.fact("attention.head_count_kv")
    if not layers or not every or not isinstance(looking, int):
        return memory.chat(model.meta, tokens)
    return (layers // every + 1) * tokens * looking * (model.fact("attention.key_length", 256) + model.fact("attention.value_length", 256)) * 2 + (200 << 20)
