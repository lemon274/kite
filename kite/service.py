"""The service's own start and end."""

import asyncio
import fcntl
import resource
import signal

from .common import Paths
from .control import Control
from .manager import Manager
from .sleepwatch import SleepGuard


async def serve(while_open=False):
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))   # a crash must not leave a copy of a chat
    paths = Paths()
    paths.make()
    alone = open(paths.run / "lock", "w")      # held for as long as this program lives
    try:
        fcntl.flock(alone, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        raise SystemExit("Kite's service is already running.") from None
    manager = Manager(paths)
    ending = asyncio.Event()
    for sign in (signal.SIGTERM, signal.SIGINT):
        asyncio.get_running_loop().add_signal_handler(sign, ending.set)
    await manager.start()
    control = Control(manager, ending, while_open)
    await control.start()
    manager.sleep_guard = SleepGuard(manager)
    watching = asyncio.create_task(manager.sleep_guard.run())
    await ending.wait()
    control.server.close()                      # who comes now gets a new service, not one that is leaving
    paths.control.unlink(missing_ok=True)
    manager.ending = True
    watching.cancel()
    manager.sleep_guard.stop()
    await manager.stop()


def run(while_open=False):
    asyncio.run(serve(while_open))
