"""Runs a program locked in: no network, no files but the ones it is shown,
nothing it can write to except one folder in memory. Linux enforces it, so it
holds whatever the program does."""

import glob
from pathlib import Path


def wrap(command, read=(), write=(), card=False, network=False, tmp=True, env=None, chdir=None):
    """The command line that runs `command` inside bubblewrap.

    `read` and `write` are paths, or (outside, inside) pairs. It must be started
    from the main thread: --die-with-parent follows the thread that did.
    """
    line = ["/usr/bin/bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--clearenv"]
    if network:
        line += ["--share-net", "--ro-bind-try", "/etc/resolv.conf", "/etc/resolv.conf", "--ro-bind-try", "/etc/ssl", "/etc/ssl",
                 "--ro-bind-try", "/etc/ca-certificates", "/etc/ca-certificates", "--ro-bind-try", "/etc/nsswitch.conf", "/etc/nsswitch.conf",
                 "--ro-bind-try", "/etc/hosts", "/etc/hosts", "--ro-bind-try", "/run/systemd/resolve", "/run/systemd/resolve"]
    line += ["--ro-bind", "/usr", "/usr", "--symlink", "usr/lib", "/lib", "--symlink", "usr/lib", "/lib64", "--symlink", "usr/bin", "/bin",
             "--ro-bind-try", "/etc/ld.so.cache", "/etc/ld.so.cache", "--proc", "/proc", "--dev", "/dev"]
    if card:
        for node in sorted(glob.glob("/dev/nvidia*")):
            line += ["--dev-bind-try", node, node]
        line += ["--ro-bind-try", "/sys", "/sys"]
    if tmp:
        line += ["--tmpfs", "/tmp"]
    for option, paths in (("--ro-bind", read), ("--bind", write)):
        for path in paths:
            outside, inside = path if isinstance(path, tuple) else (path, path)
            line += [option, str(outside), str(inside)]
    line += ["--remount-ro", "/"] + ([] if tmp else ["--remount-ro", "/dev"])
    surroundings = {"PATH": "/usr/bin", "LANG": "C.UTF-8", "HOME": "/tmp" if tmp else "/", "GGML_NO_BACKTRACE": "1", **(env or {})}
    for name, value in surroundings.items():
        line += ["--setenv", name, str(value)]
    if chdir:
        line += ["--chdir", str(chdir)]
    return line + ["--"] + [str(word) for word in command]


def limits():
    """What Linux really applies to this program and all it starts."""
    import resource
    swap = None
    try:
        group = Path("/proc/self/cgroup").read_text().strip().split("::", 1)[1]
        swap = Path("/sys/fs/cgroup" + group + "/memory.swap.max").read_text().strip()
    except (OSError, IndexError):
        pass
    return {"no_dumps": resource.getrlimit(resource.RLIMIT_CORE)[1] == 0, "no_swap": swap == "0" or not swaps()}


def swaps():
    try:
        return len(Path("/proc/swaps").read_text().splitlines()) > 1
    except OSError:
        return True


def works():
    """A sentence when programs can't be locked in on this PC, or nothing."""
    import subprocess
    try:
        done = subprocess.run(wrap(["/usr/bin/true"]), capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError) as error:
        return str(error)
    return "" if done.returncode == 0 else (done.stderr.strip() or "bubblewrap failed")


def nice(command):
    """For long work on the side: it gets what nothing else wants."""
    return ["/usr/bin/nice", "-n", "15", "/usr/bin/ionice", "-c", "3"] + command

