"""The graphics card. NVIDIA's tool knows how full it is; who has how much of
it only Windows knows."""

import asyncio
from pathlib import Path

from kite import card

from . import api


class Card(card.Card):
    manager = None        # to guess by, where Windows doesn't count

    async def look(self):
        _, counted = await asyncio.gather(super().look(), asyncio.to_thread(api.card_memory))
        if counted:
            self.programs = sorted(counted.items())
        elif self.manager:
            self.programs = [(one.inside, one.need["total"] if one.need["least"] == one.need["total"] else min(one.need["total"], max(one.need["least"], self.total * 3 // 4)))
                             for one in self.manager.running.values() if one.inside and one.state != "gone"]
        return self


def program(pid):
    """As if it were a unit of Linux, by which add-ons know a neighbour: ollama.exe is ollama.service."""
    name = Path(api.path_of(pid)).stem
    return (f"{name.lower()}.service", name) if name else ("", "another program")
