"""The graphics card, through nvidia-smi."""

import asyncio
import re
from pathlib import Path

MIB = 1 << 20


async def ask(*options):
    try:
        run = await asyncio.create_subprocess_exec("nvidia-smi", *options, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
        text, _ = await asyncio.wait_for(run.communicate(), 10)
    except (OSError, asyncio.TimeoutError):
        return []
    return [[cell.strip() for cell in line.split(",")] for line in text.decode(errors="replace").splitlines() if line.strip()]


class Card:
    def __init__(self):
        self.name, self.total, self.free, self.programs = "", 0, 0, []

    async def look(self):
        rows, programs = await asyncio.gather(
            ask("--query-gpu=name,memory.total,memory.free", "--format=csv,noheader,nounits"),
            ask("--query-compute-apps=pid,used_memory", "--format=csv,noheader,nounits"))
        try:
            self.name, self.total, self.free = rows[0][0], int(rows[0][1]) * MIB, int(rows[0][2]) * MIB
        except (IndexError, ValueError):
            self.name, self.total, self.free = "", 0, 0
        self.programs = [(int(pid), int(used) * MIB) for pid, used in (row[:2] for row in programs if len(row) >= 2) if pid.isdigit() and used.isdigit()]
        return self

    def biggest(self, but=()):
        """Who else has the most of it: (pid, bytes), or nothing."""
        return max(((pid, used) for pid, used in self.programs if pid not in but), key=lambda one: one[1], default=None)


def program(pid):
    """What a person would call it: the systemd unit it belongs to, and its name."""
    try:
        unit = re.search(r"([^/]+\.(?:service|scope))\s*$", Path(f"/proc/{pid}/cgroup").read_text())
        return (unit[1] if unit else ""), Path(f"/proc/{pid}/comm").read_text().strip()
    except OSError:
        return "", "another program"
