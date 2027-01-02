"""Pictures, music and speech: a made-up engine for each, with the real service and the real door."""

import asyncio
import base64
import io
import json
import struct
import unittest
import wave
from types import SimpleNamespace

from world import GB, World

from kite import addons, fits, getting, studio
from kite.addons import Kite, MediaSize, Way
from kite.common import write_json
from kite.http1 import Bad
from kite.manager import number

MAKER = r'''#!/usr/bin/python3
import base64, json, os, re, socket, sys, threading, time
def serve(line):
    data = b""
    while b"\r\n\r\n" not in data: data += line.recv(65536)
    head, _, body = data.partition(b"\r\n\r\n")
    length = re.search(rb"content-length: (\d+)", head, re.I)
    while length and len(body) < int(length[1]): body += line.recv(1 << 20)
    path, value = head.decode().split(" ")[1], {}
    if path == "/make":
        wish = json.loads(body)
        if "CRASH" in wish["prompt"]: os._exit(3)
        if "NEVER" in wish["prompt"]: value = {"error": {"message": "not that"}}
        else:
            time.sleep(wish.get("wait", 0))
            value = {"data": base64.b64encode(b"made of " + wish["prompt"].encode()).decode(), "card": os.path.exists("/sys"), "env": os.environ.get("QUIET", "")}
    elif path == "/hear":
        value = {"text": f"{len(body)} bytes.", "language": (re.search(rb'name="language"\r\n\r\n(\w+)', body) or [b"", b""])[1].decode()}
    text = json.dumps(value).encode()
    line.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\n\r\n" % len(text) + text); line.close()
s = socket.socket(socket.AF_UNIX); s.bind(sys.argv[1]); s.listen(50)
while True: threading.Thread(target=serve, args=(s.accept()[0],), daemon=True).start()
'''
ADDON = '''
import asyncio, base64
from kite.addons import MediaSize, Release, Way
GB = 1 << 30
def setup(kite):
    for makes, make in (("image", draw), ("music", draw), ("transcript", hear)):
        kite.engine("fake-" + makes, "Fake", Release("a/b", "v1", ["x-*.zip"], program="maker"), kinds=["fake-" + makes], llama=False, makes=makes, command=lambda files, socket, facts: [socket], make=make, env={"QUIET": "1"})
    def one(name, makes, ways, **more):
        kite.media(name, name.title(), makes, "fake-" + makes, [MediaSize("Q8", "Best", {"model": (f"a/{name}/{name}.gguf", 1000), "words": ("a/shared/words.gguf", 1000)}, ways)], **more)
    one("painter", "image", [Way(10 * GB)], rank=5000, likes=["1024x1024"], most=2048 * 2048, edits=1, licence="MIT")
    one("singer", "music", [Way(6 * GB)], rank=5000, most=100, usual=10)
    one("listener", "transcript", [Way(0, 1 << 20), Way(GB, 0, flags={"on": "card"})], rank=5000, languages=["en", "de"])
async def draw(job, link):
    wait = 2 if "SLOW" in job.wish.prompt else 0
    job.tell(0.5)
    if wait: await asyncio.sleep(wait)
    status, said = await link.ask("POST", "/make", {"prompt": job.wish.prompt})
    if "error" in said: raise link.refused(said)
    return [(base64.b64decode(said["data"]), "image/png")]
async def hear(job, link):
    for start, length, wav in job.wish.parts(30):
        status, said = await link.ask("POST", "/hear", form={"file": wav, "language": job.wish.language})
        job.hear(said["text"] + said["language"], start, start + length)
        job.tell((start + length) / job.wish.seconds)
'''


def sound(seconds, rate=16000, channels=1, quiet=()):
    """A WAV that hums, but for the seconds in `quiet`."""
    file = io.BytesIO()
    with wave.open(file, "wb") as out:
        out.setnchannels(channels), out.setsampwidth(2), out.setframerate(rate)
        for tenth in range(int(seconds * 10)):
            loud = 0 if any(since <= tenth / 10 < until for since, until in quiet) else 9000
            out.writeframes(struct.pack("<hh", loud, -loud) * (rate * channels // 20))
    return file.getvalue()


def form(**parts):
    """A form as curl sends it."""
    data = b"".join(b'--xx\r\nContent-Disposition: form-data; name="%s"%s\r\n\r\n%s\r\n' % (name.encode(), b'; filename="a"' if isinstance(value, bytes) else b"", value if isinstance(value, bytes) else str(value).encode())
                    for name, values in parts.items() for value in (values if isinstance(values, list) else [values])) + b"--xx--\r\n"
    return {"body": data, "Content_Type": "multipart/form-data; boundary=xx"}


PNG = b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR" + struct.pack(">II", 640, 320) + b"\0" * 9


class Making(World):
    models = ("glimmer",)
    addons = {"fake": ADDON}

    async def asyncSetUp(self):
        self.addCleanup(setattr, addons, "free_memory", addons.free_memory)
        addons.free_memory = lambda: 30 * GB        # whatever else this PC is doing
        await super().asyncSetUp()
        for makes in addons.MAKES:
            folder = self.paths.engines / f"fake-{makes}-v1"
            folder.mkdir()
            (folder / "maker").write_text(MAKER)
            (folder / "maker").chmod(0o755)
            write_json(folder / "kite.json", {"version": "v1", "program": "maker"})
        for name in ("painter", "singer", "listener", "shared"):
            file = self.paths.media / "a" / name / ("words.gguf" if name == "shared" else f"{name}.gguf")
            file.parent.mkdir(parents=True)
            file.write_bytes(b"x" * 1000)
        await self.kite.scan()

    def here(self):
        return {one.model.name for one in self.kite.running.values() if one.state == "ready"}

    async def draw(self, prompt="a kite", path="/v1/images/generations", **more):
        return await self.ask(path, {"prompt": prompt, **more})

    async def job(self, **body):
        status, job = await self.ask("/v1/images/generations", {"async": True, **body})
        self.assertEqual(status, 202)
        return job

    async def look(self, job):
        return (await self.ask(f"/v1/jobs/{job['id']}", method="GET"))[1]

    async def test_a_picture(self):
        status, found = await self.draw(model="painter", seed=7)
        self.assertEqual((status, base64.b64decode(found["data"][0]["b64_json"]), found["data"][0]["seed"], found["size"]), (200, b"made of a kite", 7, "1024x1024"))
        self.assertEqual(await self.ask("/v1/images/generations", {"prompt": "b"}, Accept="image/png"), (200, b"made of b"))
        self.assertIn("image/png", self.head)
        self.assertIn(self.kite.model("painter").id, self.kite.facts["each"])

    async def test_what_it_can_not_make(self):
        for body, word in (({"prompt": ""}, "prompt"), ({"prompt": "x", "size": "9x9"}, "1024x1024"), ({"prompt": "x", "size": "4096x4096"}, "million"), ({"prompt": "x", "n": 99}, "1 to 10"), ({"prompt": "x", "response_format": "url"}, "b64_json"),
                           ({"prompt": "x", "model": "glimmer-1.5"}, "doesn't make pictures"), ({"prompt": "NEVER"}, "not that")):
            status, found = await self.ask("/v1/images/generations", body)
            self.assertEqual(status, 400, body)
            self.assertIn(word, found["error"]["message"])
        status, found = await self.chat("painter")
        self.assertEqual(status, 400)
        self.assertIn("/v1/images/generations", found["error"]["message"])
        self.assertEqual(self.kite.crashes, {})

    async def test_changing_a_picture(self):
        status, found = await self.ask("/v1/images/edits", method="POST", **form(prompt="make it blue", image=PNG))
        self.assertEqual((status, found["size"]), (200, "1456x720"))         # as large as usual, and in the same shape
        self.assertEqual((await self.ask("/v1/images/edits", method="POST", **form(prompt="x", image=[PNG, PNG])))[0], 400)
        self.assertEqual((await self.ask("/v1/images/edits", method="POST", **form(prompt="x", image=b"GIF89a")))[0], 400)
        self.assertEqual((await self.draw(path="/v1/images/edits"))[0], 400)

    async def test_a_job(self):
        job = await self.job(prompt="SLOW one")
        self.assertEqual(job["kind"], "image")
        await asyncio.sleep(1)
        now = await self.look(job)
        self.assertEqual((now["status"], now["progress"]), ("running", 50))
        self.assertEqual((await self.ask(f"/v1/jobs/{job['id']}/content", method="GET"))[0], 409)
        while (now := await self.look(job))["status"] == "running":
            await asyncio.sleep(0.05)
        self.assertEqual((now["status"], now["progress"], now["count"]), ("completed", 100, 1))
        self.assertEqual(await self.ask(f"/v1/jobs/{job['id']}/content", method="GET"), (200, b"made of SLOW one"))
        self.assertEqual((await self.ask(f"/v1/jobs/{job['id']}", method="GET"))[0], 404)          # fetched, so nothing of it stays

    async def test_stopping_one(self):
        job, next_ = await self.job(prompt="SLOW"), await self.job(prompt="next")
        await asyncio.sleep(0.5)
        self.assertEqual((await self.ask(f"/v1/jobs/{job['id']}", method="DELETE"))[1]["status"], "cancelled")
        while (now := await self.look(next_))["status"] != "completed":
            self.assertNotIn(now["status"], ("failed", "cancelled"))
            await asyncio.sleep(0.05)

    async def test_one_that_ends_by_itself(self):
        status, found = await self.draw("CRASH")         # it is tried once more before the app hears of it
        self.assertEqual(status, 502)
        self.assertIn("stopped before it was done", found["error"]["message"])
        self.assertEqual((await self.draw())[0], 200)

    async def test_a_chat_is_never_cut_off(self):
        talking = asyncio.create_task(self.raw(self.request(body={"model": "glimmer-1.5", "messages": [{"role": "user", "content": "SLOW"}]})))
        await self.until(lambda: any(one.busy for one in self.kite.running.values()))
        self.assertEqual((await self.draw())[0], 200)
        self.assertTrue(talking.done())
        self.assertIn(b"[DONE]", talking.result())
        self.assertEqual(self.here(), {"painter"})

        job = await self.job(prompt="SLOW")              # and the other way round
        await asyncio.sleep(0.3)
        self.assertEqual((await self.chat("glimmer-1.5"))[0], 200)
        self.assertEqual((await self.look(job))["status"], "completed")
        self.assertEqual(self.here(), {"glimmer-1.5"})

    async def test_an_app_says_what_comes_after(self):
        self.assertEqual((await self.chat("glimmer-1.5"))[0], 200)
        status, found = await self.ask("/v1/settings", {"after": "back"})
        self.assertEqual((status, found["after"]), (200, "back"))
        self.assertEqual((await self.draw())[0], 200)
        await self.until(lambda: self.here() == {"glimmer-1.5"})
        self.assertEqual((await self.ask("/v1/settings", method="GET"))[1]["after"], "back")
        self.assertEqual((await self.ask("/v1/settings", {"after": "never"}))[0], 400)
        self.assertEqual((await self.ask("/v1/settings", {"network": True}))[0], 400)
        self.assertFalse(self.kite.settings["network"])

    async def test_freeing_the_card(self):
        await self.draw()
        await self.ask("/v1/audio/transcriptions", **form(file=sound(1)))
        self.assertEqual(self.here(), {"painter", "listener"})
        self.assertEqual((await self.ask("/v1/models/unload", {}))[1], {"unloaded": ["painter"]})
        self.assertEqual(self.here(), {"listener"})      # it has nothing of the card
        self.assertEqual((await self.ask("/v1/models/unload", {"model": "listener"}))[1], {"unloaded": ["listener"]})
        self.assertEqual((await self.ask("/v1/models/unload", {"model": "nobody"}))[0], 404)

    async def test_music(self):
        status, found = await self.ask("/v1/music/generations", {"prompt": "a song", "output_format": "wav"})
        self.assertEqual(status, 200, found)
        self.assertEqual((status, base64.b64decode(found["data"][0]["b64_json"]), found["seconds"]), (200, b"made of a song", 10))
        self.assertEqual((await self.ask("/v1/music/generations", {"prompt": "a song", "seconds": 1000}))[0], 400)

    async def test_speech_goes_past_the_card(self):
        self.assertEqual((await self.chat("glimmer-1.5"))[0], 200)
        job = await self.job(prompt="SLOW")
        await asyncio.sleep(0.1)
        status, found = await self.ask("/v1/audio/transcriptions", **form(file=sound(1), model="whisper-1", language="en-US"))
        self.assertEqual(status, 200)
        self.assertRegex(found["text"], r"^\d+ bytes\.en$")
        self.assertNotEqual((await self.look(job))["status"], "completed")
        self.assertEqual(next(one.need["total"] for one in self.kite.running.values() if one.model.name == "listener"), 0)

    async def test_speech_on_the_card(self):
        self.kite.change("listen", "card")
        await self.ask("/v1/audio/transcriptions", **form(file=sound(1)))
        self.assertEqual(next(one.need["total"] for one in self.kite.running.values()), GB)
        self.kite.change("listen", "processor")
        await self.until(lambda: not self.here())
        self.card.others, self.kite.settings["listen"] = [(1, 15 * GB + GB // 2)], "card"
        await self.ask("/v1/audio/transcriptions", **form(file=sound(1)))
        self.assertEqual(next(one.need["total"] for one in self.kite.running.values()), 0)     # the card has no room, and nobody else has to go for it

    async def test_a_long_recording(self):
        said = sound(70, quiet=[(25, 25.5), (50, 50.5)])
        status, found = await self.ask("/v1/audio/transcriptions", **form(file=said, response_format="verbose_json"))
        self.assertEqual([(round(one["start"]), round(one["end"])) for one in found["segments"]], [(0, 25), (25, 50), (50, 70)])
        status, text = await self.ask("/v1/audio/transcriptions", **form(file=said, stream="true"))
        events = [json.loads(line[6:]) for line in text.decode().split("\n") if line.startswith("data: ")]
        self.assertEqual("".join(one["delta"] for one in events[:-1]), events[-1]["text"])
        self.assertEqual(events[-1]["type"], "transcript.text.done")
        self.assertEqual((await self.ask("/v1/audio/transcriptions", **form(file=said, response_format="text")))[1].count(b"bytes"), 3)
        for more, code in (({"file": b"no sound"}, 400), ({}, 400), ({"file": said, "language": "xx"}, 400), ({"file": said, "model": "painter"}, 400)):
            self.assertEqual((await self.ask("/v1/audio/transcriptions", **form(**more)))[0], code)

    async def test_what_apps_see(self):
        rows = {row["id"]: row for row in (await self.ask("/v1/models", method="GET"))[1]["data"]}
        self.assertEqual({name: rows[name]["architecture"]["output_modalities"] for name in ("painter", "singer", "listener", "glimmer-1.5")}, {"painter": ["image"], "singer": ["audio"], "listener": ["transcription"], "glimmer-1.5": ["text"]})
        self.assertEqual(rows["painter"]["architecture"]["input_modalities"], ["text", "image"])
        self.assertEqual(self.here(), set())
        state = self.kite.state()
        self.assertEqual({one["name"]: one["makes"] for one in state["models"]}, {"painter": "image", "singer": "music", "listener": "transcript", "glimmer-1.5": ""})
        self.assertEqual(set(state["studio"]), set(addons.MAKES))
        self.assertEqual(self.kite.default().name, "glimmer-1.5")         # an app that names none wants to talk

    async def test_too_little_memory(self):
        media = self.kite.model("painter").media
        media.sizes[0].ways[:] = [Way(10 * GB, 20 * GB)]
        addons.free_memory = lambda: 5 * GB
        status, found = await self.draw()
        self.assertEqual(status, 503)
        self.assertIn("21.0 GB of normal memory", found["error"]["message"])

    async def test_removing_one_keeps_what_others_need(self):
        painter, media = self.kite.model("painter"), self.paths.media / "a"
        await self.kite._delete(painter)
        self.assertEqual(((media / "painter").exists(), (media / "shared/words.gguf").exists()), (False, True))
        for name in ("singer", "listener"):
            await self.kite._delete(self.kite.model(name))
        self.assertFalse((media / "shared").exists())

    async def test_nothing_stays(self):
        await self.draw("SECRETWORD in a picture")
        await self.ask("/v1/music/generations", {"prompt": "SECRETWORD", "lyrics": "SECRETWORD"})
        await self.ask("/v1/audio/transcriptions", **form(file=sound(1), prompt="SECRETWORD"))
        self.assertNotIn("SECRETWORD", json.dumps(self.kite.state()) + str(self.kite.inner))
        for file in self.root.rglob("*"):
            if file.is_file() and file.stat().st_size < 1 << 20:
                self.assertNotIn(b"SECRETWORD", file.read_bytes(), file)


class Parts(unittest.TestCase):
    def test_times_of_words(self):
        heard = [("Hello there. And now", 0, 3, [("Hello", 0.1, 0.5), ("there.", 0.5, 1.4), ("And", 1.5, 1.7), ("now", 1.7, 2)]), ("good bye", 3, 5, [("good", 4, 4.2), ("bye", 4.2, 4.6)])]
        self.assertEqual(studio.lines(heard), [(0.1, 1.4, "Hello there."), (1.5, 2, "And now"), (4, 4.6, "good bye")])
        wish = SimpleNamespace(format="srt", seconds=5, language="", words=False)
        self.assertTrue(studio.written(wish, heard).startswith("1\n00:00:00,100 --> 00:00:01,400\nHello there.\n\n2\n"))
        wish.format = "vtt"
        self.assertTrue(studio.written(wish, heard).startswith("WEBVTT\n\n00:00:00.100 --> 00:00:01.400\n"))
        self.assertEqual(studio.joined(["Good.", " Bye. ", ""]), "Good. Bye.")
        self.assertEqual(studio.joined(["你好。", "再见。"]), "你好。再见。")

    def test_cutting(self):
        for rate, channels in ((16000, 1), (44100, 2)):
            with wave.open(io.BytesIO(sound(95, rate, channels))) as file:
                samples = file.readframes(file.getnframes())
            cut = list(studio.parts(samples, rate, channels, 30))
            self.assertTrue(all(0 < length <= 30 for _, length, _ in cut))
            self.assertAlmostEqual(sum(length for _, length, _ in cut), 95, places=3)
            self.assertEqual(sum(len(wav) - 44 for *_, wav in cut), len(samples))

    def test_shapes(self):
        model = {"step": 16, "most": 2048 * 2048, "sizes": ["1024x1024"], "title": "It"}
        self.assertEqual(studio.shape("auto", model), (1024, 1024))
        self.assertEqual(studio.shape("1000x600", model), (992, 608))
        self.assertEqual(studio.shape(None, model, (3000, 1500)), (1456, 720))
        for wrong in ("big", "5000x5000", "2048x300"):
            self.assertRaises(Bad, studio.shape, wrong, model)

    def test_what_fits(self):
        def level(ways, card, free, card_total=16, total=64):
            return fits.judge_ways(ways, fits.PC(int(card * GB), free * GB, total * GB, card_total * GB))["level"]
        ways = [Way(12 * GB), Way(8 * GB, 6 * GB), Way(4 * GB, 10 * GB, slow=True)]
        self.assertEqual([level(ways, 13, 40), level(ways, 9, 40), level(ways, 9, 5), level(ways, 5, 20, 6), level(ways, 2, 20, 4)], ["fits", "fits", "tight", "slow", "large"])
        self.assertEqual(level([Way(0, 3 * GB)], 0, 20, 0), "fits")           # without a card at all
        self.assertIsNone(fits.judge_ways(ways, fits.PC(0, 20 * GB, 64 * GB, 0)))

    def test_what_is_advised(self):
        kite = Kite()
        for name, card, rank, advise in (("huge", 40, 9, True), ("odd", 8, 8, False), ("good", 12, 7, True), ("small", 4, 1, True)):
            kite.media(name, name, "image", "x", [MediaSize("Q8", "Best", {"model": ("a/b/c.gguf", 1)}, [Way(card * GB)])], rank=rank, advise=advise)
        self.assertEqual([getting.advised_media(kite.media_models, fits.PC(card * GB, 50 * GB, 64 * GB, (card + 1) * GB)) for card in (15, 7, 47)], ["good", "small", "huge"])
        self.assertRaises(ValueError, kite.media, "x", "x", "film", "x", [])
        self.assertRaises(ValueError, kite.media, "x", "x", "image", "x", [MediaSize("Q8", "Best", {"model": ("../b/c.gguf", 1)}, [Way(1)])])

    def test_versions(self):
        self.assertEqual([number(tag) for tag in ("b13712", "v0.9.9", "master-1352-400a530", "nightly")], [(13712,), (0, 9, 9), (1352,), ()])


if __name__ == "__main__":
    unittest.main()
