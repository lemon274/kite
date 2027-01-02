"""Hugging Face and GitHub: finding models, and getting files in one piece.

These are the only two places Kite ever connects to, and only for this."""

import errno
import hashlib
import http.client
import io
import json
import re
import shutil
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import gguf
from .common import Problem, gb
from .models import MAKERS, PART, SIZE

HUB = "https://huggingface.co"
SPARE = 10 << 30   # of the disk that stays free
AGENT = {"User-Agent": "kite"}


class Offline(Problem):
    """No connection; it may well be there in a moment."""

    def __init__(self):
        super().__init__("There is no connection to the internet, or it is very slow.")


def get_json(url, seconds=30):
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=AGENT), timeout=seconds) as answer:
            return json.loads(answer.read(64 << 20))
    except urllib.error.HTTPError as error:
        place = urllib.parse.urlsplit(url).netloc
        if place == "api.github.com" and error.code in (403, 429):
            raise Problem("GitHub was asked too often from this address. Try again in an hour.", 429) from None
        if error.code in (401, 403, 404):
            raise Problem("It isn't there, or it isn't public.", 404) from None
        raise Problem(f"{place} answered with an error ({error.code}). Try again later.") from None
    except (OSError, ValueError, http.client.HTTPException):
        raise Offline() from None


def built_from():
    """The commit this copy of Kite was made from: GitHub writes it into its ZIP, and bin/install into what it installs."""
    try:
        found = (Path(__file__).resolve().parent.parent / "share/commit").read_text().strip()
    except OSError:
        return ""
    return found if re.fullmatch(r"[0-9a-f]{40}", found) else ""


# ------------------------------------------------------------ what is there

def parse(text):
    """(owner/repo, file or size) out of a link, a name or a llama.cpp style owner/repo:size."""
    text = text.strip().strip("\"'<>")
    text = re.sub(r"^(?:ollama run |llama-server -hf |-hf )", "", text)
    text = re.sub(r"^(?:https?://)?(?:www\.)?(?:huggingface\.co|hf\.co)/", "", text).split("?")[0].split("#")[0].strip("/")
    found = re.fullmatch(r"([\w.-]+/[\w.-]+)(?:/(?:blob|resolve|tree|raw)/[^/]+(?:/(.+))?|:([\w.-]+))?", text)
    if not found or ".." in text:
        return None, None
    return found[1], urllib.parse.unquote(found[2]) if found[2] else found[3]


def bits(label):
    label = label.upper()
    found = re.search(r"Q(\d+)", label)
    return int(found[1]) if found else 4 if "INT4" in label or "FP4" in label else 32 if "32" in label else 16


def quant(file):
    """How a file's weights were made smaller, as its maker writes it: UD-Q2_K_XL."""
    found = SIZE.search(PART.sub("", file.rsplit("/", 1)[-1].removesuffix(".gguf")))
    return found[1] if found else ""


def files(repo):
    """What a repository offers: its models by size, and the parts for pictures."""
    info = get_json(f"{HUB}/api/models/{urllib.parse.quote(repo)}?blobs=true")
    models, pictures, adapters = {}, [], []
    for one in info.get("siblings", []):
        path = one.get("rfilename", "")
        name = path.rsplit("/", 1)[-1]
        if not re.fullmatch(r"[\w][\w .+()-]*\.gguf", name) or ".." in path:
            continue
        file = {"path": path, "size": int(one.get("size") or 0), "sha256": (one.get("lfs") or {}).get("sha256", "")}
        lower = name.lower()
        if "mmproj" in lower:
            pictures.append(file)
        elif re.search(r"(?<![a-z])adapter(?![a-z])", lower):        # no model by itself
            adapters.append(file)
        elif not re.search(r"imatrix|dflash|eagle|draft|(?<![a-z])mtp", lower):
            stem = PART.sub("", name[:-5])
            models.setdefault(stem, []).append(file)
    sizes = []
    for stem, parts in models.items():
        found = SIZE.search(stem)
        label = found[1] if found else stem
        sizes.append({"label": label, "stem": stem, "files": sorted(parts, key=lambda part: part["path"]), "bytes": sum(part["size"] for part in parts), "bits": bits(label)})
    sizes.sort(key=lambda size: -size["bytes"])
    facts = info.get("gguf") or {}
    return {"repo": info.get("id", repo), "commit": info.get("sha", ""), "base": base_of(info), "kind": facts.get("architecture", ""), "longest": facts.get("context_length", 0), "weights": int(facts.get("total") or 0),
            "sizes": sizes, "pictures": sorted(pictures, key=lambda file: file["size"]), "adapters": adapters, "gated": bool(info.get("gated"))}


def exactly(repo, paths):
    """These files of a repository, whatever kind they are: {path: {path, size, sha256}}, and its version."""
    info = get_json(f"{HUB}/api/models/{urllib.parse.quote(repo)}?blobs=true")
    if info.get("gated"):
        raise Problem(f"{repo} is behind a sign-in by now, so Kite can't get it.", 404)
    found = {one.get("rfilename"): one for one in info.get("siblings", [])}
    if gone := [path for path in paths if path not in found]:
        raise Problem(f"{gone[0]} isn't on Hugging Face any more.", 404)
    return info.get("sha", ""), {path: {"path": path, "size": int(found[path].get("size") or 0), "sha256": (found[path].get("lfs") or {}).get("sha256", "")} for path in paths}


def base_of(info):
    """The model these files were made from, by the one who first made it."""
    base = (info.get("cardData") or {}).get("base_model") or ""
    base = base[0] if isinstance(base, list) and base else base
    return base if isinstance(base, str) and re.fullmatch(r"[\w.-]+/[\w.-]+", base) else ""


def recommended(repo, base=""):
    """How its maker says a model should pick its words, from generation_config.json, and where that is."""
    for one in dict.fromkeys(filter(None, (base, repo))):
        try:
            found = get_json(link(one, "", "generation_config.json"), 10)
        except Offline:
            raise
        except Problem:                          # it has none, or it is behind a sign-in
            continue
        if isinstance(found, dict) and (values := {key: found[key] for key in ("temperature", "top_p", "top_k", "min_p", "repetition_penalty") if isinstance(found.get(key), (int, float))}):
            return {"from": one, "values": values}
    return {"from": "", "values": {}}


def quantised(repo):
    """GGUF versions of a model that itself comes in another form."""
    query = urllib.parse.urlencode({"filter": ["gguf", f"base_model:quantized:{repo}"], "sort": "downloads", "limit": 8}, doseq=True)
    return [one["id"] for one in get_json(f"{HUB}/api/models?{query}") if not one.get("gated")]


def search(text):
    query = urllib.parse.urlencode({"search": text, "filter": "gguf", "sort": "downloads", "limit": 12})
    return [{"repo": one["id"], "downloads": one.get("downloads", 0)} for one in get_json(f"{HUB}/api/models?{query}") if not one.get("gated")]


def nice_name(repo):
    name = re.sub(r"[-_.]?GGUF$", "", repo.split("/")[-1], flags=re.IGNORECASE)
    return MAKERS.sub("", SIZE.sub("", name)).replace("-", " ").replace("_", " ").strip()


def first_bytes(found, path):
    request = urllib.request.Request(link(found["repo"], found["commit"], path), headers={**AGENT, "Range": "bytes=0-262143"})
    with urllib.request.urlopen(request, timeout=10) as answer:
        return io.BytesIO(answer.read(1 << 18))


def facts_of(found):
    """What a model says of itself; all its sizes say the same."""
    try:
        return gguf.begin(first_bytes(found, found["sizes"][-1]["files"][0]["path"]))
    except (OSError, ValueError, http.client.HTTPException, Problem):
        return {}


def look_for_tables(found):
    """How much of each size would stay on the disk: a table like that has the last of its files for
    itself, and the first bytes of that one tell. Sizes often share a table, so few have to be asked for."""
    last = {size["files"][-1]["size"]: size["files"][-1]["path"] for size in found["sizes"] if len(size["files"]) > 1}

    def table(length, path):
        try:
            return gguf.facts(first_bytes(found, path), length)["kite.table"]
        except (OSError, ValueError, http.client.HTTPException, Problem):
            return 0                             # then all of it counts, as it does for other models
    asked = [one for one in last.items() if one[0] > gguf.LARGE_TABLE]
    with ThreadPoolExecutor(8) as several:
        known = dict(zip((length for length, _ in asked), several.map(lambda one: table(*one), asked)))
    for size in found["sizes"]:
        size["table"] = known.get(size["files"][-1]["size"], 0) if len(size["files"]) > 1 else 0


def in_memory(size):
    return size["bytes"] - size.get("table", 0)


def best(sizes, room):
    """The largest that fits with room for a chat; if none does, the smallest one that is still any good."""
    fitting = [size for size in sizes if in_memory(size) * 1.03 + (1600 << 20) <= room and size["bits"] <= 16]
    if fitting:
        return max(fitting, key=lambda size: size["bytes"])
    decent = [size for size in sizes if size["bits"] >= 4]
    return min(decent or sizes, key=lambda size: size["bytes"])


def link(repo, commit, path):
    return f"{HUB}/{urllib.parse.quote(repo)}/resolve/{commit or 'main'}/{urllib.parse.quote(path)}"


# ------------------------------------------------------------ getting files

class Stopped(Exception):
    pass


def room_for(folder, count):
    free = shutil.disk_usage(folder).free
    if free < count + SPARE:
        raise Problem(f"Not enough room: it needs {gb(count)} and the disk has {gb(free)} free. Kite leaves {gb(SPARE)} of it alone.")


def fetch(url, path, size, sha256, stop, tell):
    """One file, whole and checked, or not at all. Runs in a thread of its own.
    `tell(what, done)` hears "getting", "waiting" or "checking"; `stop` is an Event."""
    part = path.with_name(path.name + ".part")
    tries = again = 0
    while True:
        path.parent.mkdir(parents=True, exist_ok=True)   # each time: removing another model may tidy it away
        have = part.stat().st_size if part.exists() else 0
        if size and have > size:
            part.unlink()
            have = 0
        if not size or have < size:
            try:
                room_for(path.parent, size - have if size else 0)
                if _stream(url, part, have, size, stop, tell):
                    tries = 0
                if size and part.stat().st_size < size:
                    raise ConnectionError
            except urllib.error.HTTPError as error:
                if error.code == 416:
                    part.unlink(missing_ok=True)
                elif error.code in (401, 403, 404, 410):
                    raise Problem("The file isn't there any more, or it isn't public.") from None
                tries += 1
            except (OSError, http.client.HTTPException) as error:
                if getattr(error, "errno", None) in (errno.ENOSPC, errno.EDQUOT):
                    raise Problem("The disk is full.") from None
                if getattr(error, "errno", None) in (errno.EACCES, errno.EROFS):
                    raise Problem(f"Kite can't write to {path.parent}.") from None
                tries += 1
                grown = part.stat().st_size if part.exists() else 0
                tries = 1 if grown > have else tries
            if tries:
                if tries > 60:
                    raise Problem("The connection keeps failing. What is here is kept, so it can go on later.")
                tell("waiting", part.stat().st_size if part.exists() else 0)
                if stop.wait(min(30, 2 ** min(tries, 5))):
                    raise Stopped
                continue
        tell("checking", size)
        if sha256:
            with open(part, "rb") as file:
                digest = hashlib.sha256()
                while piece := file.read(8 << 20):
                    digest.update(piece)
                    if stop.is_set():
                        raise Stopped
            if digest.hexdigest() != sha256:
                part.unlink()
                again += 1
                if again > 1:
                    raise Problem("The file arrived damaged twice. Try again later.")
                continue
        part.replace(path)
        return path


def _stream(url, part, have, size, stop, tell):
    headers = {**AGENT, **({"Range": f"bytes={have}-"} if have else {})}
    with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=30) as answer:
        if have and answer.status != 206:
            have = 0
        with open(part, "ab" if have else "wb") as file:
            told = 0.0
            while piece := answer.read(1 << 20):
                file.write(piece)
                have += len(piece)
                if size and have > size:
                    raise ConnectionError
                if stop.is_set():
                    raise Stopped
                if time.monotonic() - told > 0.25:
                    told = time.monotonic()
                    tell("getting", have)
    return True
