"""How the window and the command line talk to the service: a socket only this
user can open, one JSON object on each line."""

import asyncio
import json
import os

from .common import Problem, gb, where


class Control:
    """With `while_open` Kite is only there while someone uses it: a moment after
    the last window or terminal has gone, however it went, `ending` is set."""

    def __init__(self, manager, ending=None, while_open=False):
        self.manager, self.ending, self.while_open = manager, ending, while_open
        self.lines, self.windows, self.last = 0, 0, None
        manager.stays = not while_open

    def came(self):
        self.lines += 1
        if self.last:
            self.last.cancel()

    def went(self):
        self.lines -= 1
        if not self.lines:
            self.nobody(1)               # it may be opened again at once

    def nobody(self, seconds):
        if self.while_open:
            self.last = asyncio.get_running_loop().call_later(seconds, self.ending.set)

    def window(self, more):
        self.windows += more
        self.manager.stays = not self.while_open or self.windows > 0

    async def start(self):
        await self.listen()
        self.nobody(20)                  # whoever started it is on the way

    async def listen(self):
        path = self.manager.paths.control
        path.unlink(missing_ok=True)
        old = os.umask(0o177)
        try:
            self.server = await asyncio.start_unix_server(self.serve, str(path), limit=1 << 20)
        finally:
            os.umask(old)

    async def serve(self, reader, writer):
        def show(text):
            # A window that doesn't read gets the latest state later, not a pile of old ones.
            if writer.transport.get_write_buffer_size() < 4 << 20:
                writer.write(text.encode() + b"\n")

        jobs, looking, window = set(), None, False
        self.came()
        try:
            while line := await reader.readline():
                try:
                    wish = json.loads(line)
                    assert isinstance(wish, dict)
                except (ValueError, AssertionError):
                    break
                if wish.get("do") == "watch":
                    if wish.get("window") and not window:
                        window = True
                        self.window(1)
                    self.manager.watchers.add(show)
                    looking = looking or asyncio.create_task(self.look_at_card())
                    self.manager.spawn(self.manager.scan())
                    show(json.dumps({"state": self.manager.state()}, ensure_ascii=False))
                    continue
                job = asyncio.create_task(self.answer(wish, writer))
                jobs.add(job)
                job.add_done_callback(jobs.discard)
        except (OSError, ValueError):
            pass
        finally:
            self.manager.watchers.discard(show)
            if looking:
                looking.cancel()
            if window:
                self.window(-1)
            self.went()                  # before what it still asked for, which may take minutes
            if jobs:
                await asyncio.wait(jobs)
            writer.close()

    async def look_at_card(self):
        """Neither the card nor the PC can tell when its memory changes, so while a window is open they are asked."""
        while True:
            await asyncio.gather(self.manager.card.look(), self.manager.look_at_pc())
            self.manager.changed()
            await asyncio.sleep(3)

    async def answer(self, wish, writer):
        reply = {"reply": wish.get("id")}
        try:
            reply["value"] = await self.do(wish)
        except Problem as problem:
            reply["error"] = problem.text
            reply["value"] = {"shown": getattr(problem, "shown", False)}
            if problem.detail:
                reply["detail"] = problem.detail
        except Exception as error:
            self.manager.inner.append(where(error))
            reply["error"] = f"Something went wrong in Kite ({where(error)})."
        if not writer.is_closing():
            writer.write(json.dumps(reply, ensure_ascii=False).encode() + b"\n")
        self.manager.changed()

    async def do(self, wish):
        manager, what = self.manager, wish.get("do")
        model = manager.model(str(wish["model"])) if wish.get("model") else None
        if what in ("load", "measure", "compare", "set", "remove", "engine", "makers") and not model:
            raise Problem("Which model?", 400)
        if what == "state":
            await manager.scan()
            await manager.card.look()
            return manager.state()
        if what == "load":
            if wish.get("free"):
                unit = [free for _, _, free in manager.kite.neighbours if free]
                for command in unit:
                    await manager._free(command)
            # With its own settings, unless others are named. It may be on the card with an app's.
            chosen = wish.get("chosen") or None
            one = await manager.ready(model, chosen, by_user=True, anyway=bool(wish.get("anyway")), own=not chosen)
            return {"title": model.title, "name": model.name, "took": round(one.took, 1), "card": gb(one.on_card)}
        if what == "unload":
            gone = await manager.unload(model)
            return {"titles": [one.model.title for one in gone], "freed": gb(sum(one.on_card for one in gone)) if gone else ""}
        if what == "set":
            return await manager.set(model, str(wish.get("key")), str(wish.get("value")))
        if what == "makers":
            return await manager.makers_values(model)
        if what == "measure":
            return {"speed": round(await manager.measure(model), 1)}
        if what == "compare":
            return {"speeds": {title: round(speed, 1) for title, speed in (await manager.compare(model)).items()}}
        if what == "look":
            return await manager.look(str(wish.get("text", ""))[:400])
        if what == "get":
            one = await manager.get(str(wish.get("repo", "")), wish.get("size"), wish.get("file"))
            return {"id": one.id, "name": one.name, "title": one.title, "file": one.file}
        if what == "engine":
            await manager.get_engine(model)
            return None
        if what in ("pause", "resume", "cancel"):
            one = manager.desk.all.get(wish.get("getting"))
            if one:
                if what == "resume":
                    manager.desk.start(one)
                else:
                    await getattr(manager.desk, what)(one)
            return None
        if what == "remove":
            await manager.remove(model)
            return {"title": model.title, "freed": gb(model.bytes)}
        if what == "undo":
            return manager.undo_remove(wish.get("removed"))
        if what == "change":
            manager.change(str(wish.get("key")), wish.get("value"))
            if str(wish.get("key")).startswith("folder"):
                await manager.scan()
            return None
        if what == "dismiss":
            manager.troubles.pop(wish.get("trouble"), None)
            if wish.get("note"):
                manager.hide_note(str(wish["note"]))
            return None
        if what == "newer":
            return await manager.look_for_newer(str(wish.get("engine") or ""))
        if what == "newer_kite":
            return await manager.look_for_newer_kite()
        if what == "update_kite":
            return await manager.get_newer_kite()
        if what == "update":
            return await manager.get_newer(str(wish.get("engine") or ""))
        if what == "previous":
            return manager.previous_engine(str(wish.get("engine") or ""))
        if what == "reload":
            await manager.reload_addons()
            return manager.report
        raise Problem("This Kite doesn't know that. Is the window newer than the service? Restart it: systemctl --user restart kite", 400)
