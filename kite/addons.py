"""Add-ons: one Python file each, with a setup(kite) function that says what it
adds. Kite's own are in addons/, the user's in ~/.config/kite/addons/.

setup() only declares. The functions it hands over run later, in one of two
places: those that see a request run in the door, which has no network and
can't write a file; the others run in the service, which never sees a request.
"""

import importlib.util
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from .common import where


@dataclass
class Release:
    """A ready-made program from GitHub's releases. `files` may hold a *."""
    repo: str
    tag: str
    files: list
    program: str = "llama-server"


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
    command: Callable = None  # (model, socket, flags) -> its command line; None: llama-server's
    llama: bool = True        # takes llama.cpp's options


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
    more: bool = False        # out of sight, under More
    names: bool = False       # list model@choice for apps that only offer a list
    offers: Callable = None   # (value, model) -> False hides a choice for this model
    addon: str = ""

    @property
    def id(self):
        return f"{self.addon}.{self.key}"

    @property
    def named(self):
        return isinstance(self.models, (list, tuple, set))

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


class Kite:
    """What an add-on gets."""

    addon = ""

    def __init__(self):
        self.engines, self.settings, self.flag_makers, self.memories = [], [], [], []
        self.hooks, self.suggestions, self.neighbours = [], [], []

    def engine(self, key, title, source, **more):
        self._replace(self.engines, Engine(key, title, source, **more))

    def setting(self, key, title, choices, default=None, **more):
        """A choice per model, drawn in the window."""
        if not isinstance(choices, dict):
            choices = {str(choice): choice for choice in choices}
        default = str(default) if default is not None else next(iter(choices))
        if default not in choices:
            raise ValueError(f"{key}: {default} isn't one of its choices")
        self.settings.append(Setting(key, title, choices, default, addon=self.addon, **more))

    def flags(self, kinds, make):
        """Options a kind of model always starts with: make(model, chosen) -> {"--option": value}."""
        self.flag_makers.append((kinds, make))

    def memory(self, kinds, count):
        """The size of the chat on the card: count(model, chosen, tokens) -> bytes."""
        self.memories.append((kinds, count))

    def on_request(self, look):
        """look(request) may change request.body, .chosen or .model before a model is picked."""
        self.hooks.append(look)

    def suggest(self, name, title, **more):
        self.suggestions.append(Suggestion(name, title, **more))

    def neighbour(self, unit, title, free=None):
        """Another program that uses the card, and the command that makes it let go."""
        self.neighbours.append((unit, title, free))

    @staticmethod
    def _replace(items, item):
        items[:] = [one for one in items if one.key != item.key] + [item]


LISTS = ("engines", "settings", "flag_makers", "memories", "hooks", "suggestions", "neighbours")


def load(paths, guard=None):
    """All add-ons, and what was wrong with those that didn't load."""
    kite, report = Kite(), []
    files = {file.stem: file for folder in (paths.addons, paths.own_addons) if Path(folder).is_dir() for file in sorted(Path(folder).glob("*.py"))}
    stuck = guard.read_text().strip() if guard and guard.exists() else ""
    for name, file in files.items():
        own = file.parent == Path(paths.own_addons)
        if name == stuck and own:
            report.append({"name": name, "own": own, "error": "Kite stopped while it was loading this one, so it is left out. Change the file to try again."})
            if guard.stat().st_mtime >= file.stat().st_mtime:
                continue
            report.pop()
        before = {key: list(getattr(kite, key)) for key in LISTS}
        if guard and own:
            guard.write_text(name)
        error = ""
        try:
            spec = importlib.util.spec_from_file_location(f"kite_addon_{name}", file)
            module = importlib.util.module_from_spec(spec)
            sys.modules[spec.name] = module
            spec.loader.exec_module(module)
            kite.addon = name
            module.setup(kite)
        except BaseException as problem:  # sys.exit() in an add-on must not end Kite
            if isinstance(problem, KeyboardInterrupt):
                raise
            error = f"{problem} ({where(problem)})" if str(problem) else where(problem)
            for key, value in before.items():
                getattr(kite, key)[:] = value
        report.append({"name": name, "own": own, "error": error})
        if guard and own:
            guard.unlink(missing_ok=True)
    return kite, report


# ----------------------------------------------------------------- choosing

def settings_for(kite, model, engine=None, known=None):
    """The settings this model has with this engine. Of two with the same key,
    the one that names the model's kind wins, and then the later one."""
    found = {}
    for one in kite.settings:
        if one.fits(model, engine) and (one.key not in found or one.named or not found[one.key].named):
            found[one.key] = one
    return [one for one in found.values() if known is None or not one.args or usable(one, model, known)]


def usable(setting, model, known):
    """An older engine may not have an option yet; it would refuse to start."""
    for value in setting.choices.values():
        if any(name.startswith("--") and name not in known for name in (setting.args(value, model) or {})):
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
        for name, value in (more or {}).items():
            if value is None or value is False:
                flags.pop(name, None)
            elif name == "--override-kv" and name in flags:
                flags[name] += "," + value  # given twice, only the last would count
            else:
                flags[name] = value

    for kinds, make in kite.flag_makers:
        if kinds is None or model.kind in kinds:
            add(make(model, chosen))
    for one in settings:
        if one.args:
            add(one.args(one.choices[chosen[one.key]], model))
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


def template(body, **values):
    """Switches for the model's chat template; the app's own win."""
    own = body.get("chat_template_kwargs")
    body["chat_template_kwargs"] = {**values, **(own if isinstance(own, dict) else {})}


def copy(value):
    return json.loads(json.dumps(value))
