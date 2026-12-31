"""Mistral's Mistral 5 Nano, or NemoChonk: 95B, of which each word uses only 7B.
Far larger than the card, so its experts live in normal memory and the busy
ones on the card; see "experts" in llama.py. The official llama.cpp runs it, and
so does Strata, see strata.py."""

from kite.addons import take_effort

KINDS = ["nemochonk"]
LEVELS = {"Short": "low", "Long": "high", "Longest": "max"}


def setup(kite):
    kite.setting("thinking", "Thinking", LEVELS, default="Long", models=KINDS, names=True, engine=None,
                 help="How long it works things out before it answers. It can't be switched off. Mistral advises Long for most things. Used when an app doesn't say.",
                 request=think)

    # Mistral's own values.
    kite.flags(KINDS, lambda model, chosen: {"--temp": 1.0, "--top-p": 1.0, "--top-k": 0, "--min-p": 0.005})

    # Eight layers look back over the chat, each with a small index; the others keep one short summary.
    kite.memory(KINDS, lambda model, chosen, tokens: tokens * 8 * (256 + 256 + 128) * 2 + (54 << 20))

    kite.suggest("nemochonk", "NemoChonk Nano", by="Mistral", kind="nemochonk", spread=True, about="By far the cleverest here, and it can look at pictures. A 95B mixture of experts, mostly in normal memory",
                 repo="ISTA-DASLab/NemoChonk-Nano-95B-A7B-Preview-GSQ-RCO-GGUF",
                 sizes=[("Best answers", "NemoChonk-Nano-95B-A7B-Preview-GSQ-RCO-IQ2_S.gguf", 34051706464, "Nearly the original"),
                        ("Lighter", "NemoChonk-Nano-95B-A7B-Preview-GSQ-RCO-IQ2_XXS.gguf", 28141301344, "Weaker at long coding jobs")],
                 extra=["mmproj-NemoChonk-Nano-95B-A7B-Preview-Q8_0.gguf"],
                 facts={"context_length": 1 << 20, "expert_count": 512, "expert_used_count": 10})


def think(level, request):
    """The model refuses any word but its own three."""
    effort = take_effort(request.body)
    if effort:
        level = "low" if effort in ("none", "off", "minimal", "low") else "max" if effort in ("xhigh", "max") else "high"
    request.body["reasoning_effort"] = level
