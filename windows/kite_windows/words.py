"""The few sentences in the window that are only true on Linux, and what is
true here. The tests and install.py stop when one of them isn't found."""

import shutil
from pathlib import Path

WORDS = {
    "Main.qml": {"Look at it in a terminal with: systemctl --user status kite": "To see why, type this in a terminal: kite serve"},
    "SettingsPage.qml": {
        "The programs that see it have no internet and can't write to the disk; Linux makes sure of that. Kite goes online only to":
            "But Windows may move parts of a chat to its page file, and Kite's programs aren't locked in here as they are on Linux. Kite goes online only to",
        "This PC's firewall still keeps them out. Run this in a terminal to let them in:": "Windows' firewall still keeps them out. Switch this off and on again and say yes when Windows asks, or type:",
        "such as ~/gguf": "such as D:\\\\models",
    },
    "Connect.qml": {     # PowerShell's own way; it has curl too, but breaks the quotes in what it is given
        '''"": "curl " + base + "/chat/completions --json '" + JSON.stringify({ "model": name, "messages": [{ "role": "user", "content": "Say hello" }] }) + "'",''':
            '''"": "(irm " + base + "/chat/completions -Method Post -ContentType application/json -Body '" + JSON.stringify({ "model": name, "messages": [{ "role": "user", "content": "Say hello" }] }) + "').choices.message.content",''',
        "Try it in a terminal": "Try it in PowerShell",
    },
}


def qml_folder():
    import kite
    return Path(kite.__file__).resolve().parent.parent / "window/qml"


def put_in(folder):
    """Changes them in a copy of the window's files."""
    for name, those in WORDS.items():
        file = Path(folder) / name
        text = file.read_text(encoding="utf-8")
        for linux, windows in those.items():
            if text.count(linux) != 1:
                raise SystemExit(f"{name} doesn't say this any more, so what Windows says needs another look: {linux}")
            text = text.replace(linux, windows)
        file.write_text(text, encoding="utf-8")


def copy(source, to):
    shutil.copytree(source, to, dirs_exist_ok=True)
    put_in(to)
