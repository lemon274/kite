"""Installs Kite for the user who is signed in, or brings it up to date. It
needs no administrator. "Install Kite.cmd" starts it, with a Python of its own.
With --remove it takes Kite away again and leaves the models and settings."""

import ctypes
import hashlib
import os
import shutil
import subprocess
import sys
import time
import urllib.request
import winreg
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
LOCAL = Path(os.environ["LOCALAPPDATA"])
TO = LOCAL / "Programs" / "Kite"
MENU = Path(os.environ["APPDATA"]) / "Microsoft/Windows/Start Menu/Programs/Kite.lnk"
RUN, GONE = r"Software\Microsoft\Windows\CurrentVersion\Run", r"Software\Microsoft\Windows\CurrentVersion\Uninstall\Kite"

# Qt, for the window. These exact files, checked before they are used.
QT = [("https://files.pythonhosted.org/packages/6f/f0/8db372b4730d9a847edd7c1007f23a468e5ee529a322a2e7d26fc788186f/pyside6_essentials-6.12.1-cp310-abi3-win_amd64.whl",
       "b5b31abbf2d5c64e8b756d81b198744ef62b0a3c47f0e33ca87523fdd369a9ea"),
      ("https://files.pythonhosted.org/packages/d7/6e/afda9ab9c5a148af65ac154815b1a857407e35c3b9a629bf08bceb308ff2/shiboken6-6.12.1-cp310-abi3-win_amd64.whl",
       "2f1946526681a6b18c5cb9bc3dd40c30d1eb1e074d5ae092ab05ecdd9b50b8ff")]
VERSION_OF_QT = "6.12.1"
UNUSED = ("translations/", "metatypes/", "typesystems/", "include/", "glue/", "doc/", "scripts/", "support/", "Qt6Designer", "Qt6Pdf", "Qt6Test")


def get_qt(folder):
    """Into a folder of its own, which stays when Kite itself is replaced."""
    if (folder / "version").exists() and (folder / "version").read_text() == VERSION_OF_QT:
        return
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True)
    for url, digest in QT:
        file = folder / url.rsplit("/", 1)[-1]
        ours = os.environ.get("KITE_DOWNLOADS")           # the tests have them already
        if ours and (Path(ours) / file.name).exists():
            shutil.copy(Path(ours) / file.name, file)
        else:
            print(f"Getting {file.name.split('-')[0]} ...", flush=True)
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "kite"}), timeout=60) as answer, open(file, "wb") as out:
                shutil.copyfileobj(answer, out, 1 << 20)
        with open(file, "rb") as data:
            if hashlib.file_digest(data, "sha256").hexdigest() != digest:
                raise SystemExit("A file arrived damaged. Run this again.")
        with zipfile.ZipFile(file) as pack:
            for name in pack.namelist():
                inside = name.partition("/")[2]
                if not inside.startswith(UNUSED) and not name.endswith((".pyi", ".exe", ".lib")):
                    pack.extract(name, folder)
        file.unlink()
    (folder / "version").write_text(VERSION_OF_QT)


def kite(*words, **more):
    return subprocess.run([TO / "python/python.exe", "-B", "-X", "utf8", "-m", "kite_windows", *words], stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", errors="replace", **more)


def stop():
    """The service and the window use the files that are to be replaced."""
    if (TO / "python/python.exe").exists() and (TO / "app/kite_windows").exists():
        try:
            kite("stop", timeout=40)
        except subprocess.TimeoutExpired:
            pass
    time.sleep(0.5)


def swap(new, old):
    """All of it or nothing. A program that still runs from it keeps Windows from moving it."""
    away = old.with_name(old.name + ".old")
    shutil.rmtree(away, ignore_errors=True)
    for _ in range(60):
        try:
            if old.exists():
                old.rename(away)
            new.rename(old)
            shutil.rmtree(away, ignore_errors=True)
            return
        except PermissionError:
            time.sleep(0.25)
    if away.exists() and not old.exists():
        away.rename(old)
    raise SystemExit("Kite is still open. Close its window, then run this again.")


def path_entry(add):
    """The folder with the kite command, in the user's own PATH."""
    ours = str(TO / "bin")
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, "Environment", 0, winreg.KEY_READ | winreg.KEY_WRITE) as key:
        try:
            now, kind = winreg.QueryValueEx(key, "Path")
        except FileNotFoundError:
            now, kind = "", winreg.REG_EXPAND_SZ
        parts = [part for part in now.split(";") if part and part.lower() != ours.lower()]
        wanted = ";".join(parts + ([ours] if add else []))
        if wanted == now or now.rstrip(";") == wanted:
            return
        winreg.SetValueEx(key, "Path", 0, kind, wanted)
    ctypes.windll.user32.SendMessageTimeoutW(0xFFFF, 0x1A, 0, ctypes.c_wchar_p("Environment"), 2, 2000, None)     # so new terminals know it


def install():
    if sys.getwindowsversion().build < 22000:
        raise SystemExit("Kite needs Windows 11.")
    if os.environ.get("PROCESSOR_ARCHITECTURE", "AMD64") != "AMD64":
        raise SystemExit("Kite needs a PC with an Intel or AMD processor.")
    if not shutil.which("nvidia-smi"):
        print("No NVIDIA card or driver was found. Kite can be installed, but its models need one.")
    source = HERE.parent
    TO.mkdir(parents=True, exist_ok=True)
    get_qt(TO / "lib")

    new = TO / "app.new"
    shutil.rmtree(new, ignore_errors=True)
    skip = shutil.ignore_patterns("__pycache__")
    for name in ("kite", "addons", "share"):
        shutil.copytree(source / name, new / name, ignore=skip)
    if (source / ".git").exists() and shutil.which("git"):     # a ZIP from GitHub says already which commit it is
        said = subprocess.run(["git", "-C", source, "rev-parse", "HEAD"], stdin=subprocess.DEVNULL, capture_output=True, text=True)
        if said.returncode == 0:
            (new / "share/commit").write_text(said.stdout)
    shutil.copytree(HERE / "kite_windows", new / "kite_windows", ignore=skip)
    shutil.copy(HERE / "install.py", new / "install.py")
    sys.path.insert(0, str(HERE))
    sys.dont_write_bytecode = True
    from kite_windows import words
    words.copy(source / "window/qml", new / "window/qml")

    stop()
    swap(new, TO / "app")
    running = Path(sys.executable).resolve().parent
    if running != (TO / "python").resolve():
        shutil.rmtree(TO / "python.new", ignore_errors=True)
        shutil.copytree(running, TO / "python.new", ignore=skip)
        library = next(file.name for file in running.glob("python3*.zip"))
        (TO / "python.new" / f"{Path(library).stem}._pth").write_text(f"{library}\n.\n..\\app\n..\\lib\n")
        swap(TO / "python.new", TO / "python")

    (TO / "bin").mkdir(exist_ok=True)
    (TO / "bin/kite.cmd").write_text('@"%~dp0..\\python\\python.exe" -B -X utf8 -m kite_windows %*\n')
    path_entry(True)
    quiet = f'"{TO / "python/pythonw.exe"}" -B -X utf8 -m kite_windows'
    from kite_windows import api
    MENU.parent.mkdir(parents=True, exist_ok=True)
    icon = TO / "app/kite_windows/kite.ico"
    api.shortcut(MENU, TO / "python/pythonw.exe", "-B -X utf8 -m kite_windows open", icon, "Run language models on this PC")
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN) as key:       # when the user signs in
        winreg.SetValueEx(key, "Kite", 0, winreg.REG_SZ, quiet + " background")
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, GONE) as key:      # under Installed apps
        for name, value in (("DisplayName", "Kite"), ("DisplayIcon", str(icon)), ("InstallLocation", str(TO)), ("UninstallString", f'"{TO / "python/python.exe"}" -B -X utf8 "{TO / "app/install.py"}" --remove')):
            winreg.SetValueEx(key, name, 0, winreg.REG_SZ, value)
        for name in ("NoModify", "NoRepair"):
            winreg.SetValueEx(key, name, 0, winreg.REG_DWORD, 1)

    said = kite("list", timeout=60)                                    # starts the service
    if said.returncode:
        raise SystemExit("Kite is installed, but its service doesn't start:\n" + (said.stderr or said.stdout).strip()[-600:] + "\nTo see why, open a new terminal and type: kite serve")
    print("Kite is installed. It is in the Start menu, and in a new terminal you can type: kite")
    if "--quiet" not in sys.argv:
        subprocess.Popen([TO / "python/pythonw.exe", "-B", "-X", "utf8", "-m", "kite_windows", "open"], cwd=TO)


def remove():
    stop()
    path_entry(False)
    MENU.unlink(missing_ok=True)
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN) as key:
        try:
            winreg.DeleteValue(key, "Kite")
        except FileNotFoundError:
            pass
    try:
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, GONE)
    except FileNotFoundError:
        pass
    print(f"Kite is gone. Its models are still in {LOCAL / 'Kite'} and its settings in {Path(os.environ['APPDATA']) / 'Kite'}.")
    # This Python is in there too, so the folder can only go once this has ended.
    subprocess.Popen(f'cmd.exe /d /c "ping -n 4 127.0.0.1 >nul & rmdir /s /q "{TO}""', cwd=os.environ.get("SystemRoot", "C:\\"), creationflags=subprocess.CREATE_NO_WINDOW,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


if __name__ == "__main__":
    remove() if "--remove" in sys.argv else install()
