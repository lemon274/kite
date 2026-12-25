"""The service's own start and end."""

import asyncio
import resource
import signal

from .control import Control
from .manager import Manager
from .sleepwatch import SleepGuard


async def serve():
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))   # a crash must not leave a copy of a chat
    manager = Manager()
    ending = asyncio.Event()
    for sign in (signal.SIGTERM, signal.SIGINT):
        asyncio.get_running_loop().add_signal_handler(sign, ending.set)
    await manager.start()
    control = Control(manager)
    await control.start()
    manager.sleep_guard = SleepGuard(manager)
    watching = asyncio.create_task(manager.sleep_guard.run())
    await ending.wait()
    manager.ending = True
    watching.cancel()
    manager.sleep_guard.stop()
    await manager.stop()


def run():
    asyncio.run(serve())
