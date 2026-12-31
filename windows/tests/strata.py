"""Strata on Windows, as far as that goes without a graphics card: Kite fetches it, runs Strata's
own server with the Python it brings, and talks to it. Only the program that needs the card is a
made-up one here, which speaks as Strata's does. For Windows' Python: strata.py FOLDER, where
FOLDER keeps the downloads for a next time."""

import asyncio
import ctypes
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.request
from ctypes import wintypes
from pathlib import Path

HERE, KEPT = Path(__file__).resolve().parent, Path(sys.argv[1])
SOURCE = HERE.parent.parent
os.environ["KITE_ROOT"], os.environ["KITE_PORT"] = str(KEPT / "root"), "8098"
sys.path[:0] = [str(SOURCE), str(HERE.parent)]

from kite_windows import python, put_in_place  # noqa: E402

put_in_place()

from kite import hub, manager as managers  # noqa: E402
from kite.common import Paths  # noqa: E402
from kite_windows import api, engine as windows  # noqa: E402

HEAD = "https://huggingface.co/ISTA-DASLab/NemoChonk-Nano-95B-A7B-Preview-GSQ-RCO-GGUF/resolve/main/NemoChonk-Nano-95B-A7B-Preview-GSQ-RCO-IQ2_S.gguf"
STARTS = 24 << 20            # of the model: what it is, and its words
ANSWER, CALL = "It is 391.", '[TOOL_CALLS]get_weather[ARGS]{"town": "Delft"}'

MADE_UP = r'''
import json, sys, time
from pathlib import Path
words = sys.argv[1:]
if "--version" in words:
    print("strata-nemochonk made-up"); sys.exit()
said, ids = Path(__file__).with_name("said.json"), []
print("INFO engine=strata-nemochonk-serve-0 arch=nemochonk backend=cuda gpus=1 blocks=44 vocab=262144 chunk=256 vram_experts=6468/14336 mtp=0", flush=True)
print("READY " + words[words.index("--ctx") + 1] + " stop", flush=True)
for line in sys.stdin:
    head = line.split()
    if head and head[0] in ("QUIT", "EXIT"):
        break
    if not head or head[0] != "GEN":
        continue
    count, answers = len(head[-1].split(",")), json.loads(said.read_text())
    out = answers["call"] if any(int(id) in answers["tools"] for id in head[-1].split(",")) else answers["answer"]
    print(f"PP {count} {count} 10.00 {count * 100:.2f}", flush=True)
    for id in out:
        print("T", id, flush=True)
    print(f"DONE {len(out)} {count} 10.0 100.0 stop 0 0 0", flush=True)
'''


def true(what, text):
    print(("ok: " if what else "WRONG: ") + text, flush=True)
    if not what:
        raise SystemExit(1)


def runs(pid):
    """Windows still knows a program that has ended for as long as anybody has a handle to it."""
    one, code = api.kernel.OpenProcess(0x1000, False, pid), wintypes.DWORD()
    if not one:
        return False
    api.kernel.GetExitCodeProcess(wintypes.HANDLE(one), ctypes.byref(code))
    api.kernel.CloseHandle(one)
    return code.value == 259


def keep_downloads():
    """Fetches each file once, and the next time takes it from here."""
    real = hub.fetch

    def fetch(url, path, size, sha256, *more):
        kept = KEPT / "got" / Path(path).name
        if not kept.exists():
            kept.parent.mkdir(exist_ok=True)
            real(url, kept, size, sha256, *more)
        true(hashlib.sha256(kept.read_bytes()).hexdigest() == sha256, f"{kept.name} is the one that Strata's makers put there")
        shutil.copy(kept, path)
        return Path(path)
    hub.fetch = fetch


def model(paths):
    """The first part of the real one. The rest is empty, and takes no room."""
    kept = KEPT / "got/head"
    if not kept.exists():
        kept.parent.mkdir(exist_ok=True)
        with urllib.request.urlopen(urllib.request.Request(HEAD, headers={"Range": f"bytes=0-{STARTS - 1}"}), timeout=60) as answer:
            kept.write_bytes(answer.read(STARTS))
    file = paths.models / "ISTA-DASLab/NemoChonk-Nano-95B-A7B-Preview-GSQ-RCO-GGUF" / HEAD.rpartition("/")[2]
    file.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(kept, file)


def made_up(folder):
    """In the place of the program that needs the card: a Python file, made into a program as pip does."""
    program = folder / "strata-nemochonk.exe"
    said = subprocess.run([program, "--version"], capture_output=True, text=True, errors="replace", cwd=folder, timeout=60)
    print(f"Strata's own says {said.stdout.strip()[:200]!r} {said.stderr.strip()[-300:]!r}, and ends with {said.returncode}", flush=True)
    program.rename(folder / "real.exe")
    start = next(Path(os.environ["LAUNCHER"]).parent.glob("t64.exe")) if "LAUNCHER" in os.environ else next(Path(sys.prefix).rglob("distlib/t64.exe"))
    (folder / "made_up.py").write_text(MADE_UP)
    import io
    import zipfile
    pack = io.BytesIO()
    with zipfile.ZipFile(pack, "w") as file:
        file.writestr("__main__.py", f"import runpy; runpy.run_path({str(folder / 'made_up.py')!r}, run_name='__main__')")
    program.write_bytes(start.read_bytes() + f"#!{folder / 'python/python.exe'}\r\n".encode() + pack.getvalue())
    # What it is to say, in the model's own numbers for words.
    script = f"""import sys, json; sys.path[:0] = [{str(folder)!r}, {str(folder / 'tools')!r}]
import nemochonk_tokenizer as n; from pathlib import Path; from gguf_reader import GGUFFile
m = GGUFFile(Path(sys.argv[1])).metadata; g = lambda name: m["tokenizer.ggml." + name]; out = Path(sys.argv[2])
n._write_dir(out, g("tokens"), g("merges"), g("token_type"), n.bundled_template(), "x", g("bos_token_id"), g("eos_token_id"), g("padding_token_id"))
t = n.load_dir(out); e = lambda text: t.encode(text, parse_special=True)
Path(sys.argv[3]).write_text(json.dumps({{"answer": e({ANSWER!r}), "call": e({CALL!r}), "tools": e("[AVAILABLE_TOOLS]")}}))"""
    file = next((Paths().models).rglob("*.gguf"))
    done = subprocess.run([folder / "python/python.exe", "-I", "-B", "-c", script, file, KEPT / "words", folder / "said.json"], capture_output=True, text=True, errors="replace")
    true(done.returncode == 0, f"the words of the model can be read {done.stderr[-1500:]}")


async def main():
    shutil.rmtree(KEPT / "root", ignore_errors=True)
    paths = Paths()
    paths.make()
    keep_downloads()
    model(paths)
    kite = managers.Manager(paths)

    class Card:
        name, total, free, programs = "Made-up", 16 << 30, 15 << 30, []

        async def look(self):
            self.programs = [(pid, 1 << 30) for one in kite.running.values() if one.state != "gone" for pid in one.pids()]
            return self

        def biggest(self, but=()):
            return None
    kite.card = Card()
    managers.addons.free_memory = lambda: 60 << 30
    windows._cuda = "13"
    await kite.start()

    def ask(text, **more):
        body = json.dumps({"model": "nemochonk", "messages": [{"role": "user", "content": text}], "max_tokens": 200, **more}).encode()
        with urllib.request.urlopen(urllib.request.Request("http://127.0.0.1:8098/v1/chat/completions", body, {"Content-Type": "application/json"}), timeout=120) as answer:
            return json.load(answer)["choices"][0]["message"]
    try:
        chonk, began = kite.model("nemochonk"), time.monotonic()
        choices = next(row for row in kite.state()["models"][0]["settings"] if row["key"] == "engine")["choices"]
        true([one["label"] for one in choices] == ["llama.cpp", "Strata"], "it can be chosen")
        strata = kite.engine_by_key("strata")
        await managers.engines.install(paths, strata, managers.threading.Event(), lambda *_: None)
        build = kite.build_of(strata)
        true(build and Path(build.folder, build.program).name == "python.exe", f"Kite fetched and unpacked it in {time.monotonic() - began:.0f} s")
        made_up(build.folder)
        await kite.set(chonk, "engine", "Strata")
        while kite.door_state != "open":
            await asyncio.sleep(0.1)
        try:
            said = await asyncio.to_thread(ask, "What is 17 * 23?")
        except Exception as problem:
            print(json.dumps(kite.troubles, indent=1)[-6000:], flush=True)
            true(False, f"it answers: {problem} {getattr(problem, 'read', bytes)()[:500]}")
        true(said["content"] == ANSWER, f"it answers {said['content']!r}")
        [one] = kite.running.values()
        true(one.engine.title == "Strata", f"on Strata, after {one.took:.1f} s")
        tool = {"type": "function", "function": {"name": "get_weather", "parameters": {"type": "object", "properties": {"town": {"type": "string"}}}}}
        call = (await asyncio.to_thread(ask, "What is the weather in Delft?", tools=[tool])).get("tool_calls")
        true(call and json.loads(call[0]["function"]["arguments"]) == {"town": "Delft"}, f"it calls a tool: {call}")
        try:
            code = urllib.request.urlopen(f"http://127.0.0.1:{one.port}/v1/models", timeout=5).status
        except urllib.error.HTTPError as problem:
            code = problem.code
        true(code == 401, f"without Kite's key it says {code}")
        mine = {pid: Path(api.path_of(pid)).name for pid in one.pids()}
        true("strata-nemochonk.exe" in mine.values(), f"Kite knows all its programs: {sorted(mine.values())}")
        there = [str(file.relative_to(one.folder)) for file in one.folder.rglob("*") if file.is_file()]
        print("it wrote:", there, flush=True)
        folder = one.folder
        began = time.monotonic()
        await kite.unload()
        print(f"unloading took {time.monotonic() - began:.1f} s", flush=True)
        left = [name for pid, name in mine.items() if runs(pid)]
        true(not left, f"they are all gone when it is unloaded {left or ''}")
        true(not folder.exists(), "and so is what it wrote")
    finally:
        await kite.stop()
    kept = [file for name in ("APPDATA", "LOCALAPPDATA", "USERPROFILE") for file in Path(os.environ[name]).glob("*") if "strata" in file.name.lower()]
    true(not kept, f"nothing of it stays anywhere else {kept or ''}")


asyncio.run(main())
