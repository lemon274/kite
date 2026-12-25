"""Hears that the PC is going to sleep, in time to clear the memory first."""

import asyncio
import subprocess


class SleepGuard:
    def __init__(self, manager):
        self.manager, self.lock, self.holds = manager, None, None    # not known yet

    async def _hold(self):
        """Linux waits for this for a few seconds before it sleeps."""
        try:
            self.lock = await asyncio.create_subprocess_exec(
                "systemd-inhibit", "--what=sleep", "--mode=delay", "--who=Kite", "--why=Clearing chats from memory", "sleep", "infinity",
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            await asyncio.sleep(0.5)
            self.holds = self.lock.returncode is None
        except OSError:
            self.holds = False

    def _release(self):
        if self.lock and self.lock.returncode is None:
            self.lock.kill()

    async def run(self):
        while not self.manager.ending:
            try:
                watch = await asyncio.create_subprocess_exec(
                    "gdbus", "monitor", "--system", "--dest", "org.freedesktop.login1", "--object-path", "/org/freedesktop/login1",
                    stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            except OSError:
                self.holds = False
                return
            await self._hold()
            self.manager.changed()
            async for line in watch.stdout:
                if b"PrepareForSleep" in line:
                    if b"true" in line:
                        try:         # Linux waits no longer than this either
                            await asyncio.wait_for(self.manager.before_sleep(), 14)
                        except asyncio.TimeoutError:
                            pass
                        self._release()
                    else:
                        await self._hold()
                        self.manager.after_sleep()
            self._release()
            self.holds = False
            self.manager.after_sleep()
            await asyncio.sleep(5)

    def stop(self):
        self._release()
