"""Alibaba's Qwen4: 35B, of which each word uses only 3B, and beside it a table
of word pairs that stays on the disk. Its experts live in normal memory as far as
they don't fit on the card; see "experts" and the table in llama.py."""

from kite.addons import take_effort, template

KINDS = ["qwen4exp"]
QUICK = {"temperature": 0.7, "top_p": 0.8, "presence_penalty": 1.5}      # Qwen's own values for answers without thinking
LEVELS = {"Off": "off", "Short": "low", "Long": "high", "Longest": "xhigh"}
REPO = "unsloth/Qwen4-35B-A3B-GGUF"


def setup(kite):
    kite.setting("thinking", "Thinking", LEVELS, default="Long", models=KINDS, names=True, engine=None,
                 help="How long it works things out before it answers. Better answers, a longer wait. Used when an app doesn't say.",
                 request=think)

    # As in llama.py, but here it is quicker to send an expert to the card than to have the processor
    # work it out. Measured with 16 GB of card: 95 tokens/s, against 65 with the share that suits
    # NemoChonk. A long text took 0.2 GB more than llama.cpp reckons with, so less has to stay free.
    kite.setting("experts", "Experts", {"Follow the subject": True, "Stay where they are": False}, models=KINDS, more=True,
                 help="The ones a chat uses most move to the card, and the others wait in normal memory. Staying where they are is slower, for when that gives trouble.",
                 args=lambda follow, model: {"--moe-cache-fit": True, "--fit-target": 1024, "--ubatch-size": 2048, "--batch-size": 2048} if follow else {})

    # Qwen's own values, for when it thinks; see think() for the others.
    kite.flags(KINDS, lambda model, chosen: {"--temp": 1.0, "--top-p": 0.95, "--top-k": 20, "--min-p": 0})

    kite.sampling(KINDS, lambda model, chosen: QUICK if chosen.get("thinking") == "Off" else {})

    # Ten of its forty layers look back over the chat, each with a small index; the others keep one short summary.
    kite.memory(KINDS, lambda model, chosen, tokens: tokens * 10 * (1024 + 256) * 2 + (64 << 20))

    kite.suggest("qwen4", "Qwen4 35B", by="Alibaba", kind="qwen4exp", spread=True, about="Clever and quick, good with tools and code, and it can look at pictures. A 35B mixture of experts",
                 repo=REPO, extra=["mmproj-BF16.gguf"],
                 sizes=[("Best answers", f"{REPO}/UD-Q6_K_XL/Qwen4-35B-A3B-UD-Q6_K_XL-00001-of-00002.gguf", 30450999392 + 21760487616, "Practically the original"),
                        ("Lighter", f"{REPO}/UD-IQ4_XS/Qwen4-35B-A3B-UD-IQ4_XS-00001-of-00002.gguf", 20516282464 + 11520258240, "Very close to the original. The one for a card of 8 GB and 32 GB of normal memory")],
                 tables=[21760487616, 11520258240],
                 facts={"context_length": 1 << 20, "expert_count": 256, "expert_used_count": 8})


def think(level, request):
    """The model refuses any word but its own four, and one that goes against enable_thinking."""
    body = request.body
    effort = take_effort(body)
    own = body.get("chat_template_kwargs")
    on = own.pop("enable_thinking", None) if isinstance(own, dict) else None
    if effort:
        level = "off" if effort in ("none", "off", "minimal") else "low" if effort == "low" else "xhigh" if effort in ("xhigh", "max") else "high"
    elif on is not None:
        level = "off" if not on else "high" if level == "off" else level
    if level != "off":
        return template(body, enable_thinking=True, reasoning_effort=level)
    template(body, enable_thinking=False)
    for name, value in QUICK.items():
        if body.get(name) is None:
            body[name] = value
