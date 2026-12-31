"""Strata, an engine of its own for models of many small experts, by Niko1221.
It isn't made of llama.cpp. On this card it reads NemoChonk's texts more than twice
as fast and writes a third faster or more, from the same file. For models that fit
on the card as a whole it was slower, so it is only offered for NemoChonk."""

from pathlib import Path

from kite.addons import Release


def setup(kite):
    # Its own server speaks the apps' languages and brings its own Python; the other file is the
    # engine. They belong together, and strata/start.py was tried with exactly these.
    kite.engine("strata", "Strata", Release(
        "Niko1221/Strata", "v0.2.47",
        ["strata-control-0.1.99-linux-x86_64.tar.gz", "strata-nemochonk-0.1.99-linux-x86_64-cuda-cuda13.tar.gz"], program="python/bin/python3", whole=True),
        kinds=["nemochonk"], command=command, llama=False, instead=True, spread=True,
        note="Made for models like this one, and much quicker at long texts. It can't look at pictures", size="720 MB")


def command(model, socket, flags):
    return ["-I", "-B", Path(__file__).with_name("strata") / "start.py", model, socket, flags.get("--ctx-size", 32768)]
