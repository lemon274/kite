"""kite: opens the window, or does one thing from the terminal."""

import json
import os
import shlex
import socket
import subprocess
import sys
import time
from pathlib import Path

from . import VERSION
from .common import Paths, gb

HELP = """kite                     open the window
kite list                the models here, and what apps call them
kite load NAME           put a model on the card (dory-2.0, dory-2.0@4);
                         --anyway when there isn't enough room for all of it
kite unload              take it off again
kite speed NAME          measure how fast it writes; --engines on each engine it has here
kite add WHAT            get a model: dory-2.0, glimmer-1.5 or a Hugging Face link
kite add pictures        what there is for pictures, and what fits this PC;
                         also music, and speech for speech to text
kite remove NAME         delete a model's file, or cancel getting it
kite set NAME KEY VALUE  change a setting, as in: kite set dory-2.0 loops 4;
                         also temperature, top_p, top_k, min_p, repeat_penalty and
                         presence_penalty, where "default" is the maker's value
kite set after back      after a picture or music the language model comes back,
                         or with stay it doesn't
kite set listen card     speech to text on the card when it has room, or processor
kite network on          let other devices use Kite; off stops it
kite network key         have them give a key, or a new one; no-key stops that
kite status              what is going on (--json for everything)
kite reload              read the add-ons again
kite update              update llama.cpp and Strata, and check for a newer Kite;
                         with --kite, get that Kite and install it
kite serve               run Kite without its window, until Ctrl+C

Apps can use Kite while its window is open, and closing it ends everything.
Music is made with ACE Music, https://acemusic.ai, when that is the model you get."""
KINDS = {"": "Language", "image": "Pictures", "music": "Music", "transcript": "Speech to text"}
ASKED = {"pictures": "image", "images": "image", "music": "music", "speech": "transcript", "speech-to-text": "transcript"}


class Line:
    def __init__(self):
        path = Paths().control
        for attempt in range(60):
            self.socket = socket.socket(socket.AF_UNIX)
            try:
                self.socket.connect(str(path))
                break
            except OSError:
                self.socket.close()
                if attempt % 20 == 0 and not os.environ.get("KITE_ROOT"):      # again, as the last one may still have been leaving
                    if attempt == 0:         # many short commands are no reason for systemd to refuse
                        subprocess.run(["systemctl", "--user", "reset-failed", "kite.service"], capture_output=True)
                    subprocess.run(["systemctl", "--user", "start", "kite.service"], capture_output=True)
                time.sleep(0.1)
        else:
            raise SystemExit("Kite's service doesn't start. See: systemctl --user status kite")
        self.file = self.socket.makefile("rwb")

    def ask(self, **wish):
        self.file.write(json.dumps({"id": 1, **wish}).encode() + b"\n")
        self.file.flush()
        try:
            reply = json.loads(self.file.readline() or json.dumps({"error": STOPPED}))
        except ConnectionError:
            reply = {"error": STOPPED}
        if "error" in reply:
            raise SystemExit(reply["error"])
        return reply.get("value")


def name_and_choices(line, text):
    """dory-2.0@4 into the model and its choices."""
    from .models import find
    state = line.ask(do="state")
    rows = [{"id": m["id"], "name": m["name"], "also": m["also"], "options": {s["key"]: [c["label"] for c in s["choices"]] for s in m["settings"]}} for m in state["models"]]
    from .common import Problem
    try:
        model, chosen = find(rows, text)
    except Problem as problem:
        raise SystemExit(problem.text) from None
    if not model:
        raise SystemExit(f"There is no model called {text}. " + (f"Kite has: {', '.join(row['name'] for row in rows)}." if rows else "Kite has none yet; try: kite add dory-2.0"))
    return model["id"], chosen


STOPPED = "The service stopped."


def show_getting(line, id_, file):
    """Follows a download to its end. Ctrl+C leaves it to the window, if that is open."""
    state = {"stays": False}
    try:
        while True:
            state = line.ask(do="state")
            one = next((one for one in state["getting"] if one["id"] == id_), None)
            if not one:
                model = next((model for model in state["models"] if model["file"] == file), None)
                if model:
                    return print(f"\r\033[KReady. Apps call it {model['name']}.")
                trouble = next((one["text"] for one in state["troubles"] if one.get("key") == file), "It was cancelled.")
                raise SystemExit("\r\033[K" + trouble)
            if one["error"]:
                raise SystemExit("\r\033[K" + one["error"])
            parts = [f"{gb(one['done'])} of {gb(one['total'])}"] if one["total"] and one["done"] < one["total"] else []
            if one["engine"] and one["engine"]["step"] == "building":
                parts.append(f"building its engine {one['engine']['done']} %")
            elif one["engine"] and one["engine"]["step"] == "waiting":
                parts.append("waiting for the internet")
            elif one["engine"] and one["engine"]["step"] == "engine":
                parts.append(f"{one['engine']['title'] or 'its engine'} {gb(one['engine']['done'])} of {gb(one['engine']['total'])}")
            if one["left"]:
                parts.append(f"{max(1, round(one['left'] / 60))} min left")
            print("\r\033[K" + ", ".join(parts or ["checking"]), end="", flush=True)
            time.sleep(1)
    except KeyboardInterrupt:
        print("\nIt goes on " + ("without this terminal" if state["stays"] else "when you open Kite") + ". To cancel it: kite remove " + shlex.quote(stem(file)))


def newer_kite(line):
    news = line.ask(do="newer_kite")
    if not news["version"]:
        return print(f"Kite {news['now']} is up to date.")
    print(f"Installing Kite {news['version']}. This takes the models off the card, and an open window opens again by itself.", flush=True)
    try:
        line.ask(do="update_kite")
        return print("Its installer goes on in a window of its own.")       # on Windows
    except SystemExit as gone:
        if str(gone) != STOPPED:
            raise
    until = time.monotonic() + 100
    while time.monotonic() < until:          # the service has made way for the new one, or for the old one again
        time.sleep(1)
        try:
            now = Line().ask(do="state")
        except SystemExit:
            continue
        if now["version"] == news["version"]:
            return print("Done.")
        if any(one.get("key") == "update" for one in now["troubles"]):
            break
    raise SystemExit("It couldn't be installed. Open Kite to see why.")


def stem(file):
    """A file's name for typing, without the numbers of its parts."""
    from .models import PART
    return PART.sub("", Path(file).stem)


def window(arguments):
    here = Path(__file__).resolve().parent.parent
    for program in (here / "bin/kite-window", here / "build/kite-window"):
        if program.exists():
            os.execv(program, [str(program), *arguments])
    raise SystemExit("Kite's window isn't installed.")


def main(arguments):
    what, rest = (arguments[0], arguments[1:]) if arguments else ("open", [])
    if what in ("-h", "--help", "help"):
        return print(HELP)
    if what in ("-v", "--version", "version"):
        return print(f"Kite {VERSION}")
    if what == "serve":
        from .service import run
        return run(while_open="--while-open" in rest)
    if what in ("open", "window"):
        return window(rest)
    if what not in ("list", "load", "unload", "speed", "add", "remove", "set", "network", "status", "reload", "update"):
        raise SystemExit(f"Kite doesn't know “{what}”.\n\n{HELP}")
    if len(rest) < {"load": 1, "speed": 1, "add": 1, "remove": 1, "set": 2 if rest[:1] in (["after"], ["listen"]) else 3}.get(what, 0) or what == "network" and rest not in ([], ["on"], ["off"], ["key"], ["no-key"]):
        raise SystemExit(HELP)
    line = Line()
    if what in ("list", "status"):
        state = line.ask(do="state")
        if "--json" in rest:
            return print(json.dumps(state, indent=1, ensure_ascii=False))
        kinds = [kind for kind in KINDS if any(model["makes"] == kind for model in state["models"])]
        for kind, model in [(kind, model) for kind in kinds for model in [None, *(model for model in state["models"] if model["makes"] == kind)]]:
            if not model:
                if kinds != [""]:
                    print(f"{'' if kind == kinds[0] else chr(10)}{KINDS[kind]}")
                continue
            mark = "●" if model["state"] not in ("off",) else "○"
            print(f"{mark} {model['name']:28} {model['text']:>8}  {model['title']}{' ' + model['size'] if model['size'] else ''}, {(model['state'] if not model['makes'] or model['state'] != 'writing' else 'at work') if model['state'] != 'off' else 'not in memory' if model.get('on_processor') else 'not on the card'}")
        for one in state["getting"]:
            print(f"↓ {one['name']:28} {gb(one['done'])} of {gb(one['total'])}{', paused' if one['paused'] else ''}{', ' + one['error'] if one['error'] else ''}")
        if not state["models"] and not state["getting"]:
            print("No models yet. Try: kite add dory-2.0")
        if what == "status":
            print(f"\nAddress  {state['address']}{'' if state['stays'] else ', once Kite is open'}")
            if state["network"]["on"]:
                print(f"Others   {state['network']['address'] or 'this PC is on no network'}{', with the key ' + state['network']['key'] if state['network']['key'] else ''}")
            print(f"Card     {gb(state['card']['free'])} of {gb(state['card']['total'])} free")
            if state["memory"]:
                print(f"Memory   {gb(state['memory']['free'])} of {gb(state['memory']['total'])} free, Kite has {gb(state['memory']['ours'])}")
            if state["disk"]:
                print(f"Disk     {gb(state['disk']['free'])} of {gb(state['disk']['total'])} free, the models take {gb(state['disk']['models'])}")
            for trouble in state["troubles"]:
                print(f"\n{trouble['title']}\n{trouble['text']}")
            for one in state["addons"]:
                if one["error"]:
                    print(f"\nThe add-on {one['name']} has a mistake: {one['error']}")
            for one in state["settings"]["unreadable"]:
                print(f"\nKite can't use {one['file']}: {one['why']}")
            for gap in state["privacy"]["gaps"]:
                print(f"\nPrivacy: {gap}")
    elif what == "load" and not line.ask(do="state")["stays"]:
        raise SystemExit("Kite isn't open, and a model only stays on the card while it is. Open Kite first, or run it without a window: kite serve")
    elif what == "load":
        model, chosen = name_and_choices(line, rest[0])
        done = line.ask(do="load", model=model, chosen=chosen, free="--free-card" in rest, anyway="--anyway" in rest)
        print(f"{done['title']} is ready, after {done['took']} s. It uses {done['card']} of the card. Apps call it {done['name']}.")
    elif what == "unload":
        done = line.ask(do="unload", **({"model": name_and_choices(line, rest[0])[0]} if rest else {}))
        print(f"{' and '.join(done['titles'])} left the card. {done['freed']} is free again." if done["titles"] else "Nothing was on the card.")
    elif what == "speed":
        model, chosen = name_and_choices(line, rest[0])
        if chosen:
            line.ask(do="load", model=model, chosen=chosen)
        if "--engines" in rest:
            for title, speed in line.ask(do="compare", model=model)["speeds"].items():
                print(f"{title:12} {speed} tokens a second")
        else:
            print(f"{line.ask(do='measure', model=model)['speed']} tokens a second")
    elif what == "add" and len(rest) == 1 and rest[0].lower() in ASKED:
        for one in line.ask(do="state")["studio"][ASKED[rest[0].lower()]]:
            size = one["sizes"][one["best"]]
            print(f"{'▸' if one['advised'] else ' '} {one['name']:22} {one['title']}, {size['text']}. {size['fit']['text'] if size['fit'] else ''}{' It is here.' if one['have'] else ''}\n  {'':22} {one['about']}. {one['warning']}".rstrip())
        print("\nGet one with kite add and its name. ▸ is the best one for this PC.")
    elif what == "add":
        found = line.ask(do="look", text=" ".join(word for word in rest if not word.startswith("--")))
        if "list" in found:
            print("Which one? Use its name with kite add:\n" + "\n".join(f"  {one['repo']}   {one['downloads']:,} downloads" for one in found["list"]))
            return
        wanted = next((word.partition("=")[2] for word in rest if word.startswith("--size=")), "")
        index = next((i for i, size in enumerate(found["sizes"]) if wanted.lower() in (str(i + 1), size["title"].lower(), (size["quant"] or "").lower())), None) if wanted else found["best"]
        missing = wanted if index is None else "" if wanted else found["missing"]
        for line_ in filter(None, (found["warning"], found["mixture"])):
            print(line_)
        for i, size in enumerate(found["sizes"]):
            fit = size["fit"]
            if size["main"] or i == index or missing or "--all" in rest:
                print(f"{'▸' if i == index and not missing else ' '} {i + 1}. {size['title']}{', ' + size['quant'] if size['quant'] and size['quant'] != size['title'] else ''}, {size['text']}. {fit['text'] if fit else size['note']}")
                if fit and i == index and fit["more"]:
                    print(f"      {fit['more']}")
                print(f"      {str(size['bits_each']) + ' bits a weight, ' if size['bits_each'] else ''}{size['from']}/{size['file'].rsplit('/', 1)[-1]}")
        if missing:
            raise SystemExit(f"There is no {missing} of this model. Choose one of these with --size=NUMBER.")
        if found["engine"]:
            print(found["engine"])
        if len(found["sizes"]) > 1:
            print(f"Another size: add --size=NUMBER{'' if '--all' in rest else ', or --all to see them all'}")
        one = line.ask(do="get", repo=found["repo"], size=index, file=found["sizes"][index]["file"])
        show_getting(line, one["id"], one["file"])
    elif what == "remove":
        name = next((word for word in rest if not word.startswith("--")), "")
        state = line.ask(do="state")
        here, coming = ([one for one in state[key] if name.lower() in (one["name"], one["title"].lower(), stem(one["file"]).lower(), one["id"])] for key in ("models", "getting"))
        coming = [one for one in coming if one["file"] not in [other["file"] for other in here]]
        if "--here" not in rest:
            if here and coming and "--coming" not in rest:
                raise SystemExit(f"{name} is on this PC, and another size of it is on its way. Add --here to delete the one that is here, or --coming to cancel the other.")
            if len(coming) > 1:
                raise SystemExit("More than one of these is on its way. Cancel one with:\n" + "\n".join(f"  kite remove {one['id']}   {'/'.join(Path(one['file']).parts[-3:])}" for one in coming))
            if "--coming" in rest and not coming:
                raise SystemExit(f"{name} isn't on its way.")
            if coming:
                line.ask(do="cancel", getting=coming[0]["id"])
                return print(f"{coming[0]['title']} isn't coming any more.")
        done = line.ask(do="remove", model=name_and_choices(line, name)[0])
        print(f"{done['title']} is removed. " + (f"In ten seconds {done['freed']} is free. To keep it after all, press Undo in Kite." if line.ask(do="state")["stays"] else f"{done['freed']} is free."))
    elif what == "set" and rest[0] in ("after", "listen"):
        line.ask(do="change", key=rest[0], value=rest[1])
        print("Done.")
    elif what == "set":
        line.ask(do="set", model=name_and_choices(line, rest[0])[0], key=rest[1], value=" ".join(rest[2:]))
        print("Done.")
    elif what == "network":
        if rest in (["key"], ["no-key"]):
            line.ask(do="change", key="key", value="new" if rest == ["key"] else "")
        elif rest:
            line.ask(do="change", key="network", value=rest == ["on"])
        found = line.ask(do="state")["network"]
        if not found["on"]:
            return print("Only this PC can use Kite.")
        print(f"Other devices can use Kite at {found['address']}" if found["address"] else "Other devices may use Kite, but this PC is on no network.")
        print(f"They need the key {found['key']}" if found["key"] else "They need no key. To have them give one: kite network key")
        if found["firewall"]:
            print(f"This PC's firewall still keeps them out. To let them in:\n  {found['firewall']}")
    elif what == "reload":
        for one in line.ask(do="reload"):
            print(f"{one['name']:16} {one['error'] or 'on'}")
    elif what == "update" and "--kite" in rest:
        newer_kite(line)
    elif what == "update":
        for one in line.ask(do="state")["updates"]:
            found = line.ask(do="newer", engine=one["key"])
            if found["version"]:
                print(f"Getting {one['title']} {found['version']}, {gb(found['size'])}.")
                line.ask(do="update", engine=one["key"])
                print("Done. It is used from the next load on.")
            else:
                print(f"{one['title']} {found['now']} is up to date.")
        news = line.ask(do="newer_kite")
        print(f"Kite {news['version']} is out: {news['link']}\nTo install it: kite update --kite" if news["version"] else f"Kite {news['now']} is up to date too.")
