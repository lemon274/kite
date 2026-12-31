"""Thinking Machines' Inkling 2 Mini: 26B, of which each word uses 3.4B, and a looped
model: its middle layers always run three times. The official llama.cpp runs it. A card
of 16 GB holds the smaller file as a whole; of the larger one some experts wait in normal
memory, see "experts" in llama.py."""

from kite.addons import take_effort, template

KINDS = ["inkling2_loop"]
LEVELS = {"Shortest": "none", "Short": "low", "Medium": "medium", "Long": "high", "Longest": "xhigh"}


def setup(kite):
    kite.setting("thinking", "Thinking", LEVELS, default="Long", models=KINDS, names=True,
                 help="How long it works things out before it answers. Even Shortest doesn't switch it off altogether. Used when an app doesn't say.",
                 request=think)

    # Its maker's own values: nothing is left out.
    kite.flags(KINDS, lambda model, chosen: {"--temp": 1.0, "--top-p": 1.0, "--top-k": 0, "--min-p": 0})

    kite.suggest("inkling-2", "Inkling 2 Mini", by="Thinking Machines", kind="inkling2_loop", spread=True, about="For code and long jobs with tools, and it can look at pictures. A 26B mixture of experts that thinks in loops",
                 repo="unsloth/Inkling-2-Mini-GGUF", stems=["inkling-2-mini"], extra=["mmproj-BF16.gguf"],
                 sizes=[("Best answers", "Inkling-2-Mini-UD-Q4_K_XL.gguf", 17629760736, "Nearly the original"),
                        ("All on the card", "Inkling-2-Mini-UD-IQ3_XXS.gguf", 11663310784, "Faster on a card of 16 GB, with slightly weaker answers")],
                 facts={"context_length": 1 << 20, "expert_count": 128, "expert_used_count": 8, "block_count": 24, "attention.head_count": 24, "attention.head_count_kv": 8,
                        "attention.key_length": 128, "attention.value_length": 128, "attention.sliding_window": 1024, "attention.sliding_window_pattern": 6,
                        "loop.start": 6, "loop.end": 18, "loop.count": 3})


def think(level, request):
    """The model refuses any word but its own."""
    body = request.body
    effort = take_effort(body)
    own = body.get("chat_template_kwargs")
    on = own.pop("enable_thinking", None) if isinstance(own, dict) else None      # it has no such switch
    if effort:
        level = "none" if effort == "off" else "xhigh" if effort == "max" else effort if effort in ("none", "minimal", "low", "medium", "high", "xhigh") else "high"
    elif on is not None:
        level = "none" if not on else "high" if level == "none" else level
    template(body, reasoning_effort=level)
