"""Reads what a GGUF file says about itself. The file comes from the internet,
so every length in it is checked before it is believed."""

import re
import struct

from .common import Problem

SCALARS = {0: "B", 1: "b", 2: "H", 3: "h", 4: "I", 5: "i", 6: "f", 7: "?", 10: "Q", 11: "q", 12: "d"}
LONGEST_KEPT = 2048  # of a list; word lists are far longer, and only their length matters
LARGEST_HEADER = 256 << 20
EXPERTS = re.compile(r"_(?:ch)?exps\b")  # those that take turns; the one they share is called shexp


class Reader:
    def __init__(self, file):
        self.file, self.left = file, LARGEST_HEADER

    def take(self, count):
        self.left -= count
        if count < 0 or self.left < 0:
            raise Problem("This model file is damaged.")
        data = self.file.read(count)
        if len(data) != count:
            raise Problem("This model file is incomplete.")
        return data

    def number(self, code):
        return struct.unpack("<" + code, self.take(struct.calcsize(code)))[0]

    def text(self):
        length = self.number("Q")
        if length > 16 << 20:
            raise Problem("This model file is damaged.")
        return self.take(length).decode("utf-8", "replace")

    def value(self, kind):
        if kind == 8:
            return self.text()
        if kind == 9:
            inner, count = self.number("I"), self.number("Q")
            if count > 1 << 24 or inner == 9:
                raise Problem("This model file is damaged.")
            if inner in SCALARS:
                size = struct.calcsize(SCALARS[inner])
                data = self.take(size * count)
                return list(struct.unpack(f"<{count}{SCALARS[inner]}", data)) if count <= LONGEST_KEPT else {"length": count}
            kept = [self.text() for _ in range(count)]
            return kept if count <= LONGEST_KEPT else {"length": count}
        if kind not in SCALARS:
            raise Problem("This model file is damaged, or newer than Kite can read.")
        return self.number(SCALARS[kind])


def read(path):
    """The facts in the file, plus the size of its word table, output and experts."""
    with open(path, "rb") as file:
        reader = Reader(file)
        if reader.take(4) != b"GGUF":
            raise Problem("This file isn't a GGUF model.")
        if reader.number("I") not in (2, 3):
            raise Problem("This model file is newer than Kite can read.")
        tensors, count = reader.number("Q"), reader.number("Q")
        if tensors > 1 << 20 or count > 1 << 16:
            raise Problem("This model file is damaged.")
        meta = {}
        for _ in range(count):
            key = reader.text()
            meta[key] = reader.value(reader.number("I"))
        places = []
        for _ in range(tensors):
            name, dims = reader.text(), reader.number("I")
            if dims > 8:
                raise Problem("This model file is damaged.")
            reader.take(8 * dims + 4)
            places.append((reader.number("Q"), name))
        places.sort()
        file.seek(0, 2)
        ends = [place for place, _ in places[1:]] + [file.tell()]
        sizes = {name: end - place for (place, name), end in zip(places, ends)}
    meta["kite.word_table"] = sizes.get("token_embd.weight", 0)
    meta["kite.has_output"] = "output.weight" in sizes
    meta["kite.experts"] = sum(size for name, size in sizes.items() if EXPERTS.search(name))
    return meta


def fact(meta, name, fallback=None):
    """A fact about the model's own kind, such as block_count."""
    return meta.get(f"{meta.get('general.architecture', '')}.{name}", fallback)
