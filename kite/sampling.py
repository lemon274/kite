"""How a model picks its next word: temperature and the like. Its maker's values, unless the user
gives others. An app that sends its own keeps them."""

import math
from dataclasses import dataclass

from . import addons
from .common import Problem


@dataclass(frozen=True)
class Value:
    key: str        # as apps call it
    title: str
    flag: str       # as llama.cpp calls it
    file: str       # as a model's file does, after general.sampling.
    usual: float    # llama.cpp's own, for a model whose maker says nothing
    low: float
    high: float
    help: str
    whole: bool = False


VALUES = {one.key: one for one in (
    Value("temperature", "Temperature", "--temp", "temp", 0.8, 0, 5, "Low is predictable, high is more surprising."),
    Value("top_p", "Top P", "--top-p", "top_p", 0.95, 0, 1, "Only the likeliest words that together reach this share. 1 is off."),
    Value("top_k", "Top K", "--top-k", "top_k", 40, 0, 1000, "Only this many of the likeliest words. 0 is off.", True),
    Value("min_p", "Min P", "--min-p", "min_p", 0.05, 0, 1, "Leaves out words much less likely than the likeliest. 0 is off."),
    Value("repeat_penalty", "Repeat penalty", "--repeat-penalty", "penalty_repeat", 1, 0.5, 2, "Above 1 it repeats itself less. 1 is off."),
    Value("presence_penalty", "Presence penalty", "--presence-penalty", "", 0, -2, 2, "Above 0 it moves on to new words sooner. 0 is off."),
)}
ALSO = {"repeat_penalty": "repetition_penalty"}      # what others call it
WRITES = {"/v1/chat/completions", "/v1/completions", "/v1/responses", "/v1/messages", "/chat/completions", "/completions", "/responses", "/messages", "/completion"}


def number(key, value):
    """What was typed, as the model can use it, or a Problem that says what it may be."""
    one = VALUES[key]
    try:
        found = float(str(value).strip().replace(",", "."))
    except ValueError:
        found = math.nan
    if not one.low <= found <= one.high or one.whole and found != int(found):
        raise Problem(f"{one.title} is a {'whole ' if one.whole else ''}number from {one.low:g} to {one.high:g}.", 400)
    return int(found) if found == int(found) else round(found, 4)


def good(values):
    """Those of these that can be used; what comes from elsewhere may be anything."""
    found = {}
    for key in VALUES:
        value = values.get(key, values.get(ALSO.get(key)))
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            try:
                found[key] = number(key, value)
            except Problem:
                pass
    return found


def makers(kite, model, chosen, flags, looked_up):
    """(its maker's values, those among them that only Kite knows, so each request has to carry them).
    An add-on knows best, then the file itself, then what Hugging Face said when it was fetched."""
    addon = good({one.key: flags[one.flag] for one in VALUES.values() if one.flag in flags})
    file = good({one.key: model.meta.get(f"general.sampling.{one.file}") for one in VALUES.values() if one.file})
    carried = {key: value for key, value in good(looked_up).items() if key not in addon and key not in file}
    return {**carried, **file, **addon, **good(addons.advice(kite, model, chosen))}, carried


def fill(body, values):
    """Puts in what the app didn't say. True when that was anything."""
    missing = {key: value for key, value in values.items() if body.get(key) is None and body.get(ALSO.get(key)) is None}
    body.update(missing)
    return bool(missing)
