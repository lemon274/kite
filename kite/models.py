"""The models on this PC, what they are called, and which one an app means."""

import difflib
import hashlib
import re
from pathlib import Path

from . import gguf
from .common import Problem, words

COMPANIONS = {"clip", "dflash", "eagle", "eagle3"}  # parts of another model, not models
SIZE = re.compile(r"[-_.]((?:UD-)?(?:I?Q\d+(?:_[A-Z0-9]+)*|BF16|F16|F32|NVFP4|INT4(?:-Q4_K)?|MXFP\d))$", re.IGNORECASE)
PART = re.compile(r"-(\d{5})-of-(\d{5})$")
MAKERS = re.compile(r"^(?:meta-llama_|(?:nvidia|meta|google|mistralai|microsoft|unsloth)[-_ ]|(?:qwen|mistral)[-_ ](?=qwen|mistral))(?=.*\d)", re.IGNORECASE)
PLAIN = {"instruct", "model", "chat", "base", "mini", "small", "large", "nano", "labs", "nvidia", "meta", "gguf", "thinking", "coder", "latest", "local", "test"}


class Model:
    media = None              # what its add-on says of it, when it makes pictures or music
    makes = ""

    def __init__(self, path, files, meta):
        self.path, self.files, self.meta = Path(path), files, meta
        self.bytes = sum(file.stat().st_size for file in files)
        self.id = hashlib.sha1(str(path).encode()).hexdigest()[:12]
        self.kind = str(meta.get("general.architecture", ""))
        stem = PART.sub("", self.path.stem)
        found = SIZE.search(stem)
        self.size = found[1] if found else ""
        self.stem = stem[:found.start()] if found else stem
        self.title = MAKERS.sub("", self.stem).replace("-", " ").replace("_", " ").strip() or stem
        self.name = MAKERS.sub("", self.stem).lower().replace("_", "-").replace(" ", "-")
        self.also = [stem, self.stem, self.title]
        self.maker, self.short = "", False
        self.pictures = None  # the file it needs to look at them
        self.warning = ""     # what its add-on says one has to know of it
        self.adapter, self.lacks = None, ""   # a LoRA file it can't do without, and the name of one that isn't here

    def fact(self, name, fallback=None):
        return gguf.fact(self.meta, name, fallback)

    @property
    def longest(self):
        return self.fact("context_length", 0) or 0

    @property
    def experts(self):
        """How many bytes of it are experts, of which each word needs only a few."""
        return self.meta.get("kite.experts", 0)

    @property
    def table(self):
        """How many bytes of it stay on the disk while it runs."""
        return self.meta.get("kite.table", 0)

    @property
    def drafts(self):
        """Whether it has a part of its own that guesses the next words."""
        return bool(self.fact("nextn_predict_layers", 0))

    @property
    def scale(self):
        """12B and the like."""
        label = str(self.meta.get("general.size_label", ""))
        found = re.search(r"(?<![\w.])(\d+(?:\.\d+)?[BM])(?![\w])", self.stem.replace("-", " ").replace("_", " "), re.IGNORECASE)
        return (found[1] if found else label if re.fullmatch(r"[\d.]+[BM]", label) else "").upper()


class Maker(Model):
    """A model that makes pictures or music, or writes down speech. It may have several files, and some of them other models use too."""

    def __init__(self, media, size, place):
        self.media, self.ways, self.makes, self.kind = media, size.ways, media.makes, media.kind
        self.roles = {role: place(file) for role, (file, _) in size.files.items()}
        self.files = list(dict.fromkeys(self.roles.values()))
        self.path, self.meta = self.files[0], {}
        self.bytes = sum(file.stat().st_size for file in self.files)
        self.id = hashlib.sha1(f"{media.makes}/{media.name}/{size.label}".encode()).hexdigest()[:12]
        self.name, self.title, self.stem, self.size, self.maker, self.short = media.name, media.title, media.name, size.label, media.by, True
        self.also, self.warning = [media.name, media.title], ""
        self.pictures, self.adapter, self.lacks = None, None, ""


def media_place(folder, place):
    """Where a file of a media model is kept: owner/repo/its name, without the folders in between."""
    owner, repo, *_, name = place.split("/")
    return folder / owner / repo / name


class Library:
    def __init__(self, folders, media_folder=None):
        self.folders, self.models, self.known, self.troubles = folders, [], {}, []
        self.media_folder = media_folder

    def scan(self, suggestions=(), media=()):
        """Slow the first time a file is seen; run it on the side."""
        found, pictures, adapters, troubles, seen = [], [], [], [], set()
        for folder in self.folders:
            folder = Path(folder).expanduser()
            for path in sorted(folder.rglob("*.gguf")) if folder.is_dir() else []:
                if (real := path.resolve()) in seen:      # one folder may lie in another
                    continue
                seen.add(real)
                part = PART.search(path.stem)
                if part and part[1] != "00001":
                    continue
                try:
                    files = [path] if not part else [path.with_name(PART.sub(f"-{i:05d}-of-{part[2]}", path.stem) + ".gguf") for i in range(1, int(part[2]) + 1)]
                    mark = (str(path), tuple((file.stat().st_size, file.stat().st_mtime_ns) for file in files))
                    meta = self.known.get(mark)
                    if not meta:
                        meta = gguf.read_all(files)
                except (OSError, Problem, ValueError) as error:
                    missing = isinstance(error, FileNotFoundError) and part
                    troubles.append((str(path), "A part of it is missing." if missing else getattr(error, "text", "This file can't be read.")))
                    continue
                self.known[mark] = meta
                kind = meta.get("general.architecture", "")
                if kind == "clip":
                    pictures.append(path)
                elif meta.get("general.type") == "adapter":      # used for a model only when its add-on asks for it
                    adapters.append(path)
                elif kind not in COMPANIONS and meta.get("general.type", "model") == "model":
                    found.append(Model(path, files, meta))
        for model in found:
            near = [path for path in pictures if path.parent == model.path.parent]
            model.pictures = next((path for path in near if model.stem.lower() in path.stem.lower()), near[0] if near else None)
            for one in suggestions:
                if model.path.parent.parts[-2:] == tuple(one.repo.split("/")) or model.stem.lower() in one.stems:
                    model.name, model.title, model.maker, model.short = one.name, one.title, one.by, True
                    model.pictures = model.pictures or next((path for path in pictures if path.name in one.extra), None)
                    model.warning = one.warning
                    if one.adapter:
                        model.adapter = next((path for path in sorted(adapters, key=lambda path: path.parent != model.path.parent) if path.name == one.adapter), None)
                        model.lacks = "" if model.adapter else one.adapter
                    break
        for one in media if self.media_folder else ():
            for size in one.sizes:
                try:
                    found.append(Maker(one, size, lambda place: media_place(self.media_folder, place)))
                except OSError:                  # not all of it is here
                    continue
        taken, given = {}, set()
        for model in found:
            taken.setdefault(model.name, []).append(model)
        for name, same in taken.items():
            # The one that has been here longest keeps the plain name, so a name
            # apps use never comes to mean another file.
            # Each knows its longer names as well, also when it is the only one:
            # an app that was set up with one goes on when the others are removed.
            longer = []
            for i, model in enumerate(sorted(same, key=lambda m: (m.path.stat().st_mtime_ns if m.path.exists() else 0, m.path.name))):
                # The same size from two makers gets the maker's name as well, and then a number.
                long = f"{name}:{(model.size or str(i + 1)).lower()}"
                maker = f"{long}-{model.path.parent.parent.name.lower()}"
                longer.append((model, long, maker))
                long = next(one for one in (long, maker, *(f"{long}-{n}" for n in range(2, 1000))) if one not in given)
                given.add(long)
                model.also.append(long)
                if i:
                    model.name = long
            for model, *names in longer:         # a name never means two of them
                model.also += [one for one in names if one not in given]
                given.update(names)
        self.troubles = troubles
        self.models = sorted(found, key=lambda model: (model.title.lower(), -model.bytes))
        return self.models

    def by_id(self, id_):
        for model in self.models:
            if model.id == id_:
                return model
        raise Problem("That model isn't on this PC any more.", 404)


def plain(name):
    return re.sub(r"[\s_]+", "-", name.strip().lower())


def find(models, name):
    """What an app means by a model's name. `models` are {id, name, also, options}.

    Gives (model or None, {setting: choice}, known). After an @ come choices of the
    model's settings, as in dory-2.0@4. A name that has nothing to do with the
    models here gives None: apps that insist on a name send all kinds of them.
    A name that nearly fits is a mistake, and quietly answering with another
    model would hide it.
    """
    name, _, extra = plain(name).partition("@")
    name = name.removesuffix(":latest").removesuffix(".gguf")
    if not name:
        return None, {}
    model = next((m for m in models if plain(m["name"]) == name), None) or next((m for m in models if name in map(plain, m["also"])), None)
    if model is None:
        known = {word for m in models for one in (m["name"], *m["also"]) for word in words(one.partition(":")[0]) if len(word) > 3 and word.isalpha() and word not in PLAIN}
        if any(difflib.get_close_matches(word, known, 1, 0.8) for word in words(name)):
            raise Problem(f"There is no model called {name}. Kite has: {', '.join(m['name'] for m in models)}.", 404)
        return None, {}
    chosen = {}
    for word in filter(None, extra.split(",")):
        key = next((key for key, labels in model["options"].items() for label in labels if plain(label) == word), None)
        if key is None:
            raise Problem(f"{model['name']} has no setting called {word}. It has: {', '.join(plain(label) for labels in model['options'].values() for label in labels)}.", 404)
        chosen[key] = next(label for label in model["options"][key] if plain(label) == word)
    return model, chosen
