"""Where things are, and the few helpers everything uses."""

import json
import os
import re
import tempfile
from pathlib import Path


class Problem(Exception):
    """Something the user should read. `text` is one plain sentence or two."""

    def __init__(self, text, status=503, detail="", code=""):
        super().__init__(text)
        self.text, self.status, self.detail = text, status, detail
        self.code = code             # a word an app can go by, where there is one: FULL


FULL = "card_full"                   # no room on the card, though Kite's own models have made way


class Paths:
    def __init__(self, root=None):
        home = Path.home()
        root = root or os.environ.get("KITE_ROOT")
        if root:  # the tests' own little world
            root = Path(root)
            self.data, self.config, self.run = root / "data", root / "config", root / "run"
        else:
            self.data = Path(os.environ.get("XDG_DATA_HOME") or home / ".local/share") / "kite"
            self.config = Path(os.environ.get("XDG_CONFIG_HOME") or home / ".config") / "kite"
            self.run = Path(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}") / "kite"
        self.models = self.data / "models"
        self.media = self.data / "media"         # not among the models: parts of these look like language models
        self.engines = self.data / "engines"
        self.running = self.run / "engines"
        self.control = self.run / "control.sock"
        self.settings = self.config / "settings.json"
        self.downloads = self.data / "downloads.json"
        self.own_addons = self.config / "addons"
        self.addons = Path(__file__).resolve().parent.parent / "addons"

    def make(self):
        for folder in (self.data, self.config, self.run, self.running, self.models, self.media, self.engines, self.own_addons):
            folder.mkdir(parents=True, exist_ok=True)
        for folder in (self.config, self.run, self.running):
            folder.chmod(0o700)


def read_json(path, fallback):
    try:
        value = json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return fallback
    return value if isinstance(value, type(fallback)) else fallback


def write_json(path, value):
    """All of it or nothing, also when the power goes."""
    path = Path(path)
    handle, name = tempfile.mkstemp(dir=path.parent, prefix=".kite-")
    try:
        with os.fdopen(handle, "w") as file:
            json.dump(value, file, indent=1, ensure_ascii=False)
            file.flush()
            os.fsync(file.fileno())
        os.replace(name, path)
    except BaseException:
        Path(name).unlink(missing_ok=True)
        raise


def gb(count):
    """Sizes as the card's own tools count them, in 1024s."""
    size = count / (1 << 30)
    return f"{size:.0f} GB" if size >= 99.5 else f"{size:.1f} GB" if size >= 0.95 else f"{max(1, round(count / (1 << 20)))} MB"


def where(error):
    """The kind of an error and its place, without its text: the text of an
    error during a request often quotes the request."""
    trace, place = error.__traceback__, "?"
    while trace:
        place = f"{os.path.basename(trace.tb_frame.f_code.co_filename)}:{trace.tb_lineno}"
        trace = trace.tb_next
    return f"{type(error).__name__} at {place}"


def told(error):
    """An error with its own words, for places where no chat ever is."""
    return f"{error} ({where(error)})" if str(error) else where(error)


def words(text):
    return [word for word in re.split(r"[^a-z0-9]+", text.lower()) if word]
