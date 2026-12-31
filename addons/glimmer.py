"""Meta's Muse Glimmer 1.5 30B: for code and long jobs. The official llama.cpp
runs it."""

from kite.addons import take_effort

KINDS = ["muse-glimmer"]
LEVELS = {"Low": "low", "Medium": "medium", "High": "high", "Highest": "xhigh"}


def setup(kite):
    kite.setting("thinking", "Thinking", LEVELS, default="High", models=KINDS, names=True,
                 help="How long it works things out before it answers. It can't be switched off. Meta advises High or Highest for code. Used when an app doesn't say.",
                 request=think)

    # Meta's own values. With a long chat, bigger steps cost accuracy on
    # NVIDIA cards (llama.cpp issue 35562).
    kite.flags(KINDS, lambda model, chosen: {
        "--temp": 1.0, "--top-p": 0.95, "--top-k": 64, "--min-p": 0,
        "--ubatch-size": 512 if chosen.get("context") in ("8K", "16K", "32K") else 256})

    kite.suggest("glimmer-1.5", "Glimmer 1.5", by="Meta", kind="muse-glimmer", about="For code and long jobs, and it can look at pictures. 30B",
                 repo="meta-models/Muse-Glimmer-1.5-30B-GGUF", stems=["muse-glimmer-1.5-30b"],
                 sizes=[("Best answers", "Muse-Glimmer-1.5-30B-INT4-Q4_K.gguf", 15686273440, "Meta's own file"),
                        ("All on the card", "unsloth/Muse-Glimmer-1.5-30B-GGUF/Muse-Glimmer-1.5-30B-UD-Q2_K_XL.gguf", 12439331104, "Faster, with weaker answers")],
                 extra=["mmproj-Muse-Glimmer-1.5-30B-INT4.gguf"],
                 facts={"context_length": 1 << 20, "block_count": 52, "attention.head_count": 32, "attention.head_count_kv": 2, "attention.key_length": 128, "attention.value_length": 128,
                        "attention.sliding_window": 2048, "attention.sliding_window_pattern": 4})


def think(level, request):
    """Apps say none, minimal or max too. This model refuses those, or worse,
    takes "none" for the longest there is."""
    effort = take_effort(request.body)
    if effort:
        level = {"none": "low", "off": "low", "minimal": "low", "max": "xhigh"}.get(effort, effort)
        if level not in LEVELS.values():
            level = "high"
    request.body["reasoning_effort"] = level
