"""The official llama.cpp, for every ordinary model, and the settings all
llama.cpp models share."""

from kite import addons
from kite.addons import Release, take_effort, template

SIZES = {"8K": 8192, "16K": 16384, "32K": 32768, "64K": 65536, "128K": 131072, "256K": 262144, "512K": 524288, "1M": 1048576}


def setup(kite):
    kite.engine("llama", "llama.cpp", Release(
        "ggml-org/llama.cpp", "b13712",
        ["llama-*-bin-ubuntu-cuda-13*-x64.tar.gz", "cudart-llama-*-bin-ubuntu-cuda-13*-x64.tar.gz"]))

    kite.setting("context", "Context", SIZES, default="32K", engine=None,
                 help="How much of a chat it can remember. Longer takes more of the card.",
                 notes={label: f"about {round(size * 0.75, -2 if size < 60000 else -3):,.0f} words" for label, size in SIZES.items()},
                 offers=lambda size, model: size <= (model.longest or 32768),
                 args=lambda size, model: {"--ctx-size": size})

    # Models whose own template has the switch.
    kite.setting("thinking", "Thinking", {"On": True, "Off": False}, models=lambda model: "enable_thinking" in str(model.meta.get("tokenizer.chat_template", "")),
                 help="It works things out before it answers. Better answers, a longer wait. Used when an app doesn't say.",
                 request=think)

    kite.setting("pictures", "Pictures", {"From normal memory": "slow", "On the card": "card", "Off": None}, models=lambda model: model.pictures, more=True,
                 help="From normal memory takes nothing from the card, and a picture takes longer to read.",
                 args=lambda how, model: {"--mmproj": model.pictures if how else None, "--mmproj-offload": how == "card", "--no-mmproj-offload": how == "slow"})

    # For models of many small experts, of which a word needs only a few. All of
    # them are in normal memory then, and the card has those that were busy
    # lately: llama.cpp swaps them as the subject changes. One that fits on the
    # card as a whole is put there as a whole.
    kite.setting("experts", "Experts", {"Follow the subject": True, "Stay where they are": False}, models=lambda model: model.experts, more=True,
                 help="The ones a chat uses most move to the card, and the others wait in normal memory. Staying where they are is slower, for when that gives trouble.",
                 # Of those that aren't on the card, the processor works out most by itself, which is
                 # quicker than sending them over. Measured here: 60 tokens/s, against 48 without that.
                 # The first long text takes more of the card than llama.cpp reckons with: 0.6 GB when it
                 # reads in pieces of 2048, and up to 1.9 GB with its own 4096, which has crashed it.
                 args=lambda follow, model: {"--moe-cache-fit": True, "--moe-cache-cpu-share": 0.85, "--fit-target": 2048, "--ubatch-size": 2048, "--batch-size": 2048} if follow else {})

    kite.setting("hold", "Normal memory", {"Automatic": 10 << 30, "Hold on to it": 3 << 30, "Share it": None}, models=lambda model: model.experts and not model.table, more=True,
                 help="Held memory makes it a little faster, but other programs can't have it while the model is loaded. Automatic holds it when 10 GB stays free for them.",
                 args=hold)

    # A table of word pairs, larger than all the rest of some models, of which each word needs a few
    # rows. llama.cpp can only pick those from the disk when it maps the file, so nothing is held then.
    # It keeps the table off the card by itself. Said with --override-tensor, as some advise, it no
    # longer fits the rest to the card, and doesn't start.
    # Mapped as a whole it was slower: 66 tokens/s, against 84.
    kite.flags(None, lambda model, chosen: {"--lazy-mode": "on", "--load-mode": "mmap"} if model.table else {})

    # Some models have a small part that guesses the next words, so the rest only has to check them.
    # That is for models that are on the card as a whole. With its experts in normal memory Qwen4 wrote
    # 43 tokens/s with it and 60 without on 8 GB of card, and about 100 either way on 12 GB.
    kite.setting("ahead", "Write ahead", {"Off": None, "On": 2}, models=lambda model: model.drafts, more=True,
                 help="A small part of the model guesses the next words, and the rest only checks them. The answers stay as good. It is quicker when the whole model is on the card, and often slower when it isn't.",
                 args=lambda words, model: {"--spec-type": "draft-mtp", "--spec-draft-n-max": words} if words else {})

    kite.setting("together", "Answers at once", [1, 2, 4], more=True, models=lambda model: model.kind != "dory2",
                 help="For apps that send several requests at the same time. They share the context.",
                 args=lambda count, model: {"--parallel": count, "--kv-unified": count > 1})


def hold(spare, model):
    """Memory that is held can't be swapped out, so too much of it slows down the whole PC."""
    held = spare is not None and addons.free_memory() >= model.experts + spare
    return {"--load-mode": "dio" if held else "mmap"}


def think(on, request):
    effort = take_effort(request.body)
    template(request.body, enable_thinking=effort != "none" if effort else on)
