"""Runs Kite's own tests on Windows, with Windows' parts in place, and then
those for the parts themselves. For Windows' Python: python tests\\run.py [names]"""

import asyncio
import ctypes
import io
import msvcrt
import sys
import time
import unittest
from ctypes import wintypes
from pathlib import Path

HERE = Path(__file__).resolve().parent
SOURCE = HERE.parent.parent
sys.path[:0] = [str(SOURCE), str(HERE.parent), str(SOURCE / "tests"), str(HERE)]

from kite_windows import put_in_place, python  # noqa: E402

put_in_place()

import world  # noqa: E402
from kite_windows import engine  # noqa: E402

# The made-up engine is a Python file. Here it gets a port and a key, as the real one does.
for linux, windows in ((' s = socket.socket(socket.AF_UNIX); s.bind(flag("--host"))'.strip(), 's = socket.socket(); at = flag("--host").split(":"); s.bind((at[0], int(at[1] if at[1:] else flag("--port"))))'),
                       ("REACH = reach()", "REACH = []"),
                       ('"flags": flags,', '"flags": [word.replace(chr(92), "/") for word in flags],'),
                       ("    said = body.decode", '    if headers.get("authorization") != "Bearer " + os.environ["LLAMA_API_KEY"]: return answer({"error": "no key"}, "401 Unauthorized")\n    del headers["authorization"]\n    said = body.decode')):
    assert world.ENGINE.count(linux) == 1, linux
    world.ENGINE = world.ENGINE.replace(linux, windows)


class Pretended(io.FileIO):
    """The pretended models are many gigabytes, and take that much of the disk here unless Windows is told."""

    def __init__(self, *about):
        time.sleep(0.02)          # Windows' clock for files has steps, and the oldest one keeps the plain name
        super().__init__(*about)

    def truncate(self, size):
        kernel, file = ctypes.WinDLL("kernel32"), wintypes.HANDLE(msvcrt.get_osfhandle(self.fileno()))
        assert kernel.DeviceIoControl(file, 0x900C4, None, 0, None, 0, ctypes.byref(wintypes.DWORD()), None)
        assert kernel.SetFilePointerEx(file, ctypes.c_longlong(size), None, 0) and kernel.SetEndOfFile(file)

world.open = Pretended
usual = engine.Running.line
engine.Running.line = lambda self: [python(), "-B", "-X", "utf8", *usual(self)] if not usual(self)[0].endswith(".exe") else usual(self)

# Tests that start Kite as a program of its own do it the way Linux does.
start_program = asyncio.create_subprocess_exec


async def started(program, *words, **more):
    if program == "/usr/bin/python3":
        place = f"import sys; sys.path[:0] = {sys.path[:4]!r}; from kite_windows import put_in_place; put_in_place()\n"
        program, words = python(), ["-X", "utf8"] + [place + word.replace("from kite import cli; cli.main", "from kite_windows.__main__ import main; main") if "sys.path" in word else word for word in words]
    return await start_program(program, *words, **more)

asyncio.create_subprocess_exec = started

import test_troubles  # noqa: E402

cancelling = test_troubles.Getting.test_cancelling_sweeps_up_after_the_engine


async def cancelling_once_it_is_here(self):
    """It counts on the file being quicker than the first step of the engine, which a busy PC doesn't promise."""
    until = self.until
    self.until = lambda true, *seconds: until(lambda: true() and all(one.what == "here" for one in self.kite.desk.all.values()), *seconds)
    await cancelling(self)

test_troubles.Getting.test_cancelling_sweeps_up_after_the_engine = cancelling_once_it_is_here

LINUX_ONLY = {      # tests of what Windows does in another way; test_windows has its own for those
    "Rules.test_the_firewall": "ufw",
    "Strangers.test_the_control_socket_is_private": "a named pipe has no file mode",
    "Trouble.test_sleep": "looks in /proc",
    "AtOnce.test_unloading_at_any_moment_of_a_start": "looks in /proc",
    "Reading.test_an_old_file_put_back_counts_as_changed": "renames one file over another, which Windows doesn't",
}


def those(names):
    suite = unittest.defaultTestLoader.loadTestsFromNames(names)

    def each(some):
        for one in some:
            if isinstance(one, unittest.TestSuite):
                yield from each(one)
            else:
                yield one
    found = unittest.TestSuite()
    for one in each(suite):
        if not hasattr(one, "_testMethodName") or ".".join(one.id().split(".")[-2:]) not in LINUX_ONLY:
            found.addTest(one)
    return found


names = sys.argv[1:] or ["test_core", "test_network", "test_service", "test_spread", "test_troubles", "test_windows"]
result = unittest.TextTestRunner(verbosity=1).run(those(names))
sys.stdout.flush()
import os  # noqa: E402

os._exit(not result.wasSuccessful())
