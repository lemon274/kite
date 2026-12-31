"""A newer Kite: which release there is, getting it, and handing it to its own
installer. That one replaces this program, so it runs outside of it."""

import asyncio
import collections
import os
import re
import shutil
import tarfile
import zipfile
from pathlib import Path

from . import HOME, VERSION, hub
from .common import Problem

KIND = "tar.gz"                # on Windows a zip
FROM = os.environ.get("KITE_RELEASES", "")      # the tests have a release of their own


def number(version):
    return tuple(int(part) for part in version.split("."))


def folder(paths):
    return paths.data / "update"


def look():
    """The newest release, if it is newer than this Kite. Runs in a thread."""
    try:
        found = hub.get_json(FROM or f"https://api.github.com/repos/{HOME}/releases/latest")
    except Problem as problem:
        if problem.status == 404:            # there is none yet
            return {"version": "", "now": VERSION}
        raise
    version = str(found.get("tag_name", "")).removeprefix("v")
    if not re.fullmatch(r"\d+(\.\d+){1,3}", version) or number(version) <= number(VERSION):
        return {"version": "", "now": VERSION}
    asset = next((one for one in found.get("assets", []) if one.get("name") == f"kite-{version}.{KIND}"), None)
    digest = str((asset or {}).get("digest") or "").removeprefix("sha256:")
    if not asset or not re.fullmatch(r"[0-9a-f]{64}", digest) or not (FROM or asset["browser_download_url"].startswith(f"https://github.com/{HOME}/releases/download/")):
        raise Problem(f"Kite {version} is out, but its files aren't complete yet. Try again later.")
    news = [line[2:].strip() for line in str(found.get("body") or "").splitlines() if line.startswith("- ")]
    return {"version": version, "now": VERSION, "news": news[:6], "link": f"https://github.com/{HOME}/releases/tag/v{version}",
            "size": int(asset["size"]), "step": "", "done": 0, "from": {"url": asset["browser_download_url"], "sha256": digest}}


def get(paths, newer, stop, tell):
    """Fetches it, checks it and unpacks it. Runs in a thread."""
    here, version = folder(paths), newer["version"]
    shutil.rmtree(here, ignore_errors=True)
    file = hub.fetch(newer["from"]["url"], here / f"kite-{version}.{KIND}", newer["size"], newer["from"]["sha256"], stop, tell)
    try:
        if KIND == "zip":
            with zipfile.ZipFile(file) as pack:
                pack.extractall(here)
        else:
            with tarfile.open(file) as pack:
                pack.extractall(here, filter="data")
        new = here / f"kite-{version}"
        says = re.search(r'^VERSION = "(.+)"$', (new / "kite/__init__.py").read_text(encoding="utf-8"), re.MULTILINE)
    except (OSError, ValueError, tarfile.TarError, zipfile.BadZipFile):
        raise Problem("The new Kite can't be unpacked. Try again later.") from None
    file.unlink()
    if not says or says[1] != version:
        raise Problem("The new Kite isn't the version it says it is, so it wasn't installed.")
    (here / "wanted").write_text(version)        # for the Kite that starts after this one
    return new


async def install(paths, new):
    """Ends this service on its way, when all goes well. It only comes back with a reason why not."""
    # A program of its own to systemd, or it would end together with this one.
    run = await asyncio.create_subprocess_exec("systemd-run", "--user", "--quiet", "--collect", "--wait", "--pipe", "--unit=kite-update", "--", str(new / "bin/install"),
                                               stdin=asyncio.subprocess.DEVNULL, stdout=open(folder(paths) / "log", "wb"), stderr=asyncio.subprocess.STDOUT)
    if await run.wait():
        (folder(paths) / "wanted").unlink(missing_ok=True)
        raise Problem("The new Kite couldn't be installed, so this one stays.", detail=last_words(paths))


def last_words(paths):
    try:
        lines = (folder(paths) / "log").read_text(errors="replace").splitlines()
    except OSError:
        return ""
    return "\n".join(collections.deque((line for line in lines if line.strip()), 15))


def outcome(paths):
    """At the start: (the version that was wanted, whether this is it), once."""
    try:
        wanted = (folder(paths) / "wanted").read_text().strip()
        (folder(paths) / "wanted").unlink()
    except OSError:
        return None
    return wanted, wanted == VERSION


def clear(paths):
    shutil.rmtree(folder(paths), ignore_errors=True)


def build():
    """Another one after each time Kite is installed, so a window knows that it is the old one."""
    try:
        return f"{VERSION} {hub.built_from()[:12]} {(Path(__file__).resolve().parent.parent / 'share/commit').stat().st_mtime_ns}"
    except OSError:
        return VERSION
