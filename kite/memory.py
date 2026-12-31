"""How much of the card a model needs. Worked out from what the file says, so
it can be shown before anything is loaded."""

from pathlib import Path

from .gguf import fact

MIB = 1 << 20
WORK = 600 * MIB  # CUDA's own share and room to work in, from real loads
CACHE = 2 << 30   # the least for experts on the card, below which it is hardly worth it
VALUE = 2         # bytes; the chat is kept in 16 bits


def chat(meta, tokens, batch=512):
    """The memory of the chat itself: `tokens` of it, for every layer that looks back."""
    layers, heads = fact(meta, "block_count", 0), fact(meta, "attention.head_count", 0)
    if isinstance(heads, list):
        heads = max(heads, default=0)
    looking = fact(meta, "attention.head_count_kv", heads)
    if not layers or not heads or not looking:
        return 0
    usual = fact(meta, "embedding_length", 0) // heads
    size = fact(meta, "attention.key_length", usual) + fact(meta, "attention.value_length", usual)
    window, pattern = fact(meta, "attention.sliding_window", 0), fact(meta, "attention.sliding_window_pattern", [])
    first, last, times = fact(meta, "loop.start", 0), fact(meta, "loop.end", 0), fact(meta, "loop.count", 1)

    def slides(layer):
        if not window or not pattern:
            return False
        return bool(pattern[layer]) if isinstance(pattern, list) and layer < len(pattern) else isinstance(pattern, int) and (layer + 1) % pattern != 0

    total = 0
    for layer in range(layers):
        own = looking[layer] if isinstance(looking, list) and layer < len(looking) else looking if isinstance(looking, int) else 0
        kept = min(tokens, -(-(window + batch) // 256) * 256) if slides(layer) else tokens
        total += kept * own * size * VALUE * (times if first <= layer < last else 1)
    return total


def weights(meta, bytes_):
    """The part of the file that goes on the card. The word table stays in
    normal memory, unless the model uses it for its output as well. A very large
    table of word pairs isn't in memory at all: that one is read from the disk."""
    table = meta.get("kite.word_table", 0) if meta.get("kite.has_output") else 0
    return bytes_ - table - meta.get("kite.table", 0)


# -------------------------------------------------- the PC's normal memory

def all_of_it():
    """How many bytes of normal memory this PC has; addons.free_memory() says what is left of it."""
    return _kib("/proc/meminfo", "MemTotal")


def held(pids):
    """What these programs have of it that others can't get. Pages of a model's
    file that Linux may drop again count as free, as they do in free_memory()."""
    return sum(_kib(f"/proc/{pid}/status", "RssAnon", "RssShmem") for pid in pids)


def _kib(file, *names):
    try:
        lines = Path(file).read_text().splitlines()
        return sum(int(line.split()[1]) << 10 for line in lines if line.partition(":")[0] in names)
    except (OSError, ValueError, IndexError):
        return 0
