"""Other devices: only when the user wants it, and never the internet."""

import asyncio
import json
import tempfile
import unittest
from pathlib import Path

from world import World

from kite import network

HERE = network.address()


class OtherDevices(World):
    models = ("small",)

    async def from_outside(self, **headers):
        """Asks at this PC's address on the network, as another device does."""
        try:
            reader, writer = await asyncio.open_connection(HERE, self.kite.port)
        except OSError:
            return None
        writer.write(self.request("/v1/models", method="GET", **{"Host": f"{HERE}:{self.kite.port}", **headers}))
        answer = await reader.read(-1)
        writer.close()
        return int(answer.split(b" ")[1]) if answer else 0

    async def turn(self, on):
        self.kite.change("network", on)
        await self.until(lambda: self.kite.wide == on and self.kite.door_state == "open")

    @unittest.skipUnless(HERE, "this PC is on no network")
    async def test_on_and_off(self):
        self.assertIsNone(await self.from_outside())
        status, found = await self.ask("/v1/models", method="GET", Host=f"{HERE}:{self.kite.port}")
        self.assertEqual(status, 403)
        self.assertIn("turn on Other devices", found["error"]["message"])
        port = self.kite.port

        await self.turn(True)
        self.assertEqual((self.kite.port, self.kite.port_trouble), (port, ""))
        self.assertEqual(await self.from_outside(), 200)
        self.assertEqual((await self.chat("tiny-thinker-1b"))[0], 200)
        self.assertEqual(self.kite.state()["network"]["address"], f"http://{HERE}:{port}/v1")
        self.assertTrue(json.loads(self.paths.settings.read_text())["network"])
        for name in network.names():
            self.assertEqual(await self.from_outside(Host=f"{name}:{port}"), 200, name)
        # Web pages stay out, also one that gives its own name this PC's address.
        for headers in ({"Host": f"example.com:{port}"}, {"Host": f"{network.names()[0]}.example.com:{port}"}, {"Host": HERE}, {"Host": f":{port}"},
                        {"Host": f"{HERE}.example.com:{port}"}, {"Origin": "https://example.com"}, {"Origin": f"http://{HERE}:3000"}, {"Sec-Fetch-Site": "cross-site"}):
            self.assertEqual(await self.from_outside(**headers), 403, headers)

        await self.turn(False)
        self.assertIsNone(await self.from_outside())
        self.assertEqual((await self.chat("tiny-thinker-1b"))[0], 200)

    @unittest.skipUnless(HERE, "this PC is on no network")
    async def test_a_key_for_other_devices(self):
        await self.turn(True)
        self.kite.change("key", True)
        key = self.kite.state()["network"]["key"]
        self.assertGreaterEqual(len(key), 20)
        self.assertEqual(json.loads(self.paths.settings.read_text())["key"], key)

        async def settles(status, **headers):
            for _ in range(50):
                if (found := await self.from_outside(**headers)) == status:
                    break
                await asyncio.sleep(0.02)
            self.assertEqual(found, status, headers)
        await settles(401)
        for headers in ({"Authorization": f"Bearer {key}x"}, {"Authorization": key}, {"Authorization": "Bearer "}, {"Authorization": f"Basic {key}"}, {"X-Api-Key": "ü"}, {"X-Api-Key": ""}):
            self.assertEqual(await self.from_outside(**headers), 401, headers)
        for headers in ({"Authorization": f"Bearer {key}"}, {"authorization": f"bearer {key}"}, {"X-Api-Key": key}):
            self.assertEqual(await self.from_outside(**headers), 200, headers)
        self.assertEqual((await self.chat("tiny-thinker-1b"))[0], 200)              # this PC needs none
        self.assertEqual((await self.chat("tiny-thinker-1b"))[1]["headers"].get("authorization"), None)
        # A chat is refused before a model is loaded for it.
        await self.kite.unload()
        reader, writer = await asyncio.open_connection(HERE, self.kite.port)
        writer.write(self.request(body={"model": "tiny-thinker-1b"}, Host=f"{HERE}:{self.kite.port}"))
        self.assertIn(b"401", (await reader.read(-1)).split(b"\r\n")[0])
        writer.close()
        self.assertEqual(self.kite.running, {})

        self.kite.change("key", "new")
        other = self.kite.settings["key"]
        self.assertNotEqual(other, key)
        await settles(401, Authorization=f"Bearer {key}")
        await settles(200, Authorization=f"Bearer {other}")
        self.kite.change("key", False)
        await settles(200)

    async def test_a_loaded_model_stays(self):
        await self.chat("tiny-thinker-1b")
        [one] = self.kite.running.values()
        await self.turn(True)
        self.assertEqual((await self.chat("tiny-thinker-1b"))[0], 200)
        self.assertEqual(list(self.kite.running.values()), [one])


class Rules(unittest.TestCase):
    def test_who_is_near(self):
        for peer, near in (("127.0.0.1", True), ("192.168.1.9", True), ("10.1.2.3", True), ("172.17.0.2", True), ("8.8.8.8", False), ("172.32.0.1", False), ("192.169.1.1", False)):
            self.assertEqual(network.near(peer), near, peer)
            self.assertEqual(network.near(peer, "key"), near, peer)
        for peer, near in (("100.64.0.1", True), ("100.101.102.103", True), ("100.127.255.254", True), ("100.63.255.255", False), ("100.128.0.1", False)):      # Tailscale's, and those beside them
            self.assertEqual((network.near(peer), network.near(peer, "key")), (False, near), peer)

    def test_the_firewall(self):
        shut = "sudo ufw allow from 192.168.0.0/16 to any port 8085 proto tcp"
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            self.assertEqual(network.opening(8085, "192.168.1.20", folder), "")    # no ufw
            for enabled, rule, said in (("no", "", ""), ("yes", "", shut),
                                        ("yes", "allow tcp 8085 0.0.0.0/0 any 192.168.1.0/24 in", ""),
                                        ("yes", "allow tcp 8085 192.168.1.20 any 192.168.0.0/16 in_enp7s0 comment=4b", ""),
                                        ("yes", "allow any 8000:9000 0.0.0.0/0 any 0.0.0.0/0 in", ""),
                                        ("yes", "allow udp 8085 0.0.0.0/0 any 0.0.0.0/0 in", shut),
                                        ("yes", "deny tcp 8085 0.0.0.0/0 any 0.0.0.0/0 in", shut),
                                        ("yes", "allow tcp 8085 0.0.0.0/0 any 0.0.0.0/0 out", shut),
                                        ("yes", "allow tcp 8085 172.17.0.1 any 0.0.0.0/0 in", shut),
                                        ("yes", "allow tcp 53,8081 0.0.0.0/0 any 0.0.0.0/0 in", shut)):
                (folder / "ufw.conf").write_text(f"ENABLED={enabled}\n")
                (folder / "user.rules").write_text(f"*filter\n### tuple ### {rule}\n" if rule else "*filter\n")
                self.assertEqual(network.opening(8085, "192.168.1.20", folder), said, rule)
