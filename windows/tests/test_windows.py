"""What Windows does in its own way."""

import asyncio
import io
import json
import os
import socket
import subprocess
import tarfile
import tempfile
import time
import unittest
import zipfile
from pathlib import Path

from world import GB, World

from kite import addons, engines, hub, network
from kite.common import Paths, Problem
from kite_windows import Keyed, api, connect, engine, firewall, graphics, python, service, words
from kite_windows.__main__ import Pipe

SOURCE = Path(__file__).resolve().parent.parent.parent


class Pieces(unittest.TestCase):
    def test_names_inside_become_places_on_this_pc(self):
        read = [(Path(r"C:\K\engines\llama-b1"), "/engine"), (Path(r"D:\m\X 1B.gguf"), "/model/X 1B.gguf"), (Path(r"D:\m\p.gguf"), "/more/3/p.gguf")]
        line = [Path("/engine") / "llama-server.exe", "-m", "/model/X 1B.gguf", "--mmproj", "/more/3/p.gguf", "--host", "/run/kite/e.sock", "/engineer", "--cors-origins", "localhost"]
        self.assertEqual(engine.wrap(line, read=read), [r"C:\K\engines\llama-b1\llama-server.exe", "-m", r"D:\m\X 1B.gguf", "--mmproj", r"D:\m\p.gguf", "--host", "/run/kite/e.sock", "/engineer", "--cors-origins", "localhost"])

    def test_windows_files(self):
        engine._cuda = "13"
        self.addCleanup(setattr, engine, "_cuda", "")
        self.assertEqual(engine.windows_file("llama-*-bin-ubuntu-cuda-13*-x64.tar.gz"), "llama-*-bin-win-cuda-13*-x64.zip")
        self.assertEqual(engine.windows_file("cudart-llama-*-bin-ubuntu-cuda-13*-x64.tar.gz"), "cudart-llama-bin-win-cuda-13*-x64.zip")
        self.assertEqual(engine.windows_file("own-tool.zip"), "own-tool.zip")
        self.assertEqual(engine.windows_file("strata-control-*-linux-x86_64.tar.gz"), "strata-control-*-windows-x86_64.zip")
        self.assertEqual(engine.windows_file("strata-nemochonk-*-linux-x86_64-cuda-cuda13.tar.gz"), "strata-nemochonk-*-windows-x86_64-cuda-cuda13.tar.gz")
        engine._cuda = "12"
        self.assertEqual(engine.windows_file("llama-*-bin-ubuntu-cuda-13*-x64.tar.gz"), "llama-*-bin-win-cuda-12*-x64.zip")
        self.assertEqual(engine.windows_file("strata-nemochonk-*-linux-x86_64-cuda-cuda13.tar.gz"), "strata-nemochonk-*-windows-x86_64-cuda-cuda12.tar.gz")

    def test_kites_own_addons(self):
        kite, report = addons.load(Paths())
        self.assertEqual([row["error"] for row in report], [""] * len(report))
        self.assertEqual({one.key: one.source.program for one in kite.engines}, {"dory": "llama-server.exe", "llama": "llama-server.exe", "strata": "python/python.exe", "strata-qwen4": "python/python.exe"})
        self.assertGreater(addons.free_memory(), 1 << 28)

    def test_when_a_file_changed(self):
        with tempfile.TemporaryDirectory() as folder:
            for i in range(200):       # to the last digit, as the next file may come in the same moment
                (file := Path(folder) / f"{i}").write_text("x")
                (after := Path(folder) / f"{i}-after").write_text("x")
                self.assertLessEqual(api.changed(file), after.stat().st_mtime_ns)

    def test_its_own_places(self):
        root = os.environ.pop("KITE_ROOT", None)
        try:
            os.environ["XDG_RUNTIME_DIR"] = os.environ["XDG_DATA_HOME"] = "/run/user/1000"
            paths = Paths()
        finally:
            if root:
                os.environ["KITE_ROOT"] = root
        for place in (paths.data, paths.run, paths.running, paths.models):
            self.assertTrue(place.is_relative_to(os.environ["LOCALAPPDATA"]), place)
        self.assertTrue(paths.config.is_relative_to(os.environ["APPDATA"]))

    def test_progress(self):
        self.assertEqual([engine.progress(line) for line in ("[12/48] Building", "[48/48] Linking", "ninja: x", "-- [1/2]")], [25, 100, None, None])

    def test_building_says_what_is_missing(self):
        git = addons.Git("https://github.com/a/b.git", "0" * 40)
        with self.assertRaises(Problem) as told:
            engine.check_tools(git)
        self.assertIn("winget install", told.exception.text)
        engine.check_tools(addons.Release("a/b", "b1", []))

    def test_the_firewall(self):
        ours = r"C:\K\pythonw.exe"
        allow, block = "v2.33|Action=Allow|Active=TRUE|Dir=In|Protocol=6|LPort=8085|Name=Kite|", rf"v2.33|Action=Block|Active=TRUE|Dir=In|Protocol=6|App=c:\k\PythonW.exe|Name=pythonw.exe|"
        for on, rules, wanted in ((False, [], ""), (True, [], "add"), (True, [allow], ""), (True, [allow, block], "block"), (True, [allow.replace("TRUE", "FALSE")], "add"), (True, [allow.replace("8085", "80")], "add"),
                                  (True, [allow.replace("8085", "8000-9000")], ""), (True, [allow.replace("=In", "=Out")], "add"), (True, [allow.replace("=6", "=17")], "add"), (True, [allow + "App=C:\\other.exe|"], "add"),
                                  (True, [allow + "Profile=Private|"], "add"), (True, [allow.replace("LPort=8085|", "") + "Svc=x|"], "add"), (True, ["nonsense", ""], "add")):
            self.assertEqual(firewall.verdict(8085, ours, on, rules), wanted, rules)
        line = firewall.commands(8085, "192.168.1.20", ours, "block")
        self.assertIn(f'program="{ours}"', line)
        self.assertIn("localport=8085 remoteip=192.168.0.0/16", line)
        self.assertNotIn("program", firewall.commands(8085, "10.0.0.2", ours, "add"))
        firewall.rules()             # whatever this PC has, it can be read
        network.opening(8085, "192.168.1.20")

    def test_words_of_the_window(self):
        with tempfile.TemporaryDirectory() as folder:
            words.copy(SOURCE / "window/qml", folder)
            text = "".join(file.read_text(encoding="utf-8") for file in Path(folder).glob("*.qml"))
        for word in ("systemctl", "Linux makes sure", "~/"):
            self.assertNotIn(word, text)
        self.assertIn("irm ", text)
        self.assertNotIn('"": "curl "', text)       # the other kinds of models aren't offered here

    def test_normal_memory(self):
        self.assertTrue(0 < api.free_memory() < api.all_memory())
        mine = api.held_memory([os.getpid()])
        self.assertTrue(1 << 20 < mine < api.all_memory(), mine)
        more = b"x" * (64 << 20)
        self.assertGreater(api.held_memory([os.getpid()]), mine + len(more) // 2)
        self.assertEqual(api.held_memory([0xFFFFFFF0]), 0)     # it has ended meanwhile

    def test_the_card_as_windows_counts(self):
        self.assertIsInstance(api.card_memory(), dict)
        unit, name = graphics.program(os.getpid())
        self.assertEqual((unit, name), ("python.service", "python"))
        self.assertEqual(graphics.program(0xFFFFFFF0), ("", "another program"))

    def test_a_job_ends_what_is_in_it(self):
        job, one = api.Job(), subprocess.Popen([python(), "-c", "import time; time.sleep(60)"])
        self.assertTrue(job.add(one.pid))
        self.assertIsNone(one.poll())
        job.close()
        self.assertIsNotNone(one.wait(10))

    def test_a_job_knows_what_runs_in_it(self):
        """Also what a program of it started, as Strata's server does with its engine."""
        job, second = api.Job(), "import subprocess, sys, time; subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)']); time.sleep(60)"
        one = subprocess.Popen([python(), "-c", "import time; time.sleep(0.5); " + second])
        self.assertTrue(job.add(one.pid))
        self.assertIn(one.pid, job.pids())
        until = time.monotonic() + 20
        while len(job.pids()) < 2 and time.monotonic() < until:
            time.sleep(0.05)
        self.assertGreater(len(job.pids()), 1)
        began = time.monotonic()
        job.end()
        self.assertLess(time.monotonic() - began, 5)
        self.assertIsNotNone(one.wait(5))
        self.assertEqual(job.pids(), set())

    def test_an_installer_outlives_the_service(self):
        code = "import subprocess, sys, time; print(subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'], creationflags=int(sys.argv[1])).pid, flush=True); time.sleep(30)"
        own = subprocess.CREATE_NEW_CONSOLE         # as the installer has: a console ends with the job, and all in it
        for flags, stays in ((own | subprocess.CREATE_BREAKAWAY_FROM_JOB, True), (own, False)):
            job = api.Job(leave=True)
            one = subprocess.Popen([python(), "-c", "import sys; sys.stdin.readline(); " + code, str(flags)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
            job.add(one.pid)
            one.stdin.write("\n")
            one.stdin.flush()
            child = int(one.stdout.readline())
            job.close()
            one.wait(10)
            time.sleep(0.5)
            self.assertEqual(bool(api.path_of(child)), stays)
            if stays:
                os.kill(child, 9)

    def test_who_asks(self):
        with socket.create_server(("127.0.0.1", 0)) as server:
            port = server.getsockname()[1]
            self.assertEqual(api.listener(port), os.getpid())
            with socket.create_connection(("127.0.0.1", port)) as line:
                self.assertEqual(api.asker(line.getsockname(), port), os.getpid())
                self.assertIsNone(api.asker(line.getsockname(), port + 1))
        self.assertIsNotNone(api.session())

    def test_a_shortcut(self):
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / "Kite.lnk"
            api.shortcut(file, python(), "-B x", service.ICON, "Run language models")
            self.assertIn("Run language models".encode("utf-16-le"), file.read_bytes())

    def test_the_key_goes_into_the_first_words(self):
        class Writer:
            said = b""

            def write(self, data):
                self.said += data
        line = Keyed(writer := Writer(), "k")
        line.write(b"POST /x HTTP/1.1\r\nHost: kite\r\n\r\nbody\r\n")
        line.write(b"more\r\n")
        self.assertEqual(writer.said, b"POST /x HTTP/1.1\r\nAuthorization: Bearer k\r\nHost: 127.0.0.1\r\n\r\nbody\r\nmore\r\n")


class Fetching(unittest.IsolatedAsyncioTestCase):
    """The two ways to an engine, with a made-up GitHub."""

    async def asyncSetUp(self):
        self.root = tempfile.TemporaryDirectory()
        self.addCleanup(self.root.cleanup)
        self.work = Path(self.root.name)

    def pack(self, files, comment=b""):
        data = io.BytesIO()
        with zipfile.ZipFile(data, "w") as pack:
            for name, text in files.items():
                pack.writestr(name, text)
            pack.comment = comment
        return data.getvalue()

    def github(self, *packs):
        packs = list(packs)

        def fetch(url, path, size, sha256, stop, tell):
            path.write_bytes(packs.pop(0))
            return path
        real, hub.fetch = hub.fetch, fetch
        self.addCleanup(setattr, hub, "fetch", real)

    async def test_a_ready_made_one(self):
        self.github(self.pack({"llama-server.exe": "a", "ggml.dll": "b", "../out.txt": "c"}), self.pack({"cudart64_13.dll": "d"}))
        names = ["llama-b1-bin-win-cuda-13.5-x64.zip", "cudart-llama-bin-win-cuda-13.5-x64.zip"]
        real, hub.get_json = hub.get_json, lambda url: {"assets": [{"name": name, "size": 1, "digest": "sha256:0", "browser_download_url": "x"} for name in names]}
        self.addCleanup(setattr, hub, "get_json", real)
        real_open, hub.urllib.request.urlopen = hub.urllib.request.urlopen, lambda *_, **__: io.BytesIO(b'{ LLM_ARCH_LLAMA, "llama" }')
        self.addCleanup(setattr, hub.urllib.request, "urlopen", real_open)
        paths = type("Paths", (), {"engines": self.work})
        (self.work / "new").mkdir()
        kinds = engines._download(paths, addons.Release("a/b", "b1", ["llama-*-bin-win-cuda-13*-x64.zip", "cudart-llama-bin-win-cuda-13*-x64.zip"]), "b1", self.work / "new", None, lambda *_: None)
        there = {file.name for file in (self.work / "new").iterdir()}
        self.assertEqual(kinds, ["llama"])
        self.assertTrue({"llama-server.exe", "ggml.dll", "cudart64_13.dll", "out.txt"} <= there, there)
        self.assertFalse((self.work / "out.txt").exists())

    async def test_one_that_keeps_its_folders(self):
        """Strata's: a zip file and a tar file, each with folders that must stay as they are."""
        tar = io.BytesIO()
        with tarfile.open(fileobj=tar, mode="w:gz") as pack:
            pack.addfile(tarfile.TarInfo("strata-nemochonk.exe"))
        self.github(self.pack({"python/python.exe": "a", "serve/server.py": "b"}), tar.getvalue())
        names = ["own-windows-x86_64.zip", "own-windows-x86_64-cuda-cuda13.tar.gz"]
        real, hub.get_json = hub.get_json, lambda url: {"assets": [{"name": name, "size": 1, "digest": "sha256:0", "browser_download_url": "x"} for name in names]}
        self.addCleanup(setattr, hub, "get_json", real)
        (self.work / "new").mkdir()
        engines._download(type("Paths", (), {"engines": self.work}), addons.Release("a/b", "v1", names, whole=True), "v1", self.work / "new", None, lambda *_: None)
        there = {file.relative_to(self.work / "new").as_posix() for file in (self.work / "new").rglob("*") if file.is_file()}
        self.assertTrue({"python/python.exe", "serve/server.py", "strata-nemochonk.exe"} <= there, there)

    async def test_source_code(self):
        commit = "a" * 40
        self.github(self.pack({f"b-{commit}/CMakeLists.txt": "x"}, commit.encode()), self.pack({"b/CMakeLists.txt": "x"}, b"b" * 40))
        engine._fetch("a/b", commit, self.work, self.work / ".code", None)
        self.assertEqual([file.name for file in self.work.rglob("*") if file.is_file()], ["CMakeLists.txt"])
        with self.assertRaises(Problem):
            engine._fetch("a/b", commit, self.work, self.work / ".code", None)


class Stuck(World):
    addons = {name: f"def setup(kite): kite.setting('{name}', 'X', [1])\n" for name in ("one", "two")}

    async def test_an_old_file_put_back_counts_as_changed(self):
        guard, file = self.paths.run / "loading-addon", self.paths.own_addons / "one.py"
        file.rename(kept := file.with_suffix(".old"))
        file.write_text("import os; os._exit(7)\n")
        for _ in range(2):
            await asyncio.sleep(0.05)
            guard.write_text("one")
            await self.kite.reload_addons()
            self.assertEqual([row["stuck"] for row in self.kite.report if row["own"]], [True, False])
        await asyncio.sleep(0.05)
        kept.replace(file)
        await self.kite.reload_addons()
        self.assertEqual([row["error"] for row in self.kite.report if row["own"]], ["", ""])


class Service(World):
    models = ("dory", "small")

    async def test_the_engine_answers_only_with_its_key(self):
        await self.chat("dory-2.0")
        [one] = self.kite.running.values()
        self.assertEqual(api.listener(one.port), one.inside)
        reader, writer = await asyncio.open_connection("127.0.0.1", one.port)
        writer.write(b"POST /v1/chat/completions HTTP/1.1\r\nContent-Length: 2\r\n\r\n{}")
        self.assertIn(b"401", (await reader.read(-1)).split(b"\r\n")[0])
        writer.close()
        reader, writer = await connect(one.socket)
        writer.write(b"POST /v1/chat/completions HTTP/1.1\r\nContent-Length: 2\r\n\r\n{}")
        self.assertIn(b"200", (await reader.read(-1)).split(b"\r\n")[0])
        writer.close()

    async def test_sleep(self):
        await self.chat("dory-2.0")
        [one], door = self.kite.running.values(), self.kite.door
        await self.kite.before_sleep()
        self.assertEqual((self.kite.running, api.listener(one.port)), ({}, None))
        self.assertIsNotNone(one.process.returncode)
        self.assertIsNotNone(door.returncode)
        self.assertFalse(one.folder.exists())
        self.kite.after_sleep()
        await self.until(lambda: self.kite.door_state == "open" and self.kite.door)
        self.assertEqual((await self.chat("dory-2.0"))[0], 200)

    async def test_unloading_at_any_moment_of_a_start(self):
        started, usual = [], subprocess.Popen.__init__

        def init(one, words, *values, **more):
            usual(one, words, *values, **more)
            if "llama-server" in str(words):
                started.append(one)
        subprocess.Popen.__init__ = init
        self.addCleanup(setattr, subprocess.Popen, "__init__", usual)
        model = self.kite.model("tiny-thinker-1b")
        for i in range(14):
            loading = asyncio.create_task(self.kite.ready(model))
            await asyncio.sleep(i * 0.01)
            await asyncio.wait_for(self.kite.unload(), 5)
            await asyncio.wait([loading])
            loading.exception()
            await asyncio.wait_for(self.kite.unload(), 5)
            self.assertEqual(self.kite.running, {}, i)
        await asyncio.sleep(0.2)
        self.assertTrue(started)
        self.assertEqual([one.pid for one in started if one.poll() is None], [])

    async def test_other_users_cant_use_it(self):
        real = self.kite.port
        self.assertEqual((await self.ask("/v1/models", method="GET"))[0], 200)
        with socket.socket() as other:       # nor can another program take the port
            other.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            self.assertRaises(OSError, other.bind, ("127.0.0.1", real))

    async def test_a_crash_has_its_number(self):
        await self.chat("dory-2.0")
        [one] = self.kite.running.values()
        self.kite._ended(one, "ready", 0xC0000005)
        self.assertIn("error 0xC0000005", self.kite.troubles[one.model.id]["text"])
        await one.stop()

    async def test_a_whole_disk_is_too_much(self):
        self.assertRaises(Problem, self.kite.change, "folder_add", "C:\\")

    async def test_the_pipe(self):
        ending = asyncio.Event()
        talk = service.Control(self.kite, ending)
        await talk.start()

        def ask(wish):
            line = Pipe(self.paths.control)
            line.write(json.dumps({"id": 7, **wish}).encode() + b"\n")
            return json.loads(line.readline())
        state = await asyncio.to_thread(ask, {"do": "state"})
        self.assertEqual((state["reply"], len(state["value"]["models"])), (7, 2))
        self.assertIn("kite stop", (await asyncio.to_thread(ask, {"do": "nonsense"}))["error"])
        await asyncio.to_thread(ask, {"do": "end"})
        await asyncio.wait_for(ending.wait(), 2)
        talk.server.close()

    async def test_a_card_windows_doesnt_count(self):
        card = graphics.Card()
        card.manager, card.total = self.kite, 16 * GB
        await self.chat("dory-2.0")
        real, api.card_memory = api.card_memory, dict
        self.addCleanup(setattr, api, "card_memory", real)
        await card.look()
        [one] = self.kite.running.values()
        self.assertEqual(card.programs, [(one.inside, one.need["total"])])
