"""Windows' firewall: whether it lets other devices reach Kite, and the question to let them."""

import ipaddress
import os
import re
import sys
import time

from kite import network

from . import api

RULES = r"SYSTEM\CurrentControlSet\Services\SharedAccess\Parameters\FirewallPolicy"
_last = (0.0, None, "")


def rules():
    """(whether it is on, its rules). Every user may read these."""
    import winreg
    on, found = False, []
    for profile in ("StandardProfile", "PublicProfile"):
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, rf"{RULES}\{profile}") as key:
                on = on or bool(winreg.QueryValueEx(key, "EnableFirewall")[0])
        except OSError:
            pass
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, rf"{RULES}\FirewallRules") as key:
            for at in range(winreg.QueryInfoKey(key)[1]):
                found.append(str(winreg.EnumValue(key, at)[1]))
    except OSError:
        pass
    return on, found


def verdict(port, program, on, found):
    """"" when others get through, "add" when no rule lets them, "block" when one keeps this program out."""
    if not on:
        return ""
    allowed = False
    for rule in found:
        facts = {}
        for name, is_, value in (part.partition("=") for part in rule.split("|")):
            if is_:
                facts.setdefault(name.lower(), []).append(value)
        one = {name: values[0] for name, values in facts.items()}
        app = os.path.expandvars(one.get("app", "")).lower()
        if one.get("active", "").upper() != "TRUE" or one.get("dir", "").lower() != "in" or one.get("protocol", "6") != "6" or app not in ("", program.lower()):
            continue
        if one.get("action", "").lower() == "block" and app and _among(port, facts.get("lport")):
            return "block"
        # One for only some kinds of network may not count for the one this PC is on.
        if one.get("action", "").lower() == "allow" and "profile" not in facts and "svc" not in facts and _among(port, facts.get("lport")):
            allowed = True
    return "" if allowed else "add"


def _among(port, places):
    if places is None:
        return True
    for place in places:
        if found := re.fullmatch(r"(\d+)(?:-(\d+))?", place):
            if int(found[1]) <= port <= int(found[2] or found[1]):
                return True
    return False


def opening(port, here):
    """What to type to let other devices in, or nothing if they get through already."""
    global _last
    if time.monotonic() - _last[0] > 5 or _last[1] != port:
        _last = (time.monotonic(), port, "kite network on" if verdict(port, sys.executable, *rules()) else "")
    return _last[2]


def commands(port, here, program, how):
    block = next((str(block) for block in network.HOME if here and ipaddress.ip_address(here) in block), "LocalSubnet")
    lines = [f'netsh advfirewall firewall delete rule name=all dir=in program="{program}"'] if how == "block" else []
    lines += ['netsh advfirewall firewall delete rule name="Kite"', f'netsh advfirewall firewall add rule name="Kite" dir=in action=allow protocol=TCP localport={port} remoteip={block}']
    return " & ".join(lines)


def let_in(port, here):
    """Has Windows ask the user. Slow: it waits for the answer."""
    global _last
    if how := verdict(port, sys.executable, *rules()):
        api.as_admin("cmd.exe", f'/d /s /c "{commands(port, here, sys.executable, how)}"')
    _last = (0.0, None, "")
