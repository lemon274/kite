"""The official llama.cpp, for every ordinary model, and the settings all
llama.cpp models share."""

from kite.addons import Release, take_effort, template

SIZES = {"8K": 8192, "16K": 16384, "32K": 32768, "64K": 65536, "128K": 131072, "256K": 262144, "512K": 524288, "1M": 1048576}


def setup(kite):
    kite.engine("llama", "llama.cpp", Release(
        "ggml-org/llama.cpp", "b13712",
        ["llama-*-bin-ubuntu-cuda-13*-x64.tar.gz", "cudart-llama-*-bin-ubuntu-cuda-13*-x64.tar.gz"]))

    kite.setting("context", "Context", SIZES, default="32K",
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

    kite.setting("together", "Answers at once", [1, 2, 4], more=True, models=lambda model: model.kind != "dory2",
                 help="For apps that send several requests at the same time. They share the context.",
                 args=lambda count, model: {"--parallel": count, "--kv-unified": count > 1})


def think(on, request):
    effort = take_effort(request.body)
    template(request.body, enable_thinking=effort != "none" if effort else on)
