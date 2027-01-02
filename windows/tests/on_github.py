"""What only a real Windows can show, on GitHub's machines. They have no graphics
card, so NVIDIA's tool is a made-up one here and the models run on the processor.

real: installs Kite as a user would, gets a small model, chats, and removes it all.
dory: builds Dory's engine with Microsoft's compiler and NVIDIA's toolkit."""

import asyncio
import functools
import hashlib
import http.server
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
import winreg
import zipfile
from pathlib import Path

SOURCE = Path(__file__).resolve().parent.parent.parent
TO = Path(os.environ["LOCALAPPDATA"]) / "Programs/Kite"
SHOTS = Path("D:/shots")
CARD = r'''
using System;
class Card { static void Main(string[] words) {
  string all = string.Join(" ", words);
  if (all.Contains("compute_cap")) Console.WriteLine("8.9");
  else if (all.Contains("memory.total")) Console.WriteLine("NVIDIA Test Card, 16384, 15000");
  else if (all.Contains("compute-apps")) Console.WriteLine("4, [N/A]");
  else Console.WriteLine("| NVIDIA-SMI 610.10    Driver Version: 610.10    CUDA Version: 13.5 |");
} }'''


def step(text):
    print(f"\n=== {text}", flush=True)


def true(what, text):
    print(("ok: " if what else "WRONG: ") + text, flush=True)
    if not what:
        raise SystemExit(1)


def run(*words, seconds=120, right=True, **more):
    """Into files, as programs that go on in the background would keep a pipe open."""
    out = Path("D:/said.txt")
    with open(out, "wb") as file:
        done = subprocess.run([str(word) for word in words], stdin=subprocess.DEVNULL, stdout=file, stderr=subprocess.STDOUT, timeout=seconds, **more)
    said = out.read_text(encoding="utf-8", errors="replace").split("\r\033[K")[-1]
    print(said.rstrip()[-3000:], flush=True)
    if right:
        true(done.returncode == 0, f"{Path(str(words[0])).name} {' '.join(map(str, words[-2:]))[:80]} ended well")
    return said


def kite(*words, **more):
    return run("cmd.exe", "/d", "/c", TO / "bin/kite.cmd", *words, **more)


def made_up_card():
    folder = Path("D:/card")
    folder.mkdir(exist_ok=True)
    (folder / "card.cs").write_text(CARD)
    run(Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe", "/nologo", f"/out:{folder / 'nvidia-smi.exe'}", folder / "card.cs")
    os.environ["PATH"] = f"{folder};{os.environ['PATH']}"


def programs(part):
    """The programs whose command line has this in it."""
    said = subprocess.run(["powershell", "-NoProfile", "-Command", "Get-CimInstance Win32_Process | ForEach-Object { \"$($_.ProcessId)|$($_.CommandLine)\" }"], capture_output=True, text=True, errors="replace").stdout
    return [int(line.split("|")[0]) for line in said.splitlines() if part in line and "Get-CimInstance" not in line]


def wait(true_, seconds=30):
    for _ in range(seconds * 4):
        if true_():
            return True
        time.sleep(0.25)
    return False


def ask(address, body=None):
    request = urllib.request.Request(address, json.dumps(body).encode() if body else None, {"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=180) as answer:
        return answer.read().decode()


def real():
    SHOTS.mkdir(exist_ok=True)
    made_up_card()
    step("Installing, with the file a user opens")
    run("cmd.exe", "/d", "/c", SOURCE / "windows/Install Kite.cmd", "--quiet", seconds=300)
    menu = Path(os.environ["APPDATA"]) / "Microsoft/Windows/Start Menu/Programs/Kite.lnk"
    said = subprocess.run(["powershell", "-NoProfile", "-Command", f"$s=(New-Object -ComObject WScript.Shell).CreateShortcut('{menu}'); \"$($s.TargetPath) $($s.Arguments)\""], capture_output=True, text=True).stdout
    true("pythonw.exe" in said and "kite_windows open" in said, f"the Start menu has it: {said.strip()}")
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as key:
        true(str(TO / "bin") in winreg.QueryValueEx(key, "Path")[0], "new terminals know the kite command")
    said = kite("status")
    true("14.6 GB of 16.0 GB free" in said and "Privacy:" not in said, "it sees the card, and Windows will tell it before the PC sleeps")

    true(wait(lambda: not programs("kite_windows")), "nothing of it runs while it isn't open")
    base = "http://127.0.0.1:8085/v1"

    def opened():
        kite("open")
        true(wait(lambda: quiet(lambda: ask(base + "/models"))), "Kite is open")

    def closed():
        for pid in programs("'open'") + programs(" open"):
            subprocess.run(["taskkill", "/pid", str(pid)], capture_output=True)      # as the cross in its corner does
        true(wait(lambda: not programs("kite_windows") and not programs("llama-server.exe")), "closing it ends everything")

    step("A model from Hugging Face, with the official llama.cpp for NVIDIA cards")
    opened()
    kite("add", "bartowski/SmolLM2-135M-Instruct-GGUF", "--size=Q4_K_M", seconds=900)
    name = json.loads(ask(base + "/models"))["data"][0]["id"]
    question = {"model": name, "messages": [{"role": "user", "content": "What is the capital of France?"}], "max_tokens": 24}
    answer = json.loads(ask(base + "/chat/completions", question))
    true(answer["choices"][0]["message"]["content"].strip(), f"{name} says: {answer['choices'][0]['message']['content']!r}")
    true(ask(base + "/chat/completions", {**question, "stream": True}).rstrip().endswith("data: [DONE]"), "and piece by piece")
    sys.path.insert(0, str(SOURCE / "windows"))
    from kite_windows.words import WORDS
    line = next(new for new in WORDS["Connect.qml"].values() if "irm" in new)
    parts = [line.split('"')[3], line.split('base + "')[1].split('" + JSON')[0], line.rsplit(' + "', 1)[1].removesuffix('",')]
    line = parts[0] + base + parts[1] + json.dumps({"model": name, "messages": [{"role": "user", "content": "Say hello"}]}, separators=(",", ":")) + parts[2]
    said = run("powershell", "-NoProfile", "-Command", line)
    true(said.strip() and "irm :" not in said, "the line in the window that tries it works in PowerShell")
    said = kite("status")
    true("Memory" in said and "Disk" in said, "it says what normal memory and the disk have left")
    kite("speed", name, seconds=240)
    kite("list")

    step("pi, with Kite's models")
    home = Path("D:/pi")
    home.mkdir(exist_ok=True)
    around = {**os.environ, "PI_CODING_AGENT_DIR": str(home), "PI_OFFLINE": "1"}
    run("cmd.exe", "/d", "/c", "npm", "install", "--silent", "--ignore-scripts", "--prefix", home / "program", "@earendil-works/pi-coding-agent@1.12.0", seconds=240)
    pi = ["cmd.exe", "/d", "/c", home / "program/node_modules/.bin/pi.cmd"]
    line = (SOURCE / "README.md").read_text(encoding="utf-8").split("in PowerShell:\n\n```\n")[1].split("\n")[0]
    line = line.replace("/main/", f"/{os.environ['GITHUB_SHA']}/").replace(r"$HOME\.pi\agent", str(home))       # as it is in this version
    run("powershell", "-NoProfile", "-Command", line)
    true(name in run(*pi, "--list-models", env=around), "it lists them")
    true(run(*pi, "--model", f"kite/{name}", "--no-session", "--no-tools", "-p", "What is the capital of France?", env=around, seconds=240).strip(), "and gets an answer")

    step("The window")
    run(TO / "python/python.exe", "-B", "-X", "utf8", "-m", "kite_windows", "open", env={**os.environ, "OMARCHY_LOOK_SCREENSHOT": str(SHOTS / "window.png"), "OMARCHY_LOOK_SIZE": "1100x800"})
    true((SHOTS / "window.png").exists(), "it draws itself, with the processor")
    kite("open")
    title = "(Get-Process pythonw -ErrorAction SilentlyContinue | Where-Object MainWindowTitle).MainWindowTitle"
    true(wait(lambda: "Kite" in subprocess.run(["powershell", "-NoProfile", "-Command", title], capture_output=True, text=True).stdout, 20), "it opens")
    kite("open")
    time.sleep(3)
    true(len(programs("'open'")) + len(programs(" open")) == 1, "and only once")
    kite("load", name)
    closed()

    step("Other devices")
    opened()
    kite("network", "on")
    rule = subprocess.run(["netsh", "advfirewall", "firewall", "show", "rule", "name=Kite"], capture_output=True, text=True).stdout
    print(rule)
    true("8085" in rule and "Allow" in rule, "Windows' firewall has the rule")
    time.sleep(6)
    said = kite("network")
    true("keeps them out" not in said and "http://" in said, "and Kite sees that it does")
    there = said.split("http://")[1].split("/")[0]
    true(wait(lambda: quiet(lambda: ask(f"http://{there}/v1/models"))), f"it answers at {there}")
    kite("network", "off")
    true(wait(lambda: not quiet(lambda: ask(f"http://{there}/v1/models")), 15), "and not any more when that is off")

    step("When something goes wrong")
    kite("load", name)
    true(programs("llama-server.exe"), "the model runs")
    for pid in programs("['serve', '--while-open']"):
        subprocess.run(["taskkill", "/f", "/pid", str(pid)], capture_output=True)
    true(wait(lambda: not programs("llama-server.exe"), 10), "no model stays behind when the service is gone")
    true(wait(lambda: quiet(lambda: ask(base + "/models"))), "and the service comes back")
    run(TO / "python/python.exe", "-B", "-X", "utf8", "-c", "from kite_windows import put_in_place, api, service; import time; api.notify('Kite', 'A test', service.ICON); time.sleep(2); print(len(api.card_memory()), 'programs on a card')")

    step("An update from inside Kite")
    closed()
    releases()
    opened()
    kite("load", name)
    kite("update", "--kite")
    true(wait(lambda: "Kite 9.9" in kite("--version", right=False), 240), "the new one is in its place")
    true(wait(lambda: quiet(lambda: ask(base + "/models")), 60) and programs(" open"), "and its window opened again by itself")
    true("couldn't be installed" not in kite("status"), "without a complaint")
    true(wait(lambda: not programs("Install Kite.cmd"), 40), "and the installer has gone")

    step("Bringing it up to date, and removing it")
    kite("load", name)
    closed()
    run("cmd.exe", "/d", "/c", SOURCE / "windows/Install Kite.cmd", "--quiet", seconds=300)
    kite("list")
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Uninstall\Kite") as key:
        gone = winreg.QueryValueEx(key, "UninstallString")[0]
    subprocess.run(gone, stdin=subprocess.DEVNULL, timeout=90)
    true(wait(lambda: not TO.exists()), "its folder is gone")
    true(not programs("kite_windows") and not programs("llama-server.exe") and not menu.exists(), "and so is all that ran")
    true(list((Path(os.environ["LOCALAPPDATA"]) / "Kite/models").rglob("*.gguf")), "the model stays")


def releases():
    """A GitHub with a Kite 9.9, which is this one with another number."""
    web = Path("D:/web")
    inside = web / "kite-9.9"
    shutil.copytree(SOURCE, inside, ignore=shutil.ignore_patterns(".git", "__pycache__", "build"))
    says = inside / "kite/__init__.py"
    says.write_text(re.sub(r'(?m)^VERSION = .*$', 'VERSION = "9.9"', says.read_text(encoding="utf-8")), encoding="utf-8")
    file = Path(shutil.make_archive(str(inside), "zip", web, inside.name))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(http.server.SimpleHTTPRequestHandler, directory=web))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    here = f"http://127.0.0.1:{server.server_port}/"
    (web / "latest").write_text(json.dumps({"tag_name": "v9.9", "body": "- Made up.", "assets": [
        {"name": file.name, "size": file.stat().st_size, "digest": "sha256:" + hashlib.sha256(file.read_bytes()).hexdigest(), "browser_download_url": here + file.name}]}))
    os.environ["KITE_RELEASES"] = here + "latest"


def quiet(function):
    try:
        return function()
    except OSError:
        return None


# ------------------------------------------------------------------------ dory

def toolkit(version="13.5.1"):
    """NVIDIA's toolkit from its separate parts, which is quicker than its installer."""
    base, to = "https://developer.download.nvidia.com/compute/cuda/redist/", Path(os.environ["ProgramFiles"]) / f"NVIDIA GPU Computing Toolkit/CUDA/v{version.rpartition('.')[0]}"
    parts = json.loads(urllib.request.urlopen(f"{base}redistrib_{version}.json").read())
    for name in ("cuda_nvcc", "cuda_crt", "libnvvm", "cuda_cudart", "libcublas", "cccl", "cuda_nvtx", "cuda_profiler_api", "cuda_nvml_dev", "libnvptxcompiler", "cuda_nvprune", "cuda_nvdisasm"):
        one, file = parts[name]["windows-x86_64"], Path("D:/part.zip")
        urllib.request.urlretrieve(base + one["relative_path"], file)
        with open(file, "rb") as data:
            true(hashlib.file_digest(data, "sha256").hexdigest() == one["sha256"], name)
        with zipfile.ZipFile(file) as pack:
            for inside in pack.infolist():
                if not inside.is_dir():
                    place = to / inside.filename.partition("/")[2]
                    place.parent.mkdir(parents=True, exist_ok=True)
                    with pack.open(inside) as start, open(place, "wb") as end:
                        shutil.copyfileobj(start, end, 1 << 20)
    file.unlink()


def driver(folder, around):
    """A driver that finds no card, for a PC that has none: else Windows refuses to start the engine."""
    names = set()
    for file in [*folder.glob("*.dll"), *folder.glob("*.exe")]:
        said = subprocess.run(["dumpbin", "/nologo", "/imports:nvcuda.dll", file], capture_output=True, text=True, env=around, shell=True).stdout
        names |= {line.split()[-1] for line in said.splitlines() if line.split() and line.split()[-1].startswith("cu") and len(line.split()) == 2}
    print("the engine uses of the driver:", sorted(names))
    if names:
        (folder / "nvcuda.c").write_text("".join(f"__declspec(dllexport) int {name}(void) {{ return 100; }}\n" for name in sorted(names)))
        said = subprocess.run("cl /nologo /LD nvcuda.c /Fe:nvcuda.dll", cwd=folder, env=around, shell=True, capture_output=True, text=True)
        true(said.returncode == 0, "a driver without a card" + said.stdout[-300:])


def dory():
    made_up_card()
    os.environ["KITE_ROOT"] = "D:/kite"
    sys.path[:0] = [str(SOURCE), str(SOURCE / "windows")]
    from kite_windows import put_in_place
    put_in_place()
    from kite import addons, engines
    from kite.common import Paths, Problem
    from kite_windows import engine as ours
    paths = Paths()
    paths.make()
    kite, _ = addons.load(paths)
    one = next(one for one in kite.engines if one.key == "dory")

    step("What is missing")
    before = ours.toolkit
    ours.toolkit = lambda: None
    try:
        ours.check_tools(one.source)
        true(False, "Kite says that the toolkit is missing")
    except Problem as problem:
        true("winget install Nvidia.CUDA" in problem.text and "BuildTools" not in problem.text, problem.text)
    ours.toolkit = before
    step("NVIDIA's toolkit")
    toolkit()
    true(not engines.missing_tools(one.source), f"all is here: {ours.studio()}, {ours.toolkit()}")

    step("Building")
    real_flags, last = engines._flags, [-10]

    async def flags(folder, program):
        driver(Path(folder), ours._surroundings(ours.studio()))
        return await real_flags(folder, program)
    engines._flags = flags

    def tell(what, done, total):
        if done >= last[0] + 10:
            last[0] = done
            print(time.strftime("%H:%M:%S"), what, done, "%", flush=True)
    try:
        made = asyncio.run(engines.install(paths, one, threading.Event(), tell))
    except Problem as problem:
        print(problem.detail[-12000:])
        true(False, problem.text)
    true("dory2" in made.kinds and "--override-kv" in made.known, f"it runs, and knows {len(made.known)} options and {len(made.kinds)} kinds of models")
    print("\n".join(f"{file.stat().st_size >> 20:6} MB  {file.name}" for file in sorted(made.folder.iterdir()) if file.is_file()))

    step("Dory itself, on the processor")
    asyncio.run(chat(paths))


async def chat(paths):
    from kite.manager import Manager
    kite = Manager(paths, 8085)
    await kite.start()
    found = await kite.look("dory-2.0")
    smallest = min(found["sizes"], key=lambda size: size["bytes"])
    coming = await kite.get(found["repo"], file=smallest["file"])
    while coming.id in kite.desk.all and not coming.error:
        await asyncio.sleep(1)
    true(not coming.error, f"Dory is here, {smallest['text']} {coming.error}")
    answer = json.loads(await asyncio.to_thread(ask, "http://127.0.0.1:8085/v1/chat/completions",
                                                {"model": "dory-2.0@2", "messages": [{"role": "user", "content": "What is 7 times 8? Only the number."}], "max_tokens": 12, "reasoning_effort": "none"}))
    [one] = kite.running.values()
    true("dory2.num_loops=int:2" in " ".join(one.line()), "with two loops")
    true("56" in answer["choices"][0]["message"]["content"], f"it says {answer['choices'][0]['message']['content']!r}")
    await kite.stop()


if __name__ == "__main__":
    {"real": real, "dory": dory}[sys.argv[1]]()
