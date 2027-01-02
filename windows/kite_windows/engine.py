"""Engines on Windows: getting or building them, and running one."""

import asyncio
import collections
import os
import re
import secrets
import shutil
import socket
import subprocess
import tarfile
import threading
import time
import uuid
import zipfile
from pathlib import Path

from kite import engines, hub
from kite.addons import Git, Release
from kite.common import Problem

from . import api

RUNTIME = ("msvcp140.dll", "vcruntime140.dll", "vcruntime140_1.dll")      # Microsoft's, which not every PC has


def wrap(command, read=(), write=(), card=False, network=False, tmp=True, env=None, chdir=None):
    """The command as it is on this PC. On Linux an engine sees its files under
    other names; here those names are turned back into the real ones."""
    pairs = [path if isinstance(path, tuple) else (path, path) for path in (*read, *write)]

    def real(word):
        plain = str(word).replace("\\", "/")
        for outside, inside in pairs:
            inside = str(inside).replace("\\", "/")
            if plain == inside or plain.startswith(inside + "/"):
                return str(Path(outside, *filter(None, plain[len(inside):].split("/"))))
        return str(word)
    return [real(word) for word in command]


# -------------------------------------------------------------- where they come from

_cuda = ""


def nvidia(*words):
    """What NVIDIA's tool says; nothing on a PC without its driver."""
    try:
        return subprocess.run(["nvidia-smi", *words], capture_output=True, text=True, errors="replace", timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def cuda():
    """13 for cards since 2018 with a driver to match, 12 for the others."""
    global _cuda
    if not _cuda:
        card, driver = re.search(r"\d+\.\d+", nvidia("--query-gpu=compute_cap", "--format=csv,noheader")), re.search(r"CUDA[^:|]*Version\s*:\s*(\d+)", nvidia())
        _cuda = "12" if card and float(card[0]) < 7.5 or driver and int(driver[1]) < 13 else "13"
    return _cuda


def windows_file(pattern):
    """llama-*-bin-ubuntu-cuda-13*-x64.tar.gz is llama-*-bin-win-cuda-13*-x64.zip here, and Strata has names of its own."""
    if "-linux-x86_64" in pattern:
        pattern = pattern.replace("-linux-x86_64", "-windows-x86_64")
        return re.sub(r"cuda13", f"cuda{cuda()}", pattern) if "-cuda" in pattern else pattern.replace(".tar.gz", ".zip")
    if "-bin-ubuntu-" not in pattern:
        return pattern
    pattern = pattern.replace("-bin-ubuntu-", "-bin-win-").replace(".tar.gz", ".zip").replace("cudart-llama-*-bin", "cudart-llama-bin")
    return re.sub(r"cuda-13", f"cuda-{cuda()}", pattern)


def again(guard, folder):
    """Takes the add-ons that changed off the list of those that are left out. Kite looks at the time
    of the last change for that, and Windows gives the time when the file was made in its place."""
    try:
        since, before = guard.stat(), guard.read_text().split("\n")
        names = [name for name in before if (file := folder / f"{name}.py").exists() and api.changed(file) <= since.st_mtime_ns]
    except FileNotFoundError:       # gone in this moment, and Kite sees that by itself
        return
    if names != before:
        guard.write_text("\n".join(names))
        os.utime(guard, ns=(since.st_atime_ns, since.st_mtime_ns))


def for_windows(load):
    """The add-ons name Linux' files and programs. This turns them into Windows'."""
    def loaded(paths, guard=None, without=()):
        if guard and guard.exists():
            again(guard, paths.own_addons)
        kite, report = load(paths, guard, without)
        # Pictures, music and speech are only for Linux so far: nobody has tried their engines here.
        kite.media_models.clear()
        kite.engines[:] = [engine for engine in kite.engines if not engine.makes]
        for engine in kite.engines:
            source = engine.source
            if isinstance(source, Release):
                source.files = [windows_file(pattern) for pattern in source.files]
            source.program = source.program.replace("python/bin/python3", "python/python")      # a Python of its own
            if sizes := {"strata": ("690 MB", "1.0 GB"), "strata-qwen4": ("770 MB", "1.3 GB")}.get(engine.key):
                engine.size = sizes[cuda() != "13"]
            if not source.program.lower().endswith(".exe"):
                source.program += ".exe"
        return kite, report
    return loaded


class Zips:
    """In the place of tarfile: Windows' versions come as zip files, mostly without a folder at the top."""

    def open(path):
        return tarfile.open(path) if str(path).endswith(".gz") else Zips.Zip(path)

    class Zip:
        def __init__(self, path):
            self.zip = zipfile.ZipFile(path)

        def __enter__(self):
            return self

        def __exit__(self, *_):
            self.zip.close()

        def extractall(self, folder, filter=None):
            # It leaves out .. and drive letters by itself. In .out Kite looks for folders.
            self.zip.extractall(Path(folder) / "all" if Path(folder).name == ".out" else folder)


def unpack(archive, folder):
    with Zips.open(archive) as pack:
        pack.extractall(folder, filter="data")


def add_runtime(folder):
    """Microsoft's runtime beside the program, on a PC that doesn't have it. Qt's comes with a copy."""
    system = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32"
    try:
        import PySide6
        ours = Path(PySide6.__file__).parent
    except ImportError:
        return
    for name in RUNTIME:
        if not (system / name).exists() and not (folder / name).exists() and (ours / name).exists():
            shutil.copy2(ours / name, folder / name)


def with_runtime(download):
    def downloaded(paths, source, version, work, stop, tell):
        kinds = download(paths, source, version, work, stop, tell)
        add_runtime(work)
        return kinds
    return downloaded


# ------------------------------------------------------------------ building one

def studio():
    """Microsoft's compiler, wherever it was put."""
    finder = Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Microsoft Visual Studio/Installer/vswhere.exe"
    try:
        found = subprocess.run([finder, "-latest", "-products", "*", "-requires", "Microsoft.VisualStudio.Component.VC.Tools.x86.x64", "-property", "installationPath", "-utf8"],
                               capture_output=True, text=True, encoding="utf-8", timeout=20).stdout.strip().splitlines()
    except (OSError, subprocess.SubprocessError):
        return None
    folder = Path(found[0]) if found else None
    return folder if folder and (folder / "VC/Auxiliary/Build/vcvars64.bat").exists() else None


def toolkit():
    """The newest CUDA here. Looked for on the disk: a program that was running
    while it was installed doesn't hear of it in any other way."""
    home = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "NVIDIA GPU Computing Toolkit/CUDA"
    found = [folder for folder in home.glob("v*") if (folder / "bin/nvcc.exe").exists()]
    return max(found, key=lambda folder: [int(part) for part in re.findall(r"\d+", folder.name)], default=None)


def _tool(name, folder, inside):
    """One that comes with Microsoft's compiler, or one of the user's own."""
    place = folder / "Common7/IDE/CommonExtensions/Microsoft/CMake" / inside / name
    return str(place) if place.exists() else shutil.which(name)


def missing_tools(source):
    if not isinstance(source, Git):
        return []
    folder = studio()
    lacking = [] if folder and _tool("cmake.exe", folder, "CMake/bin") and _tool("ninja.exe", folder, "Ninja") else ["compiler"]
    return lacking + ([] if toolkit() else ["cuda"])


def check_tools(source):
    if not isinstance(source, Git):
        return
    get = {"compiler": 'winget install Microsoft.VisualStudio.2022.BuildTools --override "--passive --add Microsoft.VisualStudio.Workload.VCTools --includeRecommended"',
           "cuda": "winget install Nvidia.CUDA"}
    if lacking := engines.missing_tools(source):
        raise Problem("Its engine is made on this PC, and that needs " + " and ".join({"compiler": "Microsoft's C++ Build Tools", "cuda": "NVIDIA's CUDA Toolkit"}[one] for one in lacking)
                      + " first. To get them, run this in a terminal, then try again:\n" + "\n".join(get[one] for one in lacking))


def _surroundings(folder):
    """What Microsoft's own command prompt for its compiler sets."""
    batch = folder / "VC/Auxiliary/Build/vcvars64.bat"
    said = subprocess.run(f'cmd.exe /d /s /c "chcp 65001 >nul & call "{batch}" >nul & set"', capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120).stdout
    found = dict(line.split("=", 1) for line in said.splitlines() if "=" in line[1:])
    if not any(name.lower() == "vctoolsinstalldir" for name in found):
        raise Problem("Microsoft's C++ Build Tools are here, but don't start. Repair them in the Visual Studio Installer.", detail=said[-2000:])
    return found


def progress(line):
    """How far the building is, in percent, from a line such as [12/345]."""
    found = re.match(r"\[(\d+)/(\d+)\]", line)
    return int(found[1]) * 100 // max(1, int(found[2])) if found else None


async def build(source, work, stop, tell):
    check_tools(source)
    if not re.fullmatch(r"[0-9a-f]{40}", source.commit):
        raise Problem("The add-on must name one exact version, as 40 characters.")
    place = re.fullmatch(r"https://github\.com/([\w.-]+/[\w.-]+?)(?:\.git)?/?", source.url)
    if not place:
        raise Problem("On Windows, Kite can only build engines whose code is on GitHub.")
    hub.room_for(work, 5 << 30)
    code, made, fetched = work / ".code", work / ".build", work / engines.FETCHED
    lines = collections.deque(maxlen=200)
    tell("building", 0, 100)
    if not fetched.exists():
        await asyncio.to_thread(_fetch, place[1], source.commit, work, code, stop)
        fetched.touch()
    folder, card = studio(), toolkit()
    around = await asyncio.to_thread(_surroundings, folder)
    cmake, ninja = _tool("cmake.exe", folder, "CMake/bin"), _tool("ninja.exe", folder, "Ninja")
    generation = re.search(r"(\d+)\.(\d+)", await asyncio.to_thread(nvidia, "--query-gpu=compute_cap", "--format=csv,noheader"))
    generation = generation[1] + generation[2] if generation else "all-major"

    async def run(*command):
        """When nothing else wants the processor. What it starts ends with it."""
        job = api.Job()
        program = await asyncio.create_subprocess_exec(*map(str, command), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=around, limit=1 << 20,
                                                       creationflags=subprocess.CREATE_NO_WINDOW | subprocess.IDLE_PRIORITY_CLASS)
        job.add(program.pid)

        async def watch():
            while not stop.is_set():
                await asyncio.sleep(0.3)
            job.close()

        watching = asyncio.create_task(watch())
        try:
            async for line in program.stdout:
                lines.append(text := line.decode(errors="replace").rstrip())
                if (percent := progress(text)) is not None:
                    tell("building", percent, 100)
            await program.wait()
        finally:
            watching.cancel()
            job.close()
        if stop.is_set():
            raise hub.Stopped
        return program.returncode

    options = ["-DCMAKE_BUILD_TYPE=Release", f"-DCMAKE_MAKE_PROGRAM={ninja}", "-DCMAKE_C_COMPILER=cl", "-DCMAKE_CXX_COMPILER=cl", f"-DCMAKE_CUDA_COMPILER={(card / 'bin/nvcc.exe').as_posix()}",
               "-DCMAKE_CUDA_FLAGS=-allow-unsupported-compiler", "-DGGML_CUDA=ON", "-DGGML_CUDA_GRAPHS=ON", f"-DCMAKE_CUDA_ARCHITECTURES={generation}", "-DGGML_OPENMP=OFF",
               "-DLLAMA_BUILD_SERVER=ON", "-DLLAMA_BUILD_TESTS=OFF", "-DLLAMA_BUILD_EXAMPLES=OFF", "-DLLAMA_BUILD_APP=OFF", "-DLLAMA_BUILD_UI=OFF", "-DLLAMA_USE_PREBUILT_UI=OFF",
               "-DLLAMA_OPENSSL=OFF", *source.options]
    target = source.program.removesuffix(".exe")
    if await run(cmake, "-G", "Ninja", "-S", code, "-B", made, *options) or await run(cmake, "--build", made, "--target", target, "-j", max(2, (os.cpu_count() or 4) * 3 // 4)):
        raise Problem("Its engine couldn't be built: the compiler stopped with an error.", detail="\n".join(lines))
    for file in (made / "bin").iterdir():
        if file.suffix.lower() in (".exe", ".dll"):
            shutil.move(file, work / file.name)
    for name in ("cudart64_*.dll", "cublas64_*.dll", "cublasLt64_*.dll"):        # so the next CUDA update can't break it
        for file in [*(card / "bin").glob(name), *(card / "bin/x64").glob(name)]:
            await asyncio.to_thread(shutil.copy2, file, work / file.name)
    add_runtime(work)
    kinds = engines._kinds((code / "src/llama-arch.cpp").read_text(errors="replace")) if (code / "src/llama-arch.cpp").exists() else []
    shutil.rmtree(made, ignore_errors=True)
    shutil.rmtree(code, ignore_errors=True)
    fetched.unlink()
    return kinds


def _fetch(repo, commit, work, code, stop):
    archive = hub.fetch(f"https://codeload.github.com/{repo}/zip/{commit}", work / ".code.zip", 0, "", stop, lambda what, done: None)
    shutil.rmtree(code, ignore_errors=True)
    try:
        with zipfile.ZipFile(archive) as pack:
            if pack.comment.decode(errors="replace") != commit:       # GitHub writes the version there
                raise Problem("GitHub sent another version of its source code than the add-on asks for.")
            pack.extractall(work / ".all")
    except zipfile.BadZipFile:
        raise Problem("Its engine's source code arrived damaged. Try again.") from None
    archive.unlink()
    next((work / ".all").iterdir()).rename(code)
    shutil.rmtree(work / ".all", ignore_errors=True)


# ------------------------------------------------------------------- running one

def free_port():
    with socket.socket() as test:
        test.bind(("127.0.0.1", 0))
        return test.getsockname()[1]


engines._wait_for = lambda pid: None       # Windows has one process where Linux has a sandbox around it


class Running(engines.Running):
    port, all = 0, None              # all: an engine may be more than one program, as Strata's server starts another

    def line(self):
        """Its command line on this PC. Only programs of this PC reach the port,
        and it answers only those that know the key."""
        line, read = self.command()
        words = wrap(line, read=read)
        if "--host" in words and not self.engine.command:
            at = words.index("--host")
            words[at + 1:at + 2] = ["127.0.0.1", "--port", str(self.port)]
        return [word.replace("/run/kite/e.sock", f"127.0.0.1:{self.port}") for word in words]

    async def start(self, running, on_end, limit=900):
        self.folder = running / f"{self.number}-{uuid.uuid4().hex[:8]}"
        self.folder.mkdir()
        self.port, key = free_port(), secrets.token_urlsafe(24)
        self.socket.write_text(f"{self.port} {key}")
        around = {name: value for name, value in os.environ.items() if not name.upper().startswith(("KITE", "XDG", "LLAMA_"))}
        out, write_out = os.pipe()
        self.all = api.Job()
        try:
            self.process = await asyncio.create_subprocess_exec(*self.line(), stdin=subprocess.DEVNULL, stdout=write_out, stderr=write_out,
                                                                env={**around, "TEMP": str(self.folder), "TMP": str(self.folder), "LLAMA_API_KEY": key, "GGML_NO_BACKTRACE": "1", "CUDA_CACHE_DISABLE": "1"})
        except OSError as error:
            os.close(out)
            self.all.close()
            self.state = "gone"
            self.gone.set()
            shutil.rmtree(self.folder, ignore_errors=True)
            raise Problem(f"The model's program couldn't be started ({error.strerror}).") from None
        finally:
            os.close(write_out)
        self.inside = self.process.pid
        self.all.add(self.inside)
        threading.Thread(target=self._listen, args=(out,), daemon=True).start()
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
        self.took = time.monotonic() - self.started
        self.state, self.last_used = "ready", time.monotonic()
        self.output.clear()
        self.ready.set()

    def _listen(self, out):
        """Why a model doesn't load is worth keeping. Once it is ready its output
        could quote a chat, so from then on it is thrown away unread."""
        rest = b""
        with open(out, "rb", buffering=0) as file:
            while data := file.read(1 << 16):
                if self.state == "ready":
                    rest = b""
                    continue
                *whole, rest = (rest + data).split(b"\n")
                self.output.extend(line.decode(errors="replace").rstrip("\r") for line in whole)
        if rest and self.state != "ready":
            self.output.append(rest.decode(errors="replace"))
        if self.ready.is_set():
            self.output.clear()

    async def get(self, path):
        # Windows takes two seconds to say that nobody listens there. And it may be another program that does.
        if api.listener(self.port) != self.inside:
            raise ConnectionRefusedError
        return await super().get(path)

    async def stop(self):
        """Gone when this returns, together with the chat it had in memory."""
        if self.state != "gone":
            self.state = "leaving"
        if self.quiet:
            self.quiet.cancel()
        if self.ending and self.process.returncode is None:   # before that, start() sees to it
            try:
                self.process.kill()
            except OSError:                                    # it is ending just now
                pass
        await self.gone.wait()

    async def _end(self, on_end):
        await self.process.wait()
        await asyncio.to_thread(self.all.end)      # whatever it had started
        await super()._end(on_end)

    def pids(self):
        return self.all.pids() | {self.inside} if self.all else {self.inside}
