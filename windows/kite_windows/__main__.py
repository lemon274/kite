"""kite on Windows: opens the window, or does one thing from the terminal."""

import io
import os
import sys
import time

from . import put_in_place, start


def main(arguments):
    put_in_place()
    from kite import cli
    cli.Line, cli.window = _line(cli.Line), window
    cli.HELP = cli.HELP.replace("kite serve               run Kite without its window, until Ctrl+C",
                                "kite stop                end what runs of Kite besides its window\nkite serve               run Kite without its window, until Ctrl+C")
    what = arguments[0] if arguments else "open"
    if sys.stdout and sys.stdout.isatty():
        os.system("")             # Windows' older terminals only understand \033 after this
    if what == "serve":
        from .service import run
        return run(while_open="--while-open" in arguments)
    if what == "background":
        from .service import background
        return background()
    if what == "stop":
        try:
            line = cli.Line(wake=False)
        except SystemExit:
            return print("Kite's service isn't running.")
        line.ask(do="end")
        while running():
            time.sleep(0.1)
        return print("Kite's service has ended.")
    cli.main(arguments)


def running():
    from kite.common import Paths
    try:
        open(Paths().control, "r+b", buffering=0).close()
        return True
    except FileNotFoundError:
        return False
    except OSError:              # it is there, but busy
        return True


class Pipe:
    def __init__(self, path):
        self.raw = open(path, "r+b", buffering=0)
        self.reader = io.BufferedReader(self.raw, 1 << 16)

    def write(self, data):
        self.raw.write(data)

    def flush(self):
        pass

    def readline(self):
        return self.reader.readline()


def _line(Linux):
    class Line(Linux):
        def __init__(self, wake=True):
            from kite.common import Paths
            path = Paths().control
            for attempt in range(150 if wake else 3):
                try:
                    self.file = Pipe(path)
                    return
                except OSError:
                    if attempt % 20 == 0 and wake and not os.environ.get("KITE_ROOT"):
                        start("background")
                    time.sleep(0.1)
            raise SystemExit("Kite's service doesn't start. To see why: kite serve")
    return Line


def window(arguments):
    if sys.executable.lower().endswith("pythonw.exe") or os.environ.get("OMARCHY_LOOK_SCREENSHOT"):
        from .window import run
        raise SystemExit(run(arguments))
    start("open", *arguments)


if __name__ == "__main__":
    main(sys.argv[1:])
