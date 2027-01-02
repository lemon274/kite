"""Kite on Windows. Kite itself is written for Linux and stays as it is; this
puts Windows' own parts in the places where Linux' were, before Kite starts.

What it doesn't bring along is locking the models in: that is Linux' work."""

import asyncio
import functools
import hashlib
import os
import pathlib
import subprocess
import sys
import time
from pathlib import Path


def put_in_place():
    """Once, and before any other part of Kite is imported."""
    from kite import common
    if hasattr(common, "on_windows"):
        return
    common.on_windows = True
    common.Paths = _paths(common.Paths)
    common.write_json = patient(common.write_json)
    # A virus scanner may hold on to a new file for a moment, and Windows refuses to move it then.
    pathlib.Path.rename, pathlib.Path.replace, os.replace = patient(pathlib.Path.rename), patient(pathlib.Path.replace), patient(os.replace)
    _without_consoles()
    asyncio.open_unix_connection = connect

    from kite import addons, card, control, engines, manager, memory, network, sandbox, update
    from . import api, engine, firewall, graphics, service
    sandbox.wrap, sandbox.works, sandbox.nice, sandbox.limits = engine.wrap, lambda: "", lambda command: command, lambda: {"no_dumps": True, "no_swap": True}
    engines.Running, engines._unpack, engines._build, engines._download = engine.Running, engine.unpack, engine.build, engine.with_runtime(engines._download)
    engines.missing_tools, engines.check_tools = engine.missing_tools, engine.check_tools
    addons.load, addons.free_memory = engine.for_windows(addons.load), api.free_memory
    memory.all_of_it, memory.held = api.all_memory, api.held_memory
    network.opening = firewall.opening
    update.KIND, update.install = "zip", service.install
    card.program = manager.program = graphics.program
    card.Card = manager.Card = graphics.Card
    manager.socket = service.Sockets
    manager.Manager, control.Control = service.Manager, service.Control


def _paths(Linux):
    class Paths(Linux):
        def __init__(self, root=None):
            local, roaming = os.environ.get("LOCALAPPDATA") or Path.home() / "AppData/Local", os.environ.get("APPDATA") or Path.home() / "AppData/Roaming"
            # Always Windows' own places: what these say otherwise is about a Linux on the same PC.
            os.environ.update(XDG_DATA_HOME=str(local), XDG_CONFIG_HOME=str(roaming), XDG_RUNTIME_DIR=str(Path(local) / "Kite" / "run"))
            super().__init__(root)
            here = hashlib.sha256(str(self.run).lower().encode()).hexdigest()[:16]
            self.control, self.window = rf"\\.\pipe\kite-{here}", rf"\\.\pipe\kite-window-{here}"
    return Paths


def patient(function, seconds=3):
    @functools.wraps(function)
    def again(*values, **more):
        until = time.monotonic() + seconds
        while True:
            try:
                return function(*values, **more)
            except PermissionError:
                if time.monotonic() > until:
                    raise
                time.sleep(0.05)
    return again


def _without_consoles():
    """Else each program Kite starts opens a black window."""
    usual = subprocess.Popen.__init__

    def init(self, *values, creationflags=0, **more):
        if more.get("stdin") is None:     # there may be none to pass on, and nothing here reads one
            more["stdin"] = subprocess.DEVNULL
        usual(self, *values, creationflags=creationflags or subprocess.CREATE_NO_WINDOW, **more)
    subprocess.Popen.__init__ = init


# Linux gives each engine a socket in a folder of its own. Here the file of that
# name says which port the engine has, and the key without which it answers nobody.

class Keyed:
    """Puts the engine's key into the request that is written first, and the only
    name under which llama.cpp answers there."""

    def __init__(self, writer, key):
        self.writer, self.key = writer, key

    def write(self, data):
        if self.key:
            first, end, rest = data.partition(b"\r\n")
            data, self.key = first + end + b"Authorization: Bearer " + self.key.encode() + b"\r\n" + rest.replace(b"Host: kite\r\n", b"Host: 127.0.0.1\r\n", 1), ""
        self.writer.write(data)

    def __getattr__(self, name):
        return getattr(self.writer, name)


async def connect(path=None, sock=None, limit=1 << 16):
    if sock is not None:
        return await asyncio.open_connection(sock=sock, limit=limit)
    from kite.common import Paths
    path = str(path)
    if path.startswith("/run/kite/"):
        path = Paths().running / path.removeprefix("/run/kite/")
    port, key = Path(path).read_text().split()
    reader, writer = await asyncio.open_connection("127.0.0.1", int(port), limit=limit)
    return reader, Keyed(writer, key)


def python(windowless=False):
    """This Python, without a console or with one."""
    here = Path(sys.executable)
    other = here.with_name("pythonw.exe" if windowless else "python.exe")
    return str(other if other.exists() else here)


def start(*words, **more):
    """Another part of Kite, as a program of its own that outlives this one."""
    flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    line = [python(windowless=True), "-B", "-X", "utf8", "-c", f"import sys; sys.path[:0] = {_places()!r}; from kite_windows.__main__ import main; main(sys.argv[1:])", *words]
    for extra in (subprocess.CREATE_BREAKAWAY_FROM_JOB, 0):
        try:
            return subprocess.Popen(line, creationflags=flags | extra, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True, **more)
        except PermissionError:       # what it was started from doesn't let it go
            continue


def _places():
    import kite
    return sorted({str(Path(__file__).resolve().parent.parent), str(Path(kite.__file__).resolve().parent.parent)})
