"""The door on Windows. The same as on Linux, but not locked in."""

import asyncio
import base64
import json
import socket
import sys

from . import put_in_place


def run():
    put_in_place()
    from kite import door, network

    from . import api

    class Door(door.Door):
        async def serve(self, reader, writer):
            while not self.state["port"]:       # one that waited for a new door may come before the first word from the service
                await asyncio.sleep(0.01)
            await super().serve(reader, writer)

        def is_ours(self, peer):
            """Only programs of the user who is signed in here. Other devices too when the user wants that."""
            if self.state["network"]:
                return network.near(peer[0], self.state["key"])
            asker = api.asker(peer, self.state["port"])
            return asker is not None and api.session(asker) == api.session()

    door.Door = Door
    about = json.loads(sys.stdin.buffer.readline())
    api.no_crash_windows()
    for name in ("control", "listen"):
        one = socket.fromshare(base64.b64decode(about[name]))
        one.setblocking(False)
        about[name] = one.detach()
    sys.stdout.write("here\n")
    sys.stdout.flush()
    # Windows ties a port to the first program that waits for it in its newer way, and
    # there is a new door each time the add-ons are read. The older way has no such tie.
    asyncio.run(door.main(about), loop_factory=asyncio.SelectorEventLoop)
