"""Add-ons: one Python file each, with a setup(kite) function that says what it
adds. Kite's own are in addons/, the user's in ~/.config/kite/addons/.

setup() only declares. The functions it hands over run later, in one of two
places: those that see a request run in the door, which has no network and
can't write a file; the others run in the service, which never sees a request.
"""

import importlib.util
import re
import shlex
import sys
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from .common import told


MAKES = ("image", "music", "transcript")     # what models make that don't write: pictures, music, and what is said in a recording


@dataclass
class Release:
    """A ready-made program from GitHub's releases. `files` may hold a *."""
    repo: str
    tag: str
    files: list
    program: str = "llama-server"
    whole: bool = False       # keeps its folders, for a program that isn't llama.cpp
    beside: list = field(default_factory=list)   # files from elsewhere that it can't start without: (address, bytes, sha256)
    windows: list = None      # its files there, when their names don't follow from the others


@dataclass
class Git:
    """Source code at one exact commit, built on this PC. Any llama.cpp fork
    needs no more than this."""
    url: str
    commit: str
    program: str = "llama-server"
    options: list = field(default_factory=list)


@dataclass
class Engine:
    key: str
    title: str
    source: Any
    kinds: list = None        # model kinds it is here for; None: whatever it can read
    models: Callable = None   # a function of the model, when not all of those kinds will do
    command: Callable = None  # (model, socket, flags) -> its command line; None: llama-server's
    llama: bool = True        # takes llama.cpp's options
    instead: bool = False     # beside the usual one: only for models the user chooses it for
    spread: bool = False      # keeps a model's experts in normal memory by itself, and the busy ones on the card
    beside: int = 6 << 30     # and what has to be free of normal memory besides them, so the PC goes on as usual
    pictures: bool = False    # it can look at them, for one that isn't llama.cpp
    sampling: list = None     # of temperature and the like, those it takes; None: all of them
    note: str = ""            # what choosing it brings
    size: str = ""            # of the download, said until it is here
    makes: str = ""           # one of MAKES, for one that doesn't write
    make: Callable = None     # async (job, link) -> [(bytes, type)]: has it make something. It runs in the door
    ready: str = "/health"    # answers once it can work
    warm: tuple = None        # (path, body) of a small request that gets it going, so the first real one isn't slow
    env: dict = field(default_factory=dict)    # what else it finds in its surroundings


@dataclass
class Written:
    """A word of an engine's command line that is a file: Kite writes this text into it first."""
    name: str
    text: str


@dataclass
class Way:
    """How a model can run: so much of the card, and so much of normal memory."""
    card: int                 # 0 for one that runs on the processor
    memory: int = 0
    text: str = ""            # what that is like, when it isn't simply on the card
    flags: dict = field(default_factory=dict)    # for the engine's command
    slow: bool = False


@dataclass
class MediaSize:
    label: str                # Q8, as it is in its name when there are two
    title: str                # what to call it
    files: dict               # what it is for -> (owner/repo/file, bytes). The first is the one that is only its own
    ways: list                # from the quickest to the one that needs least of the card
    note: str = ""
    advise: bool = True       # False for one Kite only offers: larger, and hardly better

    @property
    def bytes(self):
        return sum(count for _, count in self.files.values())


@dataclass
class Media:
    """A model that makes pictures or music, or writes down speech."""
    name: str
    title: str
    makes: str
    kind: str
    sizes: list
    by: str = ""
    about: str = ""
    rank: int = 0             # how good it is beside the others that make the same; the best comes first
    licence: str = ""
    terms: str = ""           # what one may not do with it, in a sentence
    address: str = ""         # where its licence is
    edits: int = 0            # how many pictures it can begin with
    likes: list = field(default_factory=list)    # sizes it is good at, the usual one first
    step: int = 16            # its width and height are multiples of this
    most: int = 0             # pixels, or seconds of music
    usual: int = 60           # seconds of music, when the app doesn't say
    facts: dict = field(default_factory=dict)    # what its engine's functions want to know
    lyrics: str = ""          # "needed" when it can't do without
    credit: tuple = ()        # (text, address) its licence wants shown
    languages: list = field(default_factory=list)    # it understands, as en and the like
    advise: bool = True       # False for one Kite only offers, and never picks for the user


@dataclass
class Setting:
    key: str
    title: str
    choices: dict             # what the user reads -> what the functions get
    default: str
    models: Any = None        # kinds, a function of the model, or None for all
    help: str = ""
    notes: dict = field(default_factory=dict)   # a line for each choice
    table: list = field(default_factory=list)   # rows: a title, then a cell for each choice
    args: Callable = None     # (value, model) -> {"--option": value} when it starts
    request: Callable = None  # (value, request) on every request
    engine: str = "llama"     # "llama" for any llama.cpp, an engine's key, or None for all
    more: bool = False        # out of sight, under Advanced
    names: bool = False       # list model@choice for apps that only offer a list
    offers: Callable = None   # (value, model) -> False hides a choice for this model
    addon: str = ""
    number: int = 0           # of those with this key in this add-on, which may have one for each kind of model

    @property
    def id(self):
        return f"{self.addon}.{self.key}" + (f".{self.number}" if self.number else "")

    @property
    def named(self):
        return isinstance(self.models, (list, tuple, set, frozenset))

    def labels(self, model):
        found = [label for label, value in self.choices.items() if not self.offers or self.offers(value, model)]
        return found or [self.default]

    def fits(self, model, engine=None):
        if engine and self.engine not in (None, engine.key) and not (self.engine == "llama" and engine.llama):
            return False
        return self.models is None or (model.kind in self.models if self.named else bool(self.models(model)))


@dataclass
class Suggestion:
    name: str
    title: str
    by: str
    about: str
    repo: str
    sizes: list               # (what to call it, file, its size, note)
    extra: list = field(default_factory=list)  # more files that come with it
    kind: str = ""
    stems: list = field(default_factory=list)
    spread: bool = False      # much larger than the card, with its experts in normal memory
    facts: dict = field(default_factory=dict)  # what its file says of its kind, so Kite can tell whether it fits without asking the internet
    tables: list = field(default_factory=list) # for each size: how much of it is a table that stays on the disk
    adapter: str = ""         # a LoRA file all its sizes need: without it, it is another model
    warning: str = ""         # what one has to know before getting it


class Kite:
    """What an add-on gets."""

    addon = ""

    def __init__(self):
        self.engines, self.settings, self.flag_makers, self.memories, self.advisers = [], [], [], [], []
        self.hooks, self.suggestions, self.neighbours, self.media_models = [], [], [], []
        self.wrong = {}           # add-on -> the error one of its functions made

    # What an add-on declares is made into the right kinds here, where a mistake
    # still names its file. Later, everything may rely on it.

    def engine(self, key, title, source, kinds=None, **more):
        if not isinstance(source, (Release, Git)):
            raise TypeError(f"{key}: its source has to be a Release or a Git")
        if not re.fullmatch(r"\w[\w.-]*", key):
            raise ValueError(f"{key}: use only letters, digits, dots and - for an engine's key")
        if isinstance(source, Git):
            source.commit, source.options = str(source.commit), texts(source.options)
        else:
            source.tag, source.files = str(source.tag), texts(source.files)
            source.windows = texts(source.windows)
            source.beside = [(str(address), int(count), str(digest)) for address, count, digest in source.beside]
        functions(key, command=more.get("command"), models=more.get("models"), make=more.get("make"))
        if more.get("makes") and not (more["makes"] in MAKES and more.get("make") and more.get("command") and kinds):
            raise ValueError(f"{key}: an engine that makes something needs makes=\"image\", \"music\" or \"transcript\", kinds, command and make")
        more["note"], more["size"] = text(more.get("note")), text(more.get("size"))
        self._replace(self.engines, Engine(key, str(title), source, texts(kinds), **more))

    def setting(self, key, title, choices, default=None, **more):
        """A choice per model, drawn in the window."""
        choices = {str(label): value for label, value in (choices.items() if isinstance(choices, dict) else ((choice, choice) for choice in choices))}
        if not choices:
            raise ValueError(f"{key}: it has no choices")
        default = str(default) if default is not None else next(iter(choices))
        if default not in choices:
            raise ValueError(f"{key}: {default} isn't one of its choices")
        functions(key, args=more.get("args"), request=more.get("request"), offers=more.get("offers"))
        if isinstance(more.get("models"), str):
            more["models"] = [more["models"]]
        if not isinstance(more.get("models"), (list, tuple, set, frozenset)):
            functions(key, models=more.get("models"))
        more["more"], more["names"] = bool(more.get("more")), bool(more.get("names"))
        more["help"] = text(more.get("help"))
        more["notes"] = {str(label): text(note) for label, note in dict(more.get("notes") or {}).items()}
        more["table"] = [[text(cell) for cell in row] for row in more.get("table") or []]
        number = sum(one.addon == self.addon and one.key == str(key) for one in self.settings)
        self.settings.append(Setting(str(key), str(title), choices, default, addon=self.addon, number=number, **more))

    def flags(self, kinds, make):
        """Options a kind of model always starts with: make(model, chosen) -> {"--option": value}."""
        functions("flags", make=make)
        self.flag_makers.append((texts(kinds), make, self.addon))

    def sampling(self, kinds, advise):
        """What the maker advises for picking words, where that depends on the choices: advise(model, chosen)
        -> {"temperature": value}. It is shown in the window; what always holds goes in flags()."""
        functions("sampling", advise=advise)
        self.advisers.append((texts(kinds), advise, self.addon))

    def memory(self, kinds, count):
        """The size of the chat on the card: count(model, chosen, tokens) -> bytes."""
        functions("memory", count=count)
        self.memories.append((texts(kinds), count, self.addon))

    def on_request(self, look):
        """look(request) sees each request and may change request.body, also the model's name in it."""
        functions("on_request", look=look)
        self.hooks.append(look)

    def suggest(self, name, title, sizes, repo, by="", about="", extra=(), kind="", stems=(), spread=False, facts=None, tables=(), adapter="", warning=""):
        """A model on the first screen. Each size: what to call it, its file, how many bytes, and a note.
        Of a model in several files it is the first file, and the bytes of them all. With `facts`, some
        of what its file says, Kite tells whether each size fits this PC, and advises the best that does.
        `adapter` is a LoRA file in the same repo that every size needs.
        `warning` is said wherever the model is: before one gets it, and on its page."""
        sizes = [(str(size), str(file), int(count), text(note)) for size, file, count, note in sizes]
        if not sizes or not re.fullmatch(r"[\w.-]+/[\w.-]+", repo):
            raise ValueError(f"{name}: it needs a repo, as in owner/name, and at least one size")
        tables = [int(count) for count in tables] or [0] * len(sizes)
        if len(tables) != len(sizes):
            raise ValueError(f"{name}: tables has to have one number for each size")
        self.suggestions.append(Suggestion(str(name), str(title), text(by), text(about), repo, sizes, texts(extra or ()), text(kind), texts(stems or ()), bool(spread), dict(facts or {}), tables, text(adapter), text(warning)))

    def media(self, name, title, makes, kind, sizes, **more):
        """A model that makes pictures or music or writes down speech, with the files of each of its sizes. `kind` says which
        engines can run it, and `rank` where it stands among the others."""
        if makes not in MAKES:
            raise ValueError(f"{name}: makes has to be \"image\", \"music\" or \"transcript\"")
        if not sizes or not all(isinstance(size, MediaSize) and size.files and size.ways for size in sizes):
            raise ValueError(f"{name}: it needs at least one MediaSize, with its files and a Way to run it")
        for size in sizes:
            for place, count in size.files.values():
                if not re.fullmatch(r"[\w.-]+/[\w.-]+/[\w./ +()-]+", place) or ".." in place or int(count) <= 0:
                    raise ValueError(f"{name}: {place} has to look like owner/repo/file, with its size")
        self.media_models[:] = [one for one in self.media_models if one.name != name] + [Media(str(name), str(title), makes, str(kind), list(sizes), **more)]

    def neighbour(self, unit, title, free=None):
        """Another program that uses the card, and the command that makes it let go."""
        self.neighbours.append((str(unit), str(title), shlex.split(free) if isinstance(free, str) else texts(free)))

    @staticmethod
    def _replace(items, item):
        items[:] = [one for one in items if one.key != item.key] + [item]


def functions(where, **given):
    for name, one in given.items():
        if one is not None and not callable(one):
            raise TypeError(f"{where}: {name} has to be a function")


def text(some):
    return "" if some is None else str(some)


def texts(some):
    """A list of texts; one alone may be given without the list."""
    return None if some is None else [some] if isinstance(some, str) else [str(one) for one in some]


LISTS = ("engines", "settings", "flag_makers", "memories", "advisers", "hooks", "suggestions", "neighbours", "media_models")


def load(paths, guard=None, without=()):
    """All add-ons, and what was wrong with those that didn't load. `guard` is a
    file that names the ones that ended Kite while it loaded them; they are left
    out until they change. `without` names more of them."""
    kite, report = Kite(), []
    ours, own_ones = ({file.stem: file for file in sorted(Path(folder).glob("*.py"))} if Path(folder).is_dir() else {} for folder in (paths.addons, paths.own_addons))
    files = {**ours, **own_ones}
    stuck = set(without) & set(own_ones)
    if guard and guard.exists():
        since = guard.stat().st_mtime
        # ctime, since a file that is put back from a copy keeps its old mtime.
        stuck |= {name for name in guard.read_text().split("\n") if name in own_ones and own_ones[name].exists() and own_ones[name].stat().st_ctime <= since}

    def mark(names):
        if guard and names:
            guard.write_text("\n".join(sorted(names)))
        elif guard:
            guard.unlink(missing_ok=True)

    for name, file in files.items():
        own = name in own_ones
        if own and name in stuck:
            error = "Kite stopped while it was loading this one, so it is left out. Change the file to try again."
        elif own:
            mark(stuck | {name})
            error = _set_up(kite, name, file)
            mark(stuck)
        else:
            error = _set_up(kite, name, file)
        if error and own and name in ours and not _set_up(kite, name, ours[name]):
            error = error.rstrip(".") + ". Until then Kite's own is used."
        report.append({"name": name, "own": own, "error": error, "stuck": own and name in stuck})
    return kite, report


def _set_up(kite, name, file):
    """Lets one file say what it adds. All of it counts, or nothing."""
    before = {key: list(getattr(kite, key)) for key in LISTS}
    try:
        spec = importlib.util.spec_from_file_location(f"kite_addon_{name}", file)
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        kite.addon = name
        module.setup(kite)
        return ""
    except BaseException as problem:  # sys.exit() in an add-on must not end Kite
        if isinstance(problem, KeyboardInterrupt):
            raise
        for key, value in before.items():
            getattr(kite, key)[:] = value
        return told(problem)


# ----------------------------------------------------------------- choosing

def settings_for(kite, model, engine=None, known=None):
    """The settings this model has with this engine. Of two with the same key,
    the one that names the model's kind wins, and then the later one. One with
    a mistake is left out, and the rest goes on."""
    found = {}
    for one in kite.settings:
        try:
            fits = one.fits(model, engine) and one.labels(model) and usable(one, model, known)
        except Exception as problem:
            kite.wrong[one.addon] = told(problem)
            continue
        if fits and (one.key not in found or one.named or not found[one.key].named):
            found[one.key] = one
    return list(found.values())


def options(more):
    """What an add-on wants on the command line, once it is sure to be that."""
    if not more:         # also what is left of `on and {...}`
        return {}
    if not isinstance(more, Mapping) or not all(isinstance(name, str) for name in more):
        raise TypeError('options have to look like {"--name": value}')
    more = dict(more)
    for name, value in more.items():
        if value is None or value is False:
            continue
        if name in ("--ctx-size", "--ubatch-size"):     # Kite reckons with these two
            try:
                more[name] = int(value)
            except (TypeError, ValueError, OverflowError):
                raise TypeError(f"{name} has to be a whole number") from None
        if name == "--override-kv" and not isinstance(value, str):
            raise TypeError(f"{name} has to be a text")
    return more


def usable(setting, model, known):
    """An older engine may not have an option yet; it would refuse to start.
    `known` are the ones it has, or None when nobody can tell."""
    for value in setting.choices.values() if setting.args else ():
        if any(name.startswith("--") and known is not None and name not in known for name in options(setting.args(value, model))):
            return False
    return True


def chosen_for(model, settings, *layers):
    """The choice for each setting: its default, then what each layer says."""
    chosen = {}
    for one in settings:
        chosen[one.key] = one.default
        for layer in layers:
            label = str((layer or {}).get(one.key, ""))
            if label in one.choices:
                chosen[one.key] = label
        if model and chosen[one.key] not in (labels := one.labels(model)):
            chosen[one.key] = labels[-1]
    return chosen


def arguments(kite, model, settings, chosen):
    """One command line out of all that settings and add-ons ask for."""
    flags = {}

    def add(more):
        for name, value in options(more).items():
            if value is None or value is False:
                flags.pop(name, None)
            elif name == "--override-kv" and name in flags:
                flags[name] += "," + value  # given twice, only the last would count
            else:
                flags[name] = value

    for kinds, make, addon in kite.flag_makers:
        if kinds is None or model.kind in kinds:
            try:
                add(make(model, chosen))
            except Exception as problem:
                kite.wrong[addon] = told(problem)
    for one in settings:
        if one.args:
            try:
                add(one.args(one.choices[chosen[one.key]], model))
            except Exception as problem:
                kite.wrong[one.addon] = told(problem)
    return flags


# ------------------------------------------------------- for request functions

def take_effort(body):
    """How hard the app wants the model to think, in whichever of the three
    APIs it speaks. It is taken out, so the add-on can put in what its model
    understands. Gives "" when the app doesn't say."""
    effort = body.pop("reasoning_effort", None)
    for key in ("reasoning", "output_config"):
        inner = body.get(key)
        if isinstance(inner, dict) and "effort" in inner:
            effort = effort or inner.pop("effort")
            if not inner:
                del body[key]
    template = body.get("chat_template_kwargs")
    if isinstance(template, dict) and "reasoning_effort" in template:
        effort = effort or template.pop("reasoning_effort")
    thinking = body.get("thinking")
    if isinstance(thinking, dict) and thinking.get("type") == "disabled":
        effort = effort or "none"
    return str(effort or "").lower()


def free_memory():
    """How many bytes of normal memory programs could still get, without swapping."""
    try:
        with open("/proc/meminfo") as file:
            return next(int(line.split()[1]) << 10 for line in file if line.startswith("MemAvailable"))
    except (OSError, StopIteration, ValueError):
        return 0


def template(body, **values):
    """Switches for the model's chat template; the app's own win."""
    own = body.get("chat_template_kwargs")
    body["chat_template_kwargs"] = {**values, **(own if isinstance(own, dict) else {})}


def called(model, word):
    """Whether its file has this word in its name, or says so of itself: for models of one kind that differ in small things."""
    return any(word in str(name).lower() for name in (model.meta.get("general.name", ""), model.path.name))


def advice(kite, model, chosen):
    """What add-ons say about picking words, with these choices."""
    found = {}
    for kinds, advise, addon in kite.advisers:
        if kinds is None or model.kind in kinds:
            try:
                found.update(advise(model, chosen) or {})
            except Exception as problem:
                kite.wrong[addon] = told(problem)
    return found


def chat_size(kite, model, chosen, tokens):
    """An add-on's own sum for the chat's memory, or None where there is none."""
    for kinds, count, addon in reversed(kite.memories):
        if kinds is None or model.kind in kinds:
            try:
                return int(count(model, chosen, tokens))
            except Exception as problem:
                kite.wrong[addon] = told(problem)
    return None
