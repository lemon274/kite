"""Getting a model: its files and, at the same time, the engine it needs."""

import asyncio
import re
import threading
import time
import uuid

from . import engines, hub
from .common import Problem, gb, read_json, where, write_json


class Getting:
    def __init__(self, facts):
        self.id = facts.get("id") or uuid.uuid4().hex[:8]
        self.name, self.title, self.items = facts["name"], facts["title"], facts["items"]
        self.engine = facts.get("engine")          # its key, when it has to come too
        self.paused, self.error, self.detail = facts.get("paused", False), "", ""
        self.stop, self.task = threading.Event(), None
        self.done, self.what, self.marks = 0, "getting", []
        self.step, self.step_done, self.step_total, self.step_began = "", 0, 0, 0.0

    def facts(self):
        return {"id": self.id, "name": self.name, "title": self.title, "items": self.items, "engine": self.engine, "paused": self.paused}

    @property
    def total(self):
        return sum(item["size"] for item in self.items)

    def left(self):
        """Seconds, for the slower of the two; nothing while it can't be known."""
        times = []
        if len(self.marks) > 1 and self.done < self.total:
            (then, had), (now, has) = self.marks[0], self.marks[-1]
            if has > had:
                times.append((self.total - self.done) * (now - then) / (has - had))
        if self.step == "building" and self.step_done > 2:
            spent = time.monotonic() - self.step_began
            times.append(spent * (100 - self.step_done) / self.step_done)
        return round(max(times)) if times else None

    def rate(self):
        if len(self.marks) < 2 or self.marks[-1][0] <= self.marks[0][0]:
            return 0
        return (self.marks[-1][1] - self.marks[0][1]) / (self.marks[-1][0] - self.marks[0][0])

    def show(self):
        return {"id": self.id, "name": self.name, "title": self.title, "paused": self.paused, "error": self.error, "detail": self.detail,
                "done": self.done, "total": self.total, "what": self.what, "rate": round(self.rate()), "left": self.left(),
                "engine": {"step": self.step, "done": self.step_done, "total": self.step_total} if self.step else None}


class Desk:
    """All that is being fetched. What isn't finished goes on after a restart."""

    def __init__(self, manager):
        self.manager, self.all, self.installs = manager, {}, {}
        for facts in read_json(manager.paths.downloads, []):
            try:
                one = Getting(facts)
                if all(re.fullmatch(r"[\w .+()-]+\.gguf", item["name"]) and re.fullmatch(r"[\w.-]+/[\w.-]+", item["repo"]) for item in one.items):
                    self.all[one.id] = one
            except (KeyError, TypeError):
                continue

    def save(self):
        write_json(self.manager.paths.downloads, [one.facts() for one in self.all.values()])

    def resume_all(self):
        for one in self.all.values():
            if not one.paused:
                self.start(one)

    def add(self, name, title, items, engine):
        for one in self.all.values():
            if [item["path"] for item in one.items] == [item["path"] for item in items] and (items or one.engine == engine):
                self.start(one)
                return one
        hub.room_for(self.manager.paths.models, sum(item["size"] for item in items))
        one = Getting({"name": name, "title": title, "items": items, "engine": engine})
        self.all[one.id] = one
        self.save()
        self.start(one)
        return one

    def start(self, one):
        if one.task and not one.task.done():
            return
        one.paused, one.error, one.detail, one.stop, one.marks = False, "", "", threading.Event(), []
        one.task = asyncio.create_task(self._run(one))
        self.save()

    async def pause(self, one):
        one.paused = True
        one.stop.set()
        if one.task:
            await asyncio.wait([one.task])
        self.save()
        self.manager.changed()

    async def cancel(self, one):
        await self.pause(one)
        for item in one.items:
            path = self.place(item)
            path.with_name(path.name + ".part").unlink(missing_ok=True)
        self.manager.tidy()
        self.all.pop(one.id, None)
        self.save()
        self.manager.changed()

    def place(self, item):
        return self.manager.paths.models / item["repo"] / item["name"]

    async def _run(self, one):
        both = [asyncio.create_task(self._files(one))]
        if one.engine:
            both.append(asyncio.create_task(self._engine(one)))
        results = await asyncio.gather(*both, return_exceptions=True)
        failed = next((result for result in results if isinstance(result, Exception) and not isinstance(result, hub.Stopped)), None)
        if failed:
            one.error, one.detail = (failed.text, failed.detail) if isinstance(failed, Problem) else (f"Something went wrong in Kite ({where(failed)}).", "")
            self.manager.notify(f"{one.title} couldn't be set up", one.error)
        elif not any(isinstance(result, BaseException) for result in results):
            self.all.pop(one.id, None)
            await self.manager.scan()
            self.manager.notify(f"{one.title} is ready", f"Apps can use it with the name {one.name}.")
        self.save()
        self.manager.changed()

    async def _files(self, one):
        before = 0
        for item in one.items:
            path = self.place(item)
            if not (path.exists() and path.stat().st_size == item["size"]):
                await asyncio.to_thread(hub.fetch, hub.link(item["repo"], item["commit"], item["path"]), path, item["size"], item["sha256"], one.stop,
                                        lambda what, done, before=before: self._heard(one, what, before + done))
            before += item["size"]
            self._heard(one, "getting", before)
        one.what = "here"

    def _heard(self, one, what, done):
        one.what, one.done = what, done
        now = time.monotonic()
        one.marks = [mark for mark in one.marks if now - mark[0] < 15 and mark[1] <= done] + [(now, done)]
        self.manager.changed_from_thread()

    async def _engine(self, one):
        def tell(step, done, total):
            if step != one.step:
                one.step, one.step_began = step, time.monotonic()
            one.step_done, one.step_total = done, total
            self.manager.changed_from_thread()

        await self.engine(one.engine, tell, one.stop)
        one.step = "here"

    async def engine(self, key, tell, stop, version=""):
        """Two models may need the same engine at the same moment; it is made once."""
        engine = self.manager.engine_by_key(key)
        version = version or self.manager.engine_version(key)
        if engines.installed(self.manager.paths, engine, version):
            return
        mark = (key, version)
        while mark in self.installs:
            await self.installs[mark].wait()
            if engines.installed(self.manager.paths, engine, version):
                return
        self.installs[mark] = asyncio.Event()
        try:
            await engines.install(self.manager.paths, engine, stop, tell, version)
        finally:
            self.installs.pop(mark).set()


# ------------------------------------------------------ what a link leads to

def item(repo, commit, file):
    return {"repo": repo, "commit": commit, "path": file["path"], "name": file["path"].rsplit("/", 1)[-1], "size": file["size"], "sha256": file["sha256"]}


def note_for(size, room):
    good = "nearly as good as the original" if size["bits"] >= 6 else "good" if size["bits"] >= 4 else "noticeably weaker answers"
    return f"{good[0].upper()}{good[1:]}" + ("" if size["bytes"] * 1.03 + (1600 << 20) <= room else ". Partly in normal memory, so slower")


def look(text, suggestions, room):
    """What the user may mean. Runs in a thread; needs the internet."""
    repo, wanted = hub.parse(text)
    plain = re.sub(r"[^a-z0-9.]+", "-", (repo.split("/")[1] if repo else text).lower()).strip("-")
    for one in suggestions:
        if plain in (one.name, re.sub(r"[^a-z0-9.]+", "-", one.title.lower())) or repo == one.repo or (any(plain.startswith(stem) for stem in one.stems) and not (repo or "").lower().endswith("gguf")):
            return suggested(one)
    if not repo:
        if len(text.strip()) < 2:
            raise Problem("Paste a link from Hugging Face, or type a model's name.", 400)
        results = hub.search(text.strip())
        if not results:
            raise Problem(f"Hugging Face has nothing called “{text.strip()[:60]}” that llama.cpp can run.", 404)
        return {"list": results}
    found = hub.files(repo)
    if not found["sizes"]:
        others = hub.quantised(repo)
        if not others:
            raise Problem("There is no version of this model that llama.cpp can run. It needs GGUF files.", 404)
        found = hub.files(others[0])
        if not found["sizes"]:
            raise Problem("There is no version of this model that llama.cpp can run. It needs GGUF files.", 404)
    sizes = found["sizes"]
    if wanted:
        low = wanted.lower()
        sizes = [size for size in sizes if size["label"].lower() == low or any(file["path"].lower() == low for file in size["files"])] or sizes
    choice = hub.best(sizes, room)
    pictures = found["pictures"][:1]
    return {"title": hub.nice_name(found["repo"]), "by": found["repo"].split("/")[0], "repo": found["repo"], "kind": found["kind"], "best": sizes.index(choice),
            "sizes": [{"title": size["label"], "note": note_for(size, room), "file": size["files"][0]["path"], "bytes": size["bytes"],
                       "items": [item(found["repo"], found["commit"], file) for file in size["files"] + pictures]} for size in sizes]}


def suggested(one):
    """The same for one of the add-ons' suggestions, with its exact files looked up."""
    known = {}

    def find(place):
        parts = place.split("/")
        repo, path = (one.repo, place) if len(parts) == 1 else ("/".join(parts[:2]), "/".join(parts[2:]))
        if repo not in known:
            known[repo] = hub.files(repo)
        found = known[repo]
        for file in [file for size in found["sizes"] for file in size["files"]] + found["pictures"]:
            if file["path"] == path:
                return item(repo, found["commit"], file)
        raise Problem(f"{path} isn't on Hugging Face any more.", 404)

    sizes = []
    for title, place, bytes_, note in one.sizes:
        items = [find(place)] + [find(extra) for extra in one.extra]
        sizes.append({"title": title, "note": note, "file": place.split("/")[-1], "bytes": items[0]["size"], "items": items})
    return {"title": one.title, "by": one.by, "repo": one.repo, "kind": one.kind, "best": 0, "sizes": sizes, "name": one.name}


def summary(found):
    """For the window and the command line, without the parts they don't need."""
    if "list" in found:
        return found
    return {**{key: value for key, value in found.items() if key != "sizes"},
            "sizes": [{key: size[key] for key in ("title", "note", "file", "bytes")} | {"text": gb(sum(item["size"] for item in size["items"]))} for size in found["sizes"]]}
