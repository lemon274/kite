"""Engines: the programs that really run the models. This gets them (or builds
them), starts them locked in, and makes sure they are gone when they should be."""

import asyncio
import collections
import fnmatch
import glob
import json
import os
import re
import shlex
import shutil
import signal
import stat
import subprocess
import tarfile
import threading
import time
import uuid
import zipfile
from pathlib import Path

from . import hub, sandbox
from .addons import Git, Release, Written
from .common import FULL, Problem, read_json, where, write_json

CUDA = Path("/opt/cuda")
CUDA_FILES = ("libcudart.so.*", "libcublas.so.*", "libcublasLt.so.*")
ALWAYS = {  # nothing of a chat on the disk, no tools, no web page, no other files
    "--offline": True, "--no-ui": True, "--no-slots": True, "--no-agent": True, "--no-ui-mcp-proxy": True, "--cors-origins": "localhost",
    "--log-colors": "off", "-lv": 1, "--jinja": True, "--reasoning": "auto", "--no-context-shift": True, "--flash-attn": "on",
    "--parallel": 1, "--fit": "on", "--fit-target": 512, "--cache-ram": 2048}


# ----------------------------------------------------------- having an engine

class Installed:
    """An engine that is ready on this PC."""

    def __init__(self, folder, facts):
        self.folder, self.version, self.program = Path(folder), facts["version"], facts["program"]
        self.kinds, self.known = set(facts.get("kinds", [])), set(facts.get("flags", []))


def version_of(source, chosen=""):
    return source.commit[:10] if isinstance(source, Git) else chosen or source.tag


_seen = {}


def installed(paths, engine, chosen=""):
    folder = paths.engines / f"{engine.key}-{version_of(engine.source, chosen)}"
    try:
        mark = (folder / "kite.json").stat().st_mtime_ns
    except OSError:
        return None
    if _seen.get(folder, (0,))[0] != mark:
        facts = read_json(folder / "kite.json", {})
        _seen[folder] = (mark, Installed(folder, facts) if facts.get("program") else None)
    return _seen[folder][1]


def missing_tools(source):
    if not isinstance(source, Git):
        return []
    needed = {"git": "git", "cmake": "cmake", "make": "make", "g++": "gcc", str(CUDA / "bin/nvcc"): "cuda"}
    return [package for program, package in needed.items() if not shutil.which(program)]


def check_tools(source):
    if lacking := missing_tools(source):
        raise Problem(f"Its engine is made on this PC, and that needs a few programs first: sudo pacman -S {' '.join(lacking)}")


async def install(paths, engine, stop, tell, chosen=""):
    """Gets an engine. `tell(step, done, total)`: "engine" for a download, "building" in percent."""
    version = version_of(engine.source, chosen)
    final, work = paths.engines / f"{engine.key}-{version}", _work(paths, engine, version)
    # A build that was interrupted goes on where it was, but only once: what
    # is there may be the reason it failed.
    again = isinstance(engine.source, Git) and (work / FETCHED).exists()
    if not again:
        shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True, exist_ok=True)
    keep = False
    try:
        if isinstance(engine.source, Git):
            kinds = await _build(engine.source, work, stop, tell)
        elif isinstance(engine.source, Release):
            kinds = await asyncio.to_thread(_download, paths, engine.source, version, work, stop, tell)
        else:
            raise Problem("This add-on doesn't say where its engine comes from.")
        program = next((file for file in work.rglob(engine.source.program) if file.is_file()), None)
        if not program:
            raise Problem(f"There is no program called {engine.source.program} in it.")
        if engine.makes:
            await _starts(work, program.relative_to(work))
        facts = {"version": version, "program": str(program.relative_to(work)), "kinds": kinds, "flags": await _flags(work, program.relative_to(work)) if engine.llama else []}
        write_json(work / "kite.json", facts)
        shutil.rmtree(final, ignore_errors=True)
        work.rename(final)
        return Installed(final, facts)
    except (hub.Stopped, asyncio.CancelledError):   # cancelled: Kite itself is ending
        keep = isinstance(engine.source, Git)
        raise
    except Problem:
        keep = isinstance(engine.source, Git) and not again
        raise
    except OSError as error:
        raise Problem("The disk is full." if error.errno == 28 else f"The engine couldn't be stored ({error.strerror}).") from None
    finally:
        if not keep:
            shutil.rmtree(work, ignore_errors=True)


FETCHED = ".fetched"   # its code is all there


def _work(paths, engine, version):
    return paths.engines / f".{engine.key}-{version}.new"


def forget(paths, key, source=None, but=""):
    """What is left of an engine nobody waits for any more: half-made ones, but
    not the version `but`, and half a download of `source`. Another engine's key
    may begin the same way, so the rest of the name has to be a version."""
    for folder in paths.engines.glob(f".{glob.escape(key)}-*.new"):
        version = folder.name[len(key) + 2:-4]
        if version != but and re.fullmatch(r"[0-9a-f]{10}", version):
            shutil.rmtree(folder, ignore_errors=True)
    for pattern in source.files if isinstance(source, Release) else ():
        for part in paths.engines.glob(pattern + ".part"):
            part.unlink(missing_ok=True)


def _surroundings(program):
    inside = Path("/engine") / program
    return {"LD_LIBRARY_PATH": f"{inside.parent}:/engine", "CUDA_CACHE_DISABLE": "1"}


async def _flags(folder, program):
    """The options this version knows. It also shows that the program runs at all."""
    run = await asyncio.create_subprocess_exec(
        *sandbox.wrap([Path("/engine") / program, "--help"], read=[(folder, "/engine")], card=True, env=_surroundings(program)),
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    text, _ = await run.communicate()
    found = sorted(set(re.findall(r"(?<![\w-])--?[a-z][a-z0-9-]*", text.decode(errors="replace"))))
    if run.returncode or "--model" not in found:
        raise Problem("The engine was made, but it doesn't start on this PC.", detail=text.decode(errors="replace")[-2000:])
    return found


async def _starts(folder, program):
    """Whether it runs at all: a library it can't find would only show when a model loads."""
    run = await asyncio.create_subprocess_exec(
        *sandbox.wrap([Path("/engine") / program, "--help"], read=[(folder, "/engine")], card=True, env=_surroundings(program)),
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    text, _ = await run.communicate()
    if run.returncode:
        raise Problem("The engine is here, but it doesn't start on this PC.", detail=text.decode(errors="replace")[-2000:])


def _kinds(text):
    return sorted(set(re.findall(r'\{\s*LLM_ARCH_\w+,\s*"([^"]+)"\s*\}', text)) - {"(unknown)"})


def _unpack(archive, folder):
    if str(archive).endswith(".zip"):
        return _unzip(archive, folder)
    with tarfile.open(archive) as tar:
        tar.extractall(folder, filter="data")


def _unzip(archive, folder):
    """Python's own way forgets which files are programs, and makes a text file of each link."""
    links = []
    with zipfile.ZipFile(archive) as file:
        for one in file.infolist():
            mode = one.external_attr >> 16
            if stat.S_ISLNK(mode):
                links.append((folder / one.filename, file.read(one).decode()))
                continue
            path = Path(file.extract(one, folder))       # it leaves out .. and a / at the start by itself
            if not one.is_dir():
                path.chmod(0o755 if mode & 0o100 else 0o644)
    for place, target in links:          # last, so nothing is written through one
        if "/" in target or ".." in place.relative_to(folder).parts or not (place.parent / target).exists() and target not in {link.name for link, _ in links}:
            raise Problem("There is a link in this engine that leads somewhere else, so Kite doesn't use it.")
        place.unlink(missing_ok=True)
        place.symlink_to(target)


def _libraries(archive, folder):
    """Only the libraries out of a package for Python, which is a zip file too."""
    with zipfile.ZipFile(archive) as file:
        for one in file.infolist():
            name = one.filename.rsplit("/", 1)[-1]
            if re.fullmatch(r"lib[\w+-]+\.so[.\d]*", name):
                with file.open(one) as here, open(folder / name, "wb") as there:
                    shutil.copyfileobj(here, there, 1 << 20)


def _download(paths, source, version, work, stop, tell):
    release = hub.get_json(f"https://api.github.com/repos/{source.repo}/releases/tags/{version}")
    wanted = []
    for pattern in source.files:
        asset = next((one for one in release.get("assets", []) if fnmatch.fnmatch(one["name"], pattern)), None)
        if not asset or not str(asset.get("digest", "")).startswith("sha256:"):
            raise Problem(f"{source.repo} {version} has no version for this PC.")
        wanted.append(asset)
    total, before = sum(one["size"] for one in wanted) + sum(count for _, count, _ in source.beside), 0
    for one in wanted:
        archive = hub.fetch(one["browser_download_url"], paths.engines / one["name"], one["size"], one["digest"][7:], stop,
                            lambda what, done, before=before: tell("engine", before + done, total))
        _unpack(archive, work if source.whole else work / ".out")
        archive.unlink()
        before += one["size"]
    for address, count, digest in source.beside:
        archive = hub.fetch(address, paths.engines / address.rsplit("/", 1)[-1], count, digest, stop, lambda what, done, before=before: tell("engine", before + done, total))
        _libraries(archive, work)
        archive.unlink()
        before += count
    if source.whole:
        return []
    for top in (work / ".out").iterdir():       # llama-b…/ and cudart-…/lib/
        for file in top.rglob("*"):
            if not file.is_dir() and not (work / file.name).is_symlink() and not (work / file.name).exists():
                file.rename(work / file.name)
    shutil.rmtree(work / ".out")
    try:
        with hub.urllib.request.urlopen(f"https://raw.githubusercontent.com/{source.repo}/{version}/src/llama-arch.cpp", timeout=20) as answer:
            return _kinds(answer.read(4 << 20).decode())
    except OSError:
        return []


async def _build(source, work, stop, tell):
    check_tools(source)
    if not re.fullmatch(r"[0-9a-f]{40}", source.commit):
        raise Problem("The add-on must name one exact version, as 40 characters.")
    hub.room_for(work, 5 << 30)
    code, build = work / ".code", work / ".build"
    code.mkdir(exist_ok=True)
    build.mkdir(exist_ok=True)
    lines = collections.deque(maxlen=200)

    async def run(command, **more):
        """At the lowest priority, and outside Kite's own limits."""
        locked = sandbox.wrap(command, **more)
        scope = ["systemd-run", "--user", "--scope", "--quiet", "--collect", "-p", "CPUWeight=idle", "--"] if shutil.which("systemd-run") and not os.environ.get("KITE_ROOT") else []
        program = await asyncio.create_subprocess_exec(*scope, *sandbox.nice(locked), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, limit=1 << 20)

        async def watch():
            while not stop.is_set():
                await asyncio.sleep(0.3)
            program.kill()

        watching = asyncio.create_task(watch())
        try:
            async for line in program.stdout:
                text = line.decode(errors="replace").rstrip()
                lines.append(text)
                if found := re.match(r"\[\s*(\d+)%\]", text):
                    tell("building", int(found[1]), 100)
            await program.wait()
        finally:
            watching.cancel()
        if stop.is_set():
            raise hub.Stopped
        return program.returncode

    tell("building", 0, 100)
    fetched = work / FETCHED
    script = 'git init -q . && git fetch -q --depth 1 "$1" "$2" && git -c advice.detachedHead=false checkout -q FETCH_HEAD && test "$(git rev-parse HEAD)" = "$2"'
    if not fetched.exists() and await run(["/bin/sh", "-c", script, "sh", source.url, source.commit], write=[(code, "/code")], network=True, chdir="/code", env={"GIT_CONFIG_NOSYSTEM": "1", "GIT_TERMINAL_PROMPT": "0"}):
        text = "\n".join(lines)
        if re.search(r"resolve host|connect|timed out|early EOF|RPC failed|reset by peer", text, re.IGNORECASE):
            raise hub.Offline()
        raise Problem("Its engine's source code couldn't be fetched.", detail=text)
    fetched.touch()
    card = await asyncio.to_thread(subprocess.run, ["nvidia-smi", "--query-gpu=compute_cap", "--format=csv,noheader"], capture_output=True, text=True)
    generation = card.stdout.strip().splitlines()[0].replace(".", "") if card.returncode == 0 and card.stdout.strip() else "all-major"
    options = ["-DCMAKE_BUILD_TYPE=Release", "-DGGML_CUDA=ON", "-DGGML_CUDA_GRAPHS=ON", f"-DCMAKE_CUDA_ARCHITECTURES={generation}", "-DLLAMA_BUILD_SERVER=ON", "-DLLAMA_BUILD_TESTS=OFF",
               "-DLLAMA_BUILD_EXAMPLES=OFF", "-DLLAMA_BUILD_APP=OFF", "-DLLAMA_BUILD_UI=OFF", "-DLLAMA_USE_PREBUILT_UI=OFF", "-DLLAMA_OPENSSL=OFF",
               "-DCMAKE_INSTALL_RPATH=$ORIGIN", "-DCMAKE_BUILD_RPATH_USE_ORIGIN=ON",
               # The linker's own list of folders is in /etc, which isn't shown to it.
               f"-DCMAKE_EXE_LINKER_FLAGS=-Wl,-rpath-link,{CUDA}/lib64", *source.options]
    inside = {"read": [(code, "/code"), CUDA], "write": [(build, "/build")], "env": {"PATH": f"{CUDA}/bin:/usr/bin", "NVCC_CCBIN": "/usr/bin/g++", "CUDACXX": str(CUDA / "bin/nvcc")}}
    if await run(["cmake", "-S", "/code", "-B", "/build", *options], **inside) \
            or await run(["cmake", "--build", "/build", "--target", source.program, "-j", str(max(2, (os.cpu_count() or 4) * 3 // 4))], **inside):
        raise Problem("Its engine couldn't be built: the compiler stopped with an error.", detail="\n".join(lines))
    for file in (build / "bin").iterdir():
        if file.is_symlink() or file.is_file():
            shutil.move(file, work / file.name)
    for pattern in CUDA_FILES:       # so the next CUDA update can't break it
        for name in glob.glob(str(CUDA / "lib64" / pattern)):
            if re.fullmatch(r".*\.so\.\d+", name):
                await asyncio.to_thread(subprocess.run, ["cp", "-L", "--reflink=auto", name, str(work / Path(name).name)], check=True)
    kinds = _kinds((code / "src/llama-arch.cpp").read_text(errors="replace")) if (code / "src/llama-arch.cpp").exists() else []
    shutil.rmtree(build)
    shutil.rmtree(code)
    fetched.unlink()
    return kinds


# ---------------------------------------------------------- running an engine

NO_ROOM = "The graphics card is too full for it."
REASONS = [  # what llama.cpp says when a model doesn't load, and what it means
    (r"unknown model architecture|unsupported model architecture|unknown projector type", "This model is newer than this version of llama.cpp. Update llama.cpp in Settings."),
    (r"not within the file bounds|invalid magic|failed to read (?:magic|key-value|tensor)|wrong number of tensors|missing tensor", "The model's file is damaged or incomplete. Remove it and get it again."),
    (r"CUDA error: out of memory|cudaMalloc failed|unable to allocate CUDA|failed to allocate compute|failed to create context|failed to initialize the context|out of memory", NO_ROOM),
    (r"failed to allocate buffer|cannot allocate memory", "There isn't enough normal memory for it."),
    (r"chat template parsing error", "The model's own chat template has an error, so llama.cpp refuses it."),
    (r"failed to load multimodal model", "Its picture part doesn't fit this version of llama.cpp. Switch Pictures off, or update llama.cpp in Settings."),
    (r"invalid argument|error while handling argument", "This version of llama.cpp doesn't know one of the settings."),
]


class Running:
    """One model on the card."""

    def __init__(self, number, model, engine, build, flags, chosen, need):
        self.number, self.model, self.engine, self.build, self.flags, self.chosen, self.need = number, model, engine, build, flags, chosen, need
        self.state, self.ready, self.busy, self.asked_by_user = "starting", asyncio.Event(), 0, False
        self.started = self.last_used = time.monotonic()
        self.process = self.folder = self.failure = self.ending = None
        self.inside = 0              # the first process in the sandbox, as this PC numbers it
        self.on_card, self.took = 0, 0.0
        self.work = self.room = 0    # of the card: what it needs while it makes something, and what there was for it when it began
        self.gone, self.quiet = asyncio.Event(), None
        self.output = collections.deque(maxlen=400)
        self.words = 0               # written since it was loaded
        self.measuring = self.wish = self.given_up = False   # wish: it is to leave
        self.loads, self.had = set(), set()
        self.stopped = float("-inf")  # when an app last had it stop in the middle of its work
        self.texts = {}              # files it wants beside its socket

    def command(self):
        """llama-server's command line, and the files it must be shown."""
        flags, read = {**ALWAYS, **self.flags}, [(self.build.folder, "/engine")] + [(file, f"/model/{file.name}") for file in self.model.files]
        line = [f"/engine/{self.build.program}"]
        if self.engine.command:
            files = {role: f"/model/{file.name}" for role, file in self.model.roles.items()} if self.model.makes else f"/model/{self.model.files[0].name}"
            for i, word in enumerate(self.engine.command(files, "/run/kite/e.sock", self.flags)):
                if isinstance(word, Written):
                    self.texts[word.name] = word.text
                    word = f"/run/kite/{word.name}"
                if isinstance(word, Path):      # a file of the add-on's own
                    read.append((word, f"/more/{i}/{word.name}"))
                    word = f"/more/{i}/{word.name}"
                line.append(str(word))
            return line, read
        line += ["-m", f"/model/{self.model.files[0].name}", "--host", "/run/kite/e.sock", "--alias", self.model.name]
        for i, (name, value) in enumerate(flags.items()):
            if value is True:
                line.append(name)
            elif isinstance(value, Path):       # an extra file, such as the part for pictures
                read.append((value, f"/more/{i}/{value.name}"))
                line += [name, f"/more/{i}/{value.name}"]
            elif value is not None and value is not False:
                line += [name, str(value)]
        return line, read

    @property
    def socket(self):
        return self.folder / "e.sock"

    async def start(self, running, on_end, limit=900):
        self.folder = running / f"{self.number}-{uuid.uuid4().hex[:8]}"
        self.folder.mkdir(mode=0o700)
        line, read = self.command()
        for name, text in self.texts.items():
            (self.folder / name).write_text(text)
        out, write_out = os.pipe()
        about, write_about = os.pipe()
        try:
            wrapped = sandbox.wrap(line, read=read, write=[(self.folder, "/run/kite")], card=not self.model.makes or self.need["total"] > 0, env={**_surroundings(self.build.program), **self.engine.env})
            wrapped[1:1] = ["--info-fd", str(write_about)]
            # On the main thread, always: the sandbox ends with the thread that started it.
            self.process = await asyncio.create_subprocess_exec(*wrapped, stdin=subprocess.DEVNULL, stdout=write_out, stderr=write_out, pass_fds=[write_about],
                                                                preexec_fn=_first_to_go)
        except OSError as error:
            os.close(out)
            os.close(about)
            self.state = "gone"
            self.gone.set()
            shutil.rmtree(self.folder, ignore_errors=True)
            raise Problem(f"The model's program couldn't be started ({error.strerror}).") from None
        finally:
            os.close(write_out)
            os.close(write_about)
        loop = asyncio.get_running_loop()
        os.set_blocking(out, False)
        loop.add_reader(out, self._read, out, loop)
        self.inside = await asyncio.to_thread(_child, about)
        self.ending = asyncio.create_task(self._end(on_end))
        if self.state != "starting":     # it was stopped while it was being started
            await self.stop()
            raise self.why()
        try:
            await asyncio.wait_for(self._until_ready(), limit)
        except asyncio.TimeoutError:
            await self.stop()
            raise Problem(f"It still wasn't ready after {limit // 60} minutes, so Kite stopped it.") from None
        if self.state != "starting":     # stopped just as it said that it is ready
            raise self.why()
        # From here on its output could quote a chat. It goes from the pipe to
        # nowhere inside Linux, and never into this program.
        loop.remove_reader(out)
        self.output.clear()
        threading.Thread(target=_drain, args=(out,), daemon=True).start()
        self.took = time.monotonic() - self.started
        self.state, self.last_used = "ready", time.monotonic()
        self.ready.set()

    def _read(self, out, loop):
        try:
            data = os.read(out, 1 << 16)
        except BlockingIOError:
            return
        except OSError:
            data = b""
        if data:
            self.output.extend(data.decode(errors="replace").splitlines())
        else:
            loop.remove_reader(out)
            os.close(out)

    async def _until_ready(self):
        while True:
            if self.gone.is_set() or self.state != "starting":
                raise self.why()
            try:
                if await self.get(self.engine.ready) is not None:
                    if self.engine.warm and await self.get(*self.engine.warm) is None:
                        await asyncio.wait_for(self.gone.wait(), 20)       # it ended over that
                        raise self.why()
                    return
            except (OSError, asyncio.IncompleteReadError, asyncio.TimeoutError, ValueError):
                pass
            await asyncio.sleep(0.15)

    async def get(self, path, body=None):
        """Asks the engine itself; nothing until it is ready. With a body, it has it do something made up."""
        reader, writer = await asyncio.wait_for(asyncio.open_unix_connection(str(self.socket)), 5)
        try:
            raw = b"" if body is None else json.dumps(body).encode()
            about = f"Content-Type: application/json\r\nContent-Length: {len(raw)}\r\n" if raw else ""
            writer.write(f"{'POST' if raw else 'GET'} {path} HTTP/1.1\r\nHost: {'localhost' if self.engine.makes else 'kite'}\r\n{about}Connection: close\r\n\r\n".encode() + raw)
            data = await asyncio.wait_for(reader.read(-1), 600 if raw else 10)
            if raw:
                return {} if data else None
        finally:
            writer.close()
        first, _, body = data.partition(b"\r\n\r\n")
        return json.loads(body) if b" 200 " in first.split(b"\r\n")[0] else None

    def why(self):
        text = "\n".join(self.output)
        for pattern, reason in REASONS:
            if re.search(pattern, text, re.IGNORECASE):
                return Problem(reason if self.engine.llama else reason.replace("llama.cpp", self.engine.title), detail=text[-3000:], code=FULL if reason is NO_ROOM else "")
        if self.state == "leaving":
            return Problem("It was stopped before it was ready.")
        return Problem("Its program stopped while it was loading.", detail=text[-3000:])

    async def _end(self, on_end):
        code = await self.process.wait()
        if self.inside:       # everything in the sandbox, not only its outer shell
            await asyncio.to_thread(_wait_for, self.inside)
        left, self.state = self.state, "gone"
        self.gone.set()
        shutil.rmtree(self.folder, ignore_errors=True)
        on_end(self, left, code)

    async def stop(self):
        """Gone when this returns, together with the chat it had in memory."""
        if self.state != "gone":
            self.state = "leaving"
        if self.quiet:
            self.quiet.cancel()
        if self.ending and self.process.returncode is None:   # before that, start() sees to it
            if self.inside:
                try:
                    os.kill(self.inside, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            self.process.kill()
        await self.gone.wait()

    def pids(self):
        """Everything it runs, for finding it in the card's own list."""
        found, look = set(), [self.inside]
        while look:
            pid = look.pop()
            found.add(pid)
            for thread in Path(f"/proc/{pid}/task").glob("*/children"):      # Linux keeps them for each thread that started one
                try:
                    look += [int(child) for child in thread.read_text().split()]
                except OSError:
                    pass
        return found

    def line_to_show(self):
        return shlex.join(self.command()[0])


def _first_to_go():
    """When normal memory runs out, Linux ends the model and not the desktop."""
    try:
        with open("/proc/self/oom_score_adj", "w") as file:
            file.write("800")
    except OSError:
        pass


def _child(about):
    with os.fdopen(about, "rb") as file:
        try:
            return int(json.loads(file.read())["child-pid"])
        except (ValueError, KeyError):
            return 0


def _wait_for(pid):
    try:
        handle = os.pidfd_open(pid)
    except OSError:
        return
    try:
        import select
        select.select([handle], [], [], 30)
    finally:
        os.close(handle)


def _drain(out):
    try:
        os.set_blocking(out, True)
        with open(os.devnull, "wb") as nowhere:
            while os.splice(out, nowhere.fileno(), 1 << 20):
                pass
    except OSError as error:
        where(error)
    finally:
        os.close(out)
