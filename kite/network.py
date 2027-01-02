"""Other devices: this PC's address on the home network, and whether its
firewall lets them through."""

import ipaddress
import re
import socket
from pathlib import Path

HOME = [ipaddress.ip_network(block) for block in ("192.168.0.0/16", "10.0.0.0/8", "172.16.0.0/12")]
TAILSCALE = ipaddress.ip_network("100.64.0.0/10")      # a private network over the internet. Some providers give these addresses to their customers too
UFW = Path("/etc/ufw")


def address():
    """Where other devices find this PC, or nothing. Asks Linux only; nothing is sent."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as test:
        try:
            test.connect(("192.0.2.1", 9))
            found = test.getsockname()[0]
        except OSError:
            return ""
    return "" if ipaddress.ip_address(found).is_loopback else found


def names():
    """What other devices may call this PC. Nobody can own these on the internet."""
    name = socket.gethostname().lower().partition(".")[0]
    return [name + end for end in ("", ".local", ".lan", ".home.arpa")] if name else []


def near(peer, key=""):
    """Whether a connection comes from this PC or a private network, not the internet. From Tailscale only when others need the key."""
    peer = ipaddress.ip_address(peer)
    return peer.is_private or bool(key) and peer in TAILSCALE


def opening(port, here, ufw=UFW):
    """The command that lets other devices through ufw, or nothing if they get
    through already or it can't be told."""
    try:
        if not re.search(r"^ENABLED=yes", (ufw / "ufw.conf").read_text(), re.MULTILINE):
            return ""
        rules = (ufw / "user.rules").read_text()
        for line in re.findall(r"^### tuple ### (.*)", rules, re.MULTILINE):
            action, kind, ports, to, _, _, way, *_ = line.split()
            if action in ("allow", "limit") and kind in ("tcp", "any") and re.match(r"in(_|$)", way) and _among(port, ports) and ipaddress.ip_address(here) in ipaddress.ip_network(to):
                return ""
    except (OSError, ValueError):
        return ""
    block = next((str(block) for block in HOME if ipaddress.ip_address(here) in block), "any")
    return f"sudo ufw allow from {block} to any port {port} proto tcp"


def _among(port, ports):
    for part in ports.split(","):
        first, _, last = part.partition(":")
        if part == "any" or int(first) <= port <= int(last or first):
            return True
    return False
