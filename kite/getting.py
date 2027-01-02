"""Getting a model: its files and, at the same time, the engine it needs."""

import asyncio
import re
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

from . import engines, fits, hub, memory
from .addons import Git, chat_size
from .common import Problem, gb, read_json, where, write_json


class Getting:
    def __init__(self, facts):
        self.id = facts.get("id") or uuid.uuid4().hex[:8]
        self.name, self.title, self.items = facts["name"], facts["title"], facts["items"]
        self.engine, self.file = facts.get("engine"), ""   # its engine's key, when that has to come too
        self.paused, self.error, self.detail = facts.get("paused", False), "", ""
        self.stop, self.task = threading.Event(), None
        self.done, self.what, self.marks = 0, "getting", []
        self.step, self.step_done, self.step_total, self.step_marks, self.runs_on = "", 0, 0, [], ""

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
        if self.step == "building" and len(self.step_marks) > 1:
            (then, had), (now, has) = self.step_marks[0], self.step_marks[-1]
            if has > had and now - then > 10:
                times.append((100 - has) * (now - then) / (has - had))
        return round(max(times)) if times else None

    def rate(self):
        if len(self.marks) < 2 or self.marks[-1][0] <= self.marks[0][0]:
            return 0
        return (self.marks[-1][1] - self.marks[0][1]) / (self.marks[-1][0] - self.marks[0][0])

    def show(self):
        return {"id": self.id, "name": self.name, "title": self.title, "file": self.file, "paused": self.paused, "error": self.error, "detail": self.detail,
                "done": self.done, "total": self.total, "what": self.what, "rate": round(self.rate()), "left": self.left(),
                "engine": {"step": self.step, "done": self.step_done, "total": self.step_total, "title": self.runs_on} if self.step else None}


class Desk:
    """All that is being fetched. What isn't finished goes on after a restart."""

    def __init__(self, manager):
        self.manager, self.all, self.under_way = manager, {}, set()
        for facts in read_json(manager.paths.downloads, []):
            try:
                one = Getting(facts)
                if all(re.fullmatch(r"[\w .+()-]+\.(?:gguf|safetensors|json)", item["name"]) and re.fullmatch(r"[\w.-]+/[\w.-]+", item["repo"]) for item in one.items):
                    self._keep(one)
            except (KeyError, TypeError):
                continue

    def save(self):
        write_json(self.manager.paths.downloads, [one.facts() for one in self.all.values()])

    def resume_all(self):
        for one in self.all.values():
            if not one.paused:
                self.start(one)

    def _keep(self, one):
        one.file = str(self.place(one.items[0])) if one.items else ""
        self.all[one.id] = one

    def add(self, name, title, items, engine):
        if engine:       # better said now than after an hour of downloading
            engines.check_tools(self.manager.engine_by_key(engine).source)
        self.manager.undo_removes({self.place(item) for item in items})
        which = [(item["repo"], item["path"]) for item in items]
        for one in self.all.values():
            if [(item["repo"], item["path"]) for item in one.items] == which and (items or one.engine == engine):
                if not self._busy(one):          # its maker may have changed the file since
                    one.items, one.engine = items, engine
                self.start(one)
                return one
        hub.room_for(self.manager.paths.models, sum(item["size"] for item in items if not self.place(item).exists()))
        one = Getting({"name": name, "title": title, "items": items, "engine": engine})
        self._keep(one)
        self.start(one)
        return one

    @staticmethod
    def _busy(one):
        return one.task is not None and not one.task.done()

    def start(self, one):
        if self._busy(one):
            if one.stop.is_set():                # it is still ending; then it begins again
                one.paused = False
                one.task.add_done_callback(lambda _: None if one.paused or self.all.get(one.id) is not one else self.start(one))
            return
        one.paused, one.error, one.detail, one.stop, one.marks, one.step, one.step_marks = False, "", "", threading.Event(), [], "", []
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
        self.all.pop(one.id, None)
        await self.pause(one)
        for item in one.items:
            path = self.place(item)
            if path not in self.places():
                path.with_name(path.name + ".part").unlink(missing_ok=True)
        await self.manager.scan()        # what did arrive stays only when a model is whole
        self.manager.sweep(self.place(item) for item in one.items)
        self.manager.tidy()
        if one.engine and not any(other.engine == one.engine for other in self.all.values()) and not self._making(one.engine):
            engine = next((other for other in self.manager.kite.engines if other.key == one.engine), None)   # its add-on may be gone
            await asyncio.to_thread(engines.forget, self.manager.paths, one.engine, engine and engine.source)
        self.save()
        self.manager.changed()

    def _making(self, key):
        return any(isinstance(mark, tuple) and mark[0] == key for mark in self.under_way)

    def place(self, item):
        return (self.manager.paths.media if item.get("media") else self.manager.paths.models) / item["repo"] / item["name"]

    def places(self):
        return {self.place(item) for one in self.all.values() for item in one.items}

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
            # Looked at first: at no moment is there neither the download nor the model.
            await self.manager.scan()
            if self.all.pop(one.id, None):       # not when it was cancelled just now
                self._arrived(one)
                if one.engine:
                    self.manager.spawn(self._change_over())
        self.save()
        self.manager.changed()

    async def _change_over(self):
        try:
            await self.manager.engine_here()
        except Problem:
            pass                                 # the window says so by itself

    def _arrived(self, one):
        """Its real name comes from the file, so it is only known now."""
        model = next((model for model in self.manager.library.models if str(model.path) == one.file or not one.items and one.name in (model.name, *model.also)), None)
        self.manager.troubles.pop(one.file, None)
        if model or not one.items:
            self.manager.notify(f"{one.title} is ready", f"Apps can use it with the name {model.name if model else one.name}.")
        else:
            reason = next((text for file, text in self.manager.library.troubles if file == one.file), "It isn't a model Kite can run.")
            self.manager.troubles[one.file] = {"model": "", "title": f"{one.title} can't be used", "text": f"{reason} The file is {one.file}", "actions": []}
            self.manager.notify(f"{one.title} can't be used", reason)

    async def _files(self, one):
        before = 0
        for item in one.items:
            path = self.place(item)
            while path in self.under_way:        # two sizes may share a file, such as the part for pictures
                if one.stop.is_set():
                    raise hub.Stopped
                await asyncio.sleep(0.3)
            if not (path.exists() and path.stat().st_size == item["size"]):
                self.under_way.add(path)
                try:
                    await asyncio.to_thread(hub.fetch, hub.link(item["repo"], item["commit"], item["path"]), path, item["size"], item["sha256"], one.stop,
                                            lambda what, done, before=before: self._heard(one, what, before + done))
                finally:
                    self.under_way.discard(path)
            before += item["size"]
            self._heard(one, "getting", before)
        one.what = "here"

    def _heard(self, one, what, done):
        one.what, one.done = what, done
        now = time.monotonic()
        one.marks = [mark for mark in one.marks if now - mark[0] < 15 and mark[1] <= done] + [(now, done)]
        self.manager.changed_from_thread()

    async def _engine(self, one):
        one.runs_on = self.manager.engine_by_key(one.engine).title

        def tell(step, done, total):
            now = time.monotonic()
            if step != one.step:
                one.step, one.step_marks = step, []
            if not one.step_marks or done != one.step_marks[-1][1]:
                one.step_marks = [mark for mark in one.step_marks if now - mark[0] < 240] + [(now, done)]
            one.step_done, one.step_total = done, total
            self.manager.changed_from_thread()

        tries = 0
        while True:
            try:
                await self.engine(one.engine, tell, one.stop)
                break
            except hub.Offline:      # as patient as the files are
                tries += 1
                if tries > 60:
                    raise
                tell("waiting", 0, 1)
                if await asyncio.to_thread(one.stop.wait, min(30, 2 ** min(tries, 5))):
                    raise hub.Stopped from None
        one.step = "here"

    async def engine(self, key, tell, stop, version=""):
        """Two models may need the same engine at the same moment; it is made once."""
        engine = self.manager.engine_by_key(key)
        version = version or self.manager.engine_version(key)
        if engines.installed(self.manager.paths, engine, version):
            return
        mark = (key, version)
        while mark in self.under_way:
            maker = next((one for one in self.all.values() if one.engine == key and one.stop is not stop and one.step in ("engine", "building")), None)
            if maker:
                tell(maker.step, maker.step_done, maker.step_total)
            if stop.is_set():
                raise hub.Stopped
            await asyncio.sleep(0.3)
            if engines.installed(self.manager.paths, engine, version):
                return
        alone = not self._making(key)
        self.under_way.add(mark)                 # before anything that waits
        try:
            if alone and isinstance(engine.source, Git):     # what an older add-on wanted
                await asyncio.to_thread(engines.forget, self.manager.paths, key, but=version)
            await engines.install(self.manager.paths, engine, stop, tell, version)
        finally:
            self.under_way.discard(mark)


# ------------------------------------------------------ what a link leads to

def item(repo, commit, file):
    return {"repo": repo, "commit": commit, "path": file["path"], "name": file["path"].rsplit("/", 1)[-1], "size": file["size"], "sha256": file["sha256"]}


def about(repo, path, bytes_, weights):
    """What exactly a size is, for those who know the names. What a name says is rough: a Q2_K_XL has some 3.6 bits for each weight."""
    return {"quant": hub.quant(path), "from": repo, "bits_each": round(bytes_ * 8 / weights, 1) if weights else 0}


def note_for(size, room=None):
    bits = size["bits"]
    good = "The original, in full" if bits > 8 else "Practically the original" if bits > 6 else "Very close to the original" if bits > 4 else "Close to the original" if bits == 4 else "Noticeably weaker answers"
    return good + ("" if room is None or hub.in_memory(size) * 1.03 + (1600 << 20) <= room else ". Partly in normal memory, so slower")


FORMS = r"(?:-(?:gguf|nvfp4|m?xfp\d|fp\d+|int\d|bf16|awq|gptq|mlx|\d+bit))*"   # the same model in another form


def leads_to(one, repo, plain):
    """Whether a link or a name means this suggestion, and not only something like it."""
    if plain in (one.name, re.sub(r"[^a-z0-9.]+", "-", one.title.lower())) or repo == one.repo:
        return True
    return not (repo or "").lower().endswith("gguf") and any(re.fullmatch(re.escape(stem) + FORMS, plain) for stem in one.stems)


def judged(kite, kind, meta, sizes, pc):
    """How each of these sizes, (bytes, table), fits this PC."""
    model = fits.like(kind, meta)
    aside = SimpleNamespace(memories=kite.memories, wrong={})      # an add-on that needs the file itself has made no mistake

    def chat(tokens):
        known = chat_size(aside, model, {}, tokens)
        return memory.chat(meta, tokens) if known is None else known
    try:
        return [fits.judge(meta, bytes_, table, pc, chat) for bytes_, table in sizes]
    except Exception:                            # an odd file; it can still be fetched
        return [None] * len(sizes)


def media_look(one, pc, size=None):
    """A model for pictures or music, with its exact files looked up: in the form look() gives."""
    wanted = {}
    for each in one.sizes:
        for place, _ in each.files.values():
            repo, path = "/".join(place.split("/")[:2]), "/".join(place.split("/")[2:])
            wanted.setdefault(repo, {})[path] = None
    with ThreadPoolExecutor(6) as several:
        known = dict(zip(wanted, several.map(lambda repo: hub.exactly(repo, wanted[repo]), wanted)))
    sizes = []
    for each in one.sizes:
        items = []
        for place, _ in each.files.values():
            repo, path = "/".join(place.split("/")[:2]), "/".join(place.split("/")[2:])
            items.append({**item(repo, known[repo][0], known[repo][1][path]), "media": True})
        sizes.append({"title": each.title, "note": each.note, "file": items[0]["path"], "bytes": sum(part["size"] for part in items), "items": items, "fit": fits.judge_ways(each.ways, pc), **about(items[0]["repo"], items[0]["path"], 0, 0), "quant": each.label})
    best = media_best(one, pc)
    if size is not None:
        best = size
    return {"title": one.title, "by": one.by, "repo": one.name, "kind": one.kind, "missing": "", "best": best, "mixture": "", "sizes": sizes, "name": one.name, "warning": one.terms, "makes": one.makes, "licence": one.licence, "address": one.address}


def media_best(one, pc):
    """The best size that runs here; they go from the best to the smallest. Else the smallest, which comes closest."""
    fit = [fits.judge_ways(each.ways, pc) if each.advise else None for each in one.sizes]
    for level in ("fits", "tight", "slow"):
        if (at := next((i for i, each in enumerate(fit) if each and each["level"] == level), None)) is not None:
            return at
    return len(one.sizes) - 1


def advised_media(models, pc):
    """The name of the one to get on this PC: the best of those that fit, else of those that run at all."""
    fit = {one.name: [fits.judge_ways(each.ways, pc) for each in one.sizes] for one in models if one.advise}
    for level in ("fits", "tight", "slow"):
        if ours := [one for one in models if one.advise and any(each and each["level"] == level for each in fit[one.name])]:
            return max(ours, key=lambda one: one.rank).name
    return ""


def look(text, kite, pc):
    """What the user may mean. `kite` is what the add-ons brought, and `pc` a fits.PC. Runs in a thread; needs the internet."""
    suggestions, room = kite.suggestions, pc.card or 8 << 30
    repo, wanted = hub.parse(text)
    every = bool(repo) and text.strip().endswith(":all")     # all that its maker has, also of a suggestion
    if every:
        wanted = None
    file = wanted.rsplit("/", 1)[-1].lower() if (wanted or "").lower().endswith(".gguf") else ""
    plain = re.sub(r"[^a-z0-9.]+", "-", (repo.split("/")[1] if repo else text).lower()).strip("-")
    for one in kite.media_models:
        name, _, size = text.strip().lower().partition(":")
        labels = [each.label.lower() for each in one.sizes]
        if re.sub(r"[^a-z0-9.]+", "-", name).strip("-") in (one.name, re.sub(r"[^a-z0-9.]+", "-", one.title.lower())) and (not size or size in labels):
            return media_look(one, pc, labels.index(size) if size else None)
    for one in suggestions if not every else ():
        if leads_to(one, repo, plain) and (not file or any(place.lower().endswith(file) for _, place, *_ in one.sizes)):
            found = suggested(one, kite, pc)
            if wanted and (file or ":" in text.split("/")[-1] or re.search(r"/tree/[^/]+/[^/]", text)):    # some have a folder for each size
                at = next((i for i, size in enumerate(found["sizes"]) if wanted.lower().rsplit("/", 1)[-1] in size["file"].lower()), None)
                if at is None and repo == one.repo:
                    break                        # its maker may have more sizes than are suggested
                found |= {"missing": wanted} if at is None else {"best": at}
            return found
    if not repo:
        if len(text.strip()) < 2:
            raise Problem("Paste a link from Hugging Face, or type a model's name.", 400)
        results = hub.search(text.strip())
        if not results:
            raise Problem(f"Hugging Face has nothing called “{text.strip()[:60]}” that llama.cpp can run.", 404)
        return {"list": results}
    found = hub.files(repo)
    if not found["sizes"] or found["gated"]:
        # The model itself, or one behind a sign-in. Someone may have made GGUF files of it.
        others = [hub.files(other) for other in hub.quantised(repo)[:3]]
        found = next((other for other in others if other["sizes"] and not other["gated"]), None)
        if not found:
            raise Problem("There is no version of this model here that llama.cpp can run. It needs GGUF files.", 404)
    sizes, missing = found["sizes"], ""
    if wanted:
        low = wanted.lower()
        exact = [size for size in sizes if size["label"].lower() == low or any(part["path"].lower() == low or part["path"].lower().startswith(low + "/") for part in size["files"])]
        if not exact and (file or not re.search(r"/(?:blob|resolve|tree|raw)/", text)):    # a link to a README is no size
            missing = wanted
        sizes = exact or sizes
    meta = {}
    if found["kind"]:
        with ThreadPoolExecutor(1) as side:
            asked = side.submit(hub.facts_of, found)
            hub.look_for_tables(found)
        meta = asked.result()
    fit = judged(kite, found["kind"], meta, [(size["bytes"], size.get("table", 0)) for size in sizes], pc)
    choice = fits.best(fit, [size["bytes"] for size in sizes])
    if choice is None:
        choice = sizes.index(hub.best(sizes, room))
    needed = {one.adapter for one in suggestions if one.repo == found["repo"]}
    pictures = [file for file in found.get("adapters", []) if file["path"] in needed] + found["pictures"][:1]
    return {"title": hub.nice_name(found["repo"]), "missing": missing, "by": found["repo"].split("/")[0], "repo": found["repo"], "kind": found["kind"], "warning": next((one.warning for one in suggestions if one.repo == found["repo"]), ""), "best": choice, "mixture": fits.mixture(meta),
            "sizes": [{"title": size["label"], "bits": size["bits"], "note": note_for(size, None if fit[i] else room), "fit": fit[i], "file": size["files"][0]["path"], "bytes": size["bytes"],
                       **about(found["repo"], size["files"][0]["path"], size["bytes"], found.get("weights", 0)),
                       "base": found.get("base", ""), "items": [item(found["repo"], found["commit"], file) for file in size["files"] + pictures]} for i, size in enumerate(sizes)]}


def fitting(sizes, room):
    """The first of a suggestion's sizes that runs all on the card. One that
    doesn't is several times slower, and far more while the PC is busy."""
    return next((i for i, bytes_ in enumerate(sizes) if bytes_ + (700 << 20) <= room), len(sizes) - 1)


def advised(one, kite, pc, sizes=None):
    """How each of a suggestion's sizes fits this PC, and which is best here. `sizes`: (bytes, table) of those that are still there."""
    sizes = sizes or [(bytes_, table) for (_, _, bytes_, _), table in zip(one.sizes, one.tables)]
    fit = judged(kite, one.kind, fits.facts_of(one.kind, one.facts), sizes, pc) if one.facts else [None] * len(sizes)
    best = fits.best(fit, [bytes_ for bytes_, _ in sizes])
    if best is None:
        best = 0 if one.spread or not pc.card else fitting([bytes_ for bytes_, _ in sizes], pc.card)
    return fit, best


def suggested(one, kite, pc):
    """The same for one of the add-ons' suggestions, with its exact files looked up."""
    known = {}

    def find(place):
        parts = place.split("/")
        repo, path = (one.repo, place) if len(parts) == 1 else ("/".join(parts[:2]), "/".join(parts[2:]))
        if repo not in known:
            known[repo] = hub.files(repo)
        found = known[repo]
        for files in [size["files"] for size in found["sizes"]] + [[file] for file in found["pictures"] + found.get("adapters", [])]:
            if files[0]["path"] == path:         # a large model comes in several, and is nothing without all of them
                return [item(repo, found["commit"], file) for file in files]
        raise Problem(f"{path} isn't on Hugging Face any more.", 404)

    def those(places):
        """Without the ones that aren't there any more; the others are still good."""
        nonlocal gone
        there = []
        for place in places:
            try:
                there += find(place)
            except Problem as problem:
                if problem.status != 404:
                    raise
                gone = problem
        return there

    sizes, there, gone = [], [], None
    for i, (title, place, _, note) in enumerate(one.sizes):
        if not (main := those([place])):
            continue
        items = main + (find(one.adapter) if one.adapter else []) + those(one.extra)
        repo, file, bytes_ = main[0]["repo"], main[0]["name"], sum(part["size"] for part in main)
        there.append((bytes_, one.tables[i]))
        sizes.append({"title": title, "note": note, "file": file, "bytes": bytes_, "base": known[repo].get("base", ""), "items": items, **about(repo, file, bytes_, known[repo].get("weights", 0))})
    if not sizes:
        raise gone
    fit, best = advised(one, kite, pc, there)
    for size, its in zip(sizes, fit):
        size["fit"] = its
    return {"title": one.title, "by": one.by, "repo": one.repo, "kind": one.kind, "missing": "", "best": best, "mixture": fits.mixture(fits.facts_of(one.kind, one.facts)), "sizes": sizes, "name": one.name, "warning": one.warning}


def summary(found):
    """For the window and the command line, without the parts they don't need."""
    if "list" in found:
        return found
    return {**{key: value for key, value in found.items() if key != "sizes"},
            "sizes": [{key: size.get(key) for key in ("title", "note", "file", "bytes", "quant", "from", "bits_each", "fit")} | {"text": gb(sum(item["size"] for item in size["items"])), "all": sum(item["size"] for item in size["items"]), "pictures": sum(item["size"] for item in size["items"] if "mmproj" in item["name"].lower()), "main": i in few(found)} for i, size in enumerate(found["sizes"])]}


def few(found):
    """Of twenty sizes, the three worth reading about: the best one for this
    card, one clearly larger and one clearly smaller."""
    sizes, best = [size["bytes"] for size in found["sizes"]], found["best"]
    if len(sizes) <= 4:
        return set(range(len(sizes)))
    larger = [i for i, size in enumerate(sizes) if size > sizes[best] * 1.2 and found["sizes"][i].get("bits", 0) <= 8]
    smaller = [i for i, size in enumerate(sizes) if size < sizes[best] * 0.67]
    return {best, *([max(larger)] if larger else []), *([min(smaller)] if smaller else [])}   # the list goes from large to small
