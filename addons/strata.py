"""Strata, engines of its own for models of many small experts, by Niko1221.
It isn't made of llama.cpp. On this card it reads NemoChonk's texts more than twice
as fast and writes a third faster or more, from the same file, and Qwen4's too. For models
that fit on the card as a whole it was slower, so it is only offered for these two."""

from pathlib import Path

from kite.addons import Release, called


def setup(kite):
    # Its own server speaks the apps' languages and brings its own Python; the other file is the
    # engine, one for each kind. They belong together, and come from one release. strata/start.py was tried
    # with this one and v0.2.47; Settings gets a newer one, and goes back when that gives trouble.
    def files(engine):
        return Release("Niko1221/Strata", "v0.2.48", ["strata-control-*-linux-x86_64.tar.gz", f"strata-{engine}-*-linux-x86_64-cuda-cuda13.tar.gz"],
                       program="python/bin/python3", whole=True)

    kite.engine("strata", "Strata", files("nemochonk"), kinds=["nemochonk"], command=command, llama=False, instead=True, spread=True, sampling=["temperature", "top_p", "top_k", "min_p"],
                note="Made for models like this one, and much quicker at long texts. It can't look at pictures", size="740 MB")

    # Agnes is of the same kind, but has more layers, and hasn't been tried on it.
    # It took 5.7 GB besides the experts, of which 1.3 GB is what it makes of the model at each start.
    kite.engine("strata-qwen4", "Strata", files("q4-lite"), kinds=["qwen4exp"], models=lambda model: not called(model, "agnes"), command=command, llama=False, instead=True, spread=True, pictures=True, beside=8 << 30,
                note="Made for models like this one, and quicker. It needs more normal memory", size="830 MB")
    kite.setting("pictures", "Pictures", {"From normal memory": True, "Off": False}, models=lambda model: model.pictures, engine="strata-qwen4", more=True,
                 help="From normal memory takes nothing from the card.",
                 args=lambda on, model: {"--mmproj": model.pictures if on else None})


def command(model, socket, flags):
    pictures = flags.get("--mmproj")
    return ["-I", "-B", Path(__file__).with_name("strata") / "start.py", model, socket, flags.get("--ctx-size", 32768), *([pictures] if pictures else [])]
