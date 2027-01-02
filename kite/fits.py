"""Whether a model fits this PC, and with how much context: said before anything is
downloaded. From the first bytes of its file, or from what an add-on says of it."""

from dataclasses import dataclass
from types import SimpleNamespace

from . import gguf, memory
from .common import gb

GIB = 1 << 30
STEPS = [1 << n for n in range(13, 21)]     # 8K to 1M
USUAL = 32768                               # of context: what one starts with, and enough for most things
EXPERTS = 0.88      # of a model of many small experts, so much is experts. It was 0.86 to 0.90 in those tried
BESIDE = 3 * GIB    # what its engine takes of normal memory besides them
AIR = 4 * GIB       # of normal memory that should stay free for everything else
DESKTOP = 4 * GIB   # what a PC has in use at the least, with everything closed that can be
CHAT = 1 * GIB      # of the card, for a chat of the usual length. It differs a lot from model to model
BITS = 4.5          # for each weight, in the sizes most people choose
SCREEN = 1 * GIB    # and that much of the card


@dataclass
class PC:
    card: int = 0       # of the card, what is free for a model
    free: int = 0       # of normal memory
    total: int = 0
    card_total: int = 0


def facts_of(kind, facts):
    """An add-on's words about a model, as its file would say them."""
    return {"general.architecture": kind, **{f"{kind}.{name}": value for name, value in facts.items()}}


def mixture(meta):
    count, used = gguf.fact(meta, "expert_count", 0), gguf.fact(meta, "expert_used_count", 0)
    return f"Mixture of experts: it has {count}, and each word uses {used}. The busy ones are on the card, the others in normal memory." if count and used else ""


def judge(meta, bytes_, table, pc, chat):
    """{level, text, more, context} of a file of `bytes_`, of which `table` stays on the disk, or None
    when too little is known. `chat(tokens)` is the memory of a chat that long."""
    longest = gguf.fact(meta, "context_length", 0)
    if not longest or not pc.card:
        return None
    steps = [step for step in STEPS if step <= longest] or [longest]
    usual, model = min(USUAL, steps[-1]), bytes_ - table
    experts = int(model * EXPERTS) if gguf.fact(meta, "expert_count", 0) else 0

    def most(least):
        """The longest context for which there is room on the card, beside `least` of the model."""
        return max((step for step in steps if least + memory.WORK + chat(step) <= pc.card), default=0)

    def told(level, text, more, context=0):
        more += f" {gb(table)} of the download is a word table. It stays on the disk and takes no memory." if table else ""
        return {"level": level, "text": text + (f" Room for {size(context)} of context." if context else ""), "more": more.strip(), "context": context}

    whole = most(model)
    if whole >= usual:
        return told("fits", "Fits on your card.", "", whole)
    if experts and (split := most(model - experts + memory.CACHE)):
        wants, left = experts + BESIDE, pc.free - experts - BESIDE
        more = f"Uses your card, and about {gb(wants)} of normal memory."
        if left >= AIR and split >= usual:
            return told("fits", "Fits your PC.", more, split)
        if left >= AIR:
            return told("tight", "Tight fit.", more, split)
        if left >= GIB:
            return told("tight", "Tight fit.", f"{more} That leaves {gb(left)} for everything else.", split)
        if pc.total - DESKTOP >= wants:
            return told("tight", "Tight fit.", f"{more} Now {gb(pc.free)} is free, so close other programs first.", split)
        return told("large", "Too large for this PC.", f"It needs about {gb(wants)} of normal memory, and this PC can spare {gb(max(0, pc.total - DESKTOP))} at most.")
    if whole:
        return told("tight", "Tight fit.", "Fits on your card, with little room for a chat.", whole)
    wants = model + memory.WORK + chat(usual)
    if wants <= pc.card_total - SCREEN:
        return told("tight", "Tight fit.", f"It needs {gb(wants)} of your card, and {gb(pc.card)} is free now. Close other programs that use the card first, or part of it runs from normal memory, which is slow.", usual)
    over = wants - pc.card
    if over <= pc.free - AIR:
        return told("slow", "Runs, but slowly.", f"{gb(over)} of it doesn't fit on your card and would run from normal memory.")
    return told("large", "Too large for this PC.", f"It needs {gb(over)} more than your card has free, and normal memory has no room for that.")


def judge_ways(ways, pc):
    """The same for a model that makes things: its add-on says in which ways it can run."""
    if not pc.card_total and all(way.card for way in ways):
        return None

    least = min(ways, key=lambda way: way.card)

    def told(level, text, more="", way=None):
        return {"level": level, "text": text, "more": more, "context": 0, "card": (way or least).card, "memory": next((way.memory for way in ways if not way.card), 0)}

    def takes(way):
        if not way.card:
            return f"Uses {gb(way.memory)} of normal memory."
        return f"Uses {gb(way.card)} of your card" + (f" and {gb(way.memory)} of normal memory" if way.memory else "") + "."

    def first(card, memory_):
        return next((way for way in ways if way.card <= card and (not way.memory or way.memory + AIR <= memory_)), None)
    now = first(pc.card, pc.free)
    if now and not now.slow:
        return told("fits", "Fits your PC." if now.memory or not now.card else "Fits on your card.", f"{now.text} {takes(now)}".strip(), now)
    later = first(pc.card_total - SCREEN, pc.total - DESKTOP)
    short = later and (f"{gb(pc.card)} of the card" if later.card > pc.card else f"{gb(pc.free)} of normal memory")
    if later and not later.slow:
        return told("tight", "Tight fit.", f"{takes(later)} Now {short} is free, so close other programs first{', or it runs slowly' if now else ''}.", later)
    if now:
        return told("slow", "Runs, but slowly.", f"{now.text} {takes(now)}".strip(), now)
    if later:
        return told("slow", "Runs slowly at best.", f"{later.text} {takes(later)} Now {short} is free, so close other programs first.", later)
    room, spare = max(0, pc.card_total - SCREEN), max(0, pc.total - DESKTOP - AIR)
    return told("large", "Too large for this PC. It can't run here.", f"It needs at least {gb(least.card)} of the card, and this one can spare {gb(room)}." if least.card > room
                else f"It needs {gb(least.memory)} of normal memory, and this PC can spare {gb(spare)} at most.")


def largest(pc):
    """The largest models this PC is good for, with other programs closed: {whole, experts}, each {bytes, scale}.
    `whole` is on the card, and `experts` a mixture of them, mostly in normal memory. The scale is in billions of weights."""
    room = pc.card_total - SCREEN - memory.WORK - CHAT
    if room < GIB:
        return None
    beside = min((pc.total - DESKTOP - BESIDE - AIR) / EXPERTS, (room - memory.CACHE) / (1 - EXPERTS))

    def told(count):
        scale = count * 8 / BITS / 1e9
        return {"bytes": int(count), "scale": round(scale) if scale < 10 else round(scale / 5) * 5}
    return {"whole": told(room), "experts": told(beside) if beside > room else None}


def size(tokens):
    return "1M" if tokens >= 1 << 20 else f"{tokens // 1024}K"


def best(judged, sizes):
    """The largest that fits; else the largest that just does; else the smallest one that runs. None when nothing is known."""
    if not any(judged):
        return None
    for level in ("fits", "tight"):
        if of_it := [i for i, one in enumerate(judged) if one and one["level"] == level]:
            return max(of_it, key=lambda i: sizes[i])
    return min(range(len(sizes)), key=lambda i: sizes[i])


def like(kind, meta):
    """Enough of a model for an add-on to reckon with."""
    return SimpleNamespace(kind=kind, meta=meta, pictures=None, fact=lambda name, fallback=None: gguf.fact(meta, name, fallback))
