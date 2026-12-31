"""Alibaba's Qwen4: 35B, of which each word uses only 3B, and beside it a table
of word pairs that stays on the disk. Its experts live in normal memory as far as
they don't fit on the card; see "experts" and the table in llama.py.

Agnes AI's Agnes 3.1 Flash is built the same way, with 48 layers instead of 40, so the
same llama.cpp runs it."""

from kite.addons import called, take_effort, template

KINDS = ["qwen4exp"]
QUICK = {"temperature": 0.7, "top_p": 0.8, "presence_penalty": 1.5}      # Qwen's own values for answers without thinking
LEVELS = {"Off": "off", "Short": "low", "Long": "high", "Longest": "xhigh"}
REPO = "unsloth/Qwen4-35B-A3B-GGUF"
HELP = "How long it works things out before it answers. Better answers, a longer wait. Used when an app doesn't say."


def setup(kite):
    kite.setting("thinking", "Thinking", LEVELS, default="Long", models=lambda model: model.kind in KINDS and not agnes(model), names=True, engine=None,
                 help=HELP, request=think)

    # Agnes knows the same words, and Agnes AI's own default is the longest. It gives no other values for answers without thinking.
    kite.setting("thinking", "Thinking", LEVELS, default="Longest", models=lambda model: model.kind in KINDS and agnes(model), names=True, engine=None,
                 help=HELP, request=levels)

    # As in llama.py, but here it is quicker to send an expert to the card than to have the processor
    # work it out. Measured with 16 GB of card: 95 tokens/s, against 65 with the share that suits
    # NemoChonk. A long text took 0.2 GB more than llama.cpp reckons with, so less has to stay free.
    kite.setting("experts", "Experts", {"Follow the subject": True, "Stay where they are": False}, models=KINDS, more=True,
                 help="The ones a chat uses most move to the card, and the others wait in normal memory. Staying where they are is slower, for when that gives trouble.",
                 args=lambda follow, model: {"--moe-cache-fit": True, "--fit-target": 1024, "--ubatch-size": 2048, "--batch-size": 2048} if follow else {})

    # Qwen's own values, for when it thinks, and Agnes AI's; see think() for the others.
    kite.flags(KINDS, lambda model, chosen: {"--temp": 1.0, "--top-p": 0.95, "--top-k": 20, "--min-p": 0})

    kite.sampling(KINDS, lambda model, chosen: QUICK if chosen.get("thinking") == "Off" and not agnes(model) else {})

    # One of every four layers looks back over the chat, each with a small index; the others keep one short summary.
    # That makes ten of Qwen4's forty, and twelve of Agnes's 48. The file counts the part that guesses words as one more.
    kite.memory(KINDS, lambda model, chosen, tokens: (model.fact("block_count") or 41) // 4 * (tokens * (1024 + 256) * 2 + (6 << 20)) + (4 << 20))

    kite.suggest("qwen4", "Qwen4 35B", by="Alibaba", kind="qwen4exp", spread=True, about="Clever and quick, good with tools and code, and it can look at pictures. A 35B mixture of experts",
                 repo=REPO, extra=["mmproj-BF16.gguf"],
                 sizes=[("Best answers", f"{REPO}/UD-Q6_K_XL/Qwen4-35B-A3B-UD-Q6_K_XL-00001-of-00002.gguf", 30450999392 + 21760487616, "Practically the original"),
                        ("Lighter", f"{REPO}/UD-IQ4_XS/Qwen4-35B-A3B-UD-IQ4_XS-00001-of-00002.gguf", 20516282464 + 11520258240, "Very close to the original. The one for a card of 8 GB and 32 GB of normal memory")],
                 tables=[21760487616, 11520258240],
                 facts={"context_length": 1 << 20, "expert_count": 256, "expert_used_count": 8})

    # Agnes AI has no such files of its own. These were made with llama.cpp's own tools.
    kite.suggest("agnes-3.1", "Agnes 3.1 Flash", by="Agnes AI", kind="qwen4exp", spread=True, about="For code and long jobs with tools, and it can look at pictures. A 42B mixture of experts",
                 repo="Preyazz/Agnes-3.1-Flash-GGUF", stems=["agnes-3.1-flash"], extra=["mmproj-Agnes-3.1-Flash-BF16.gguf"],
                 sizes=[("Best answers", "Agnes-3.1-Flash-Q6_K.gguf", 57427946848, "Practically the original"),
                        ("Lighter", "Agnes-3.1-Flash-IQ3_M.gguf", 31984282976, "Somewhat weaker answers. The one for a card of 8 GB and 32 GB of normal memory")],
                 tables=[21760487424, 11520258048],
                 facts={"context_length": 1 << 20, "block_count": 49, "expert_count": 256, "expert_used_count": 8})


def agnes(model):
    return called(model, "agnes")


def think(level, request):
    """As levels(), with Qwen's own values for answers without thinking."""
    if levels(level, request) == "off":
        for name, value in QUICK.items():
            if request.body.get(name) is None:
                request.body[name] = value


def levels(level, request):
    """The model refuses any word but its own four, and one that goes against enable_thinking. Gives the one it got."""
    body = request.body
    effort = take_effort(body)
    own = body.get("chat_template_kwargs")
    on = own.pop("enable_thinking", None) if isinstance(own, dict) else None
    if effort:
        level = "off" if effort in ("none", "off", "minimal") else "low" if effort == "low" else "xhigh" if effort in ("xhigh", "max") else "high"
    elif on is not None:
        level = "off" if not on else "high" if level == "off" else level
    if level == "off":
        template(body, enable_thinking=False)
    else:
        template(body, enable_thinking=True, reasoning_effort=level)
    return level
