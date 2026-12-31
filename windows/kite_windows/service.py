"""The service on Windows: its start and end, sleep, and how the window reaches it."""

import asyncio
import base64
import json
import os
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

from kite import control, manager, network
from kite.common import Paths, Problem

from . import _places, api, firewall, python

ICON = Path(__file__).resolve().parent / "kite.ico"

# What Linux calls "reuse" lets any program take the port away on Windows. This is the opposite.
Sockets = SimpleNamespace(**{**vars(socket), "SO_REUSEADDR": socket.SO_EXCLUSIVEADDRUSE})


class Manager(manager.Manager):
    def __init__(self, *values, **more):
        super().__init__(*values, **more)
        self.card.manager = self
        self.power = None

    async def _open_door(self):
        """Runs until the door ends. It is a program of its own here too, so an
        add-on that hangs can be ended, and the service never sees a chat."""
        ours, theirs = socket.socketpair()
        about = {"control": 0, "listen": 0, "tables": None, "locked": False, "addons": [str(self.paths.own_addons), str(self.paths.addons)],
                 "without": [row["name"] for row in self.report if row["stuck"]]}
        line = [python(), "-B", "-X", "utf8", "-c", f"import sys; sys.path[:0] = {_places()!r}; from kite_windows import door; door.run()"]
        try:
            self.door = await asyncio.create_subprocess_exec(*line, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            about["control"], about["listen"] = (base64.b64encode(one.share(self.door.pid)).decode() for one in (theirs, self.listening))
            self.door.stdin.write(json.dumps(about).encode() + b"\n")
            await self.door.stdout.readline()        # it has them now, or it is gone
        finally:
            theirs.close()
        reader, self.door_writer = await asyncio.open_connection(sock=ours, limit=1 << 20)
        self.tell_door()
        try:
            while line := await reader.readline():
                self._heard(json.loads(line))
        except ConnectionError:
            pass
        self.door_writer.close()
        self.close_door()
        await self.door.wait()

    def _ended(self, one, state, code):
        super()._ended(one, state, code)
        if code > 128 and (trouble := self.troubles.get(one.model.id)):
            trouble["text"] = trouble["text"].replace(f"signal {code - 128}", f"error 0x{code:X}")

    def change(self, key, value):
        if key == "folder_add" and (folder := Path(str(value)).expanduser()) == Path(folder.anchor or "."):
            raise Problem("That is too much to look through. Choose the folder with the models in it.", 400)
        super().change(key, value)

    def notify(self, title, text):
        if not os.environ.get("KITE_ROOT"):
            api.notify(title, text, ICON)

    def _privacy(self):
        gaps = ["Kite can't clear its memory before the PC sleeps. Stop it yourself first: kite stop"] if self.sleep_guard and self.sleep_guard.holds is False else []
        return {"gaps": gaps}


class Control(control.Control):
    """The same talk over a named pipe, which other users can't write to."""

    async def listen(self):
        loop = asyncio.get_running_loop()

        def line():
            reader = asyncio.StreamReader(limit=1 << 20, loop=loop)
            return asyncio.StreamReaderProtocol(reader, self.serve, loop=loop)
        [self.server] = await loop.start_serving_pipe(line, self.manager.paths.control)

    async def do(self, wish):
        what = wish.get("do")
        if what == "end":
            asyncio.get_running_loop().call_later(0.2, self.ending.set)
            return None
        if what == "change" and wish.get("key") == "network" and wish.get("value") and not os.environ.get("KITE_ROOT"):
            # Before it listens: else Windows asks a question of its own, about Python.
            await asyncio.to_thread(firewall.let_in, self.manager.port, network.address())
        try:
            return await super().do(wish)
        except Problem as problem:
            problem.text = problem.text.replace("systemctl --user restart kite", "kite stop")
            raise


class SleepGuard:
    def __init__(self, manager):
        self.manager, self.holds, self.power = manager, None, None

    async def run(self):
        loop = asyncio.get_running_loop()

        def before():             # Windows waits a few seconds for this
            try:
                asyncio.run_coroutine_threadsafe(self.manager.before_sleep(), loop).result(5)
            except Exception:
                pass

        self.power = api.Sleep(before, lambda: loop.call_soon_threadsafe(self.manager.after_sleep))
        self.holds = self.power.works
        self.manager.changed()

    def stop(self):
        if self.power:
            self.power.close()


async def install(paths, new):
    """The installer of a newer Kite, in a window of its own. It ends this
    service and opens Kite again; Kite's window closes itself for it."""
    try:
        subprocess.Popen(f'cmd.exe /d /c ""{new / "windows/Install Kite.cmd"}""', cwd=new, creationflags=subprocess.CREATE_NEW_CONSOLE | subprocess.CREATE_BREAKAWAY_FROM_JOB)
    except OSError as error:
        raise Problem(f"The installer doesn't start ({error.strerror}). It is here: {new / 'windows'}") from None


async def serve(while_open=False):
    import msvcrt
    paths = Paths()
    paths.make()
    alone = open(paths.run / "lock", "a+")       # held for as long as this program lives
    try:
        alone.seek(0)
        msvcrt.locking(alone.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError:
        return print("Kite's service is already running.")
    api.no_crash_windows()
    together = api.Job(leave=True)      # the installer of a newer Kite
    together.add()                 # whatever happens to this program, no model stays behind
    one, ending = Manager(paths), asyncio.Event()
    await one.start()
    talk = Control(one, ending, while_open)
    await talk.start()
    one.sleep_guard = SleepGuard(one)
    await one.sleep_guard.run()
    while not ending.is_set():     # in short steps, so Ctrl+C in a terminal gets through
        try:
            await asyncio.wait_for(ending.wait(), 1)
        except asyncio.TimeoutError:
            pass
    talk.server.close()            # who comes now gets a new service, not one that is leaving
    one.ending = True
    one.sleep_guard.stop()
    await one.stop()
    shutil.rmtree(paths.running, ignore_errors=True)


def run(while_open=False):
    try:
        asyncio.run(serve(while_open))
    except KeyboardInterrupt:
        pass
    sys.stdout and sys.stdout.flush()
    os._exit(0)                    # and all its programs with it


def background():
    """Starts the service for a window, and starts it again should it crash. It ends when the window is closed."""
    starts = []
    while True:
        starts = [then for then in starts if time.monotonic() - then < 60] + [time.monotonic()]
        line = [sys.executable, "-B", "-X", "utf8", "-c", f"import sys; sys.path[:0] = {_places()!r}; from kite_windows.__main__ import main; main(['serve', '--while-open'])"]
        if subprocess.run(line, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0 or len(starts) >= 5:
            return
        time.sleep(2)
