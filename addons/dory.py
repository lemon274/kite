"""NVIDIA Nemotron Labs Dory 2.0: a looped model. Part of it runs over each
word one to four times. The official llama.cpp can't run it yet, so it gets
NVIDIA's own branch, at the commit its model card names."""

from kite.addons import Git, take_effort, template

KINDS = ["dory2"]


def setup(kite):
    kite.engine("dory", "NVIDIA's llama.cpp for Dory", Git(
        "https://github.com/shan18/llama.cpp.git", "c7a2009584dce855eb7dece379010e89f1ceb521"), kinds=KINDS)

    kite.setting("loops", "Loops", [1, 2, 3, 4], default=2, models=KINDS, names=True,
                 help="How many times Dory goes over each word before writing it. Replies get shorter with more loops, so 2 takes about as long as 1. NVIDIA advises 2.",
                 table=[["Maths test", "75 %", "91 %", "93 %", "95 %"],
                        ["Fixing real code", "47 %", "62 %", "64 %", "66 %"],
                        ["Time for a word", "1x", "1.4x", "1.8x", "2.2x"]],
                 # Always given: the file itself says 4.
                 args=lambda loops, model: {"--override-kv": f"dory2.num_loops=int:{loops}"})

    kite.setting("thinking", "Thinking", ["Full", "Shorter", "Off"], models=KINDS,
                 help="It works things out before it answers. Used when an app doesn't say.", request=think)

    kite.setting("cache", "Chat memory", {"Best answers": "per_loop", "Smaller": "last_loop"}, models=KINDS, more=True,
                 help="Smaller keeps one copy of the chat instead of one for each loop. Long chats suffer from it.",
                 args=lambda mode, model: {"--override-kv": f"dory2.recurrent_kv_cache_mode=str:{mode}"})

    # NVIDIA's own values; the file doesn't carry them.
    kite.flags(KINDS, lambda model, chosen: {"--temp": 1.0, "--top-p": 0.95, "--top-k": 0, "--min-p": 0, "--repeat-penalty": 1})
    kite.memory(KINDS, chat_memory)

    kite.suggest("dory-2.0", "Dory 2.0", by="NVIDIA", kind="dory2", about="Small and quick, and thinks in loops. 4B",
                 repo="nvidia/NVIDIA-Nemotron-Labs-Dory2.0-4B-GGUF", stems=["nemotron-labs-dory2.0-4b", "nvidia-nemotron-labs-dory2.0-4b"],
                 sizes=[("Best answers", "NVIDIA-Nemotron-Labs-Dory2.0-4B-BF16.gguf", 8243634912, "NVIDIA's own file"),
                        ("Faster", "netprojects/Nemotron-Labs-Dory2.0-4B-GGUF/Nemotron-Labs-Dory2.0-4B-Q8_0.gguf", 4386247616, "Half the size, nearly the same answers")],
                 facts={"context_length": 1 << 18})


def think(how, request):
    effort = take_effort(request.body)
    if effort:
        how = "Off" if effort in ("none", "minimal", "off") else "Shorter" if effort in ("low", "medium") else "Full"
    template(request.body, enable_thinking=how != "Off", **({"medium_effort": True} if how == "Shorter" else {}))


def chat_memory(model, chosen, tokens):
    loops = int(chosen.get("loops", 2))
    copies = 6 if chosen.get("cache") == "Smaller" else 3 + 3 * loops
    return tokens * 4096 * copies + (12 + 11 * loops) * 900 * 1024
