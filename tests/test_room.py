"""Room on the card for whoever asks: with pretend engines that really run out of it, and may not recover from that."""

import asyncio
import json
import unittest

import world
from world import GB, World, manager_module

from kite import addons, network, studio
from kite.common import write_json

# It holds a part of what it was told it may take, and wants the rest for each job. What is free stands in its model's file,
# where the card below writes it. `worse`: how much more than anybody knows a job takes, for each way of running it.
MAKER = r'''#!/usr/bin/python3
import base64, json, os, re, socket, sys, threading, time
GB = 1 << 30
place, model, card, rests = sys.argv[1], sys.argv[2], float(sys.argv[3]), float(sys.argv[4])
def about():
    while True:
        try: return json.load(open(model))
        except ValueError: time.sleep(0.01)
if str(card) in about().get("no_start", []):
    print("ggml_backend_cuda_buffer_type_alloc_buffer: CUDA error: out of memory"); sys.exit(1)
broken = False
def serve(line):
    global broken
    data = b""
    while b"\r\n\r\n" not in data: data += line.recv(65536)
    head, _, body = data.partition(b"\r\n\r\n")
    length = re.search(rb"content-length: (\d+)", head, re.I)
    while length and len(body) < int(length[1]): body += line.recv(1 << 20)
    path, value = head.decode().split(" ")[1], {}
    if path == "/make":
        now, prompt = about(), json.loads(body)["prompt"]
        if "SLOW" in prompt: time.sleep(1.5)
        if "CRASH" in prompt: os._exit(3)
        if "VAGUE" in prompt: value = {"error": {"code": "generation_failed", "message": "generate_image returned no results"}}
        elif broken: value = {"error": {"message": "ace_music.decoder releasable allocation requires an unallocated, owned graph set"}}
        elif card * GB - rests * GB + now.get("worse", {}).get(str(card), 0) * GB > now["free"]:
            broken = True
            value = {"error": {"message": "cannot allocate graph activation workspace"}}
        else: value = {"data": base64.b64encode(b"%g: " % card + prompt.encode()).decode()}
    elif path == "/hear": value = {"text": "on the card" if card else "on the processor"}
    text = json.dumps(value).encode()
    line.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\n\r\n" % len(text) + text); line.close()
s = socket.socket(socket.AF_UNIX); s.bind(place); s.listen(50)
while True: threading.Thread(target=serve, args=(s.accept()[0],), daemon=True).start()
'''
ADDON = '''
import base64
from kite.addons import MediaSize, Release, Way
GB = 1 << 30
def setup(kite):
    def one(name, makes, rests, *ways):
        kite.engine("fake-" + name, "Fake", Release("a/b", "v1", ["x-*.zip"], program="maker"), kinds=[name], llama=False, makes=makes, make=hear if makes == "transcript" else draw,
                    command=lambda files, socket, facts: [socket, files["model"], facts["card"], float(facts["card"]) * rests])
        kite.media(name, name.title(), makes, name, [MediaSize("Q8", "Best", {"model": (f"a/{name}/{name}.gguf", 1000)}, [Way(int(card * GB), flags={"card": str(float(card))}) for card in ways])],
                   rank=5000, **({"likes": ["1024x1024"], "most": 2048 * 2048} if makes == "image" else {"most": 100, "usual": 10} if makes == "music" else {"languages": ["en"]}))
    one("painter", "image", 0.9, 10)
    one("singer", "music", 0.6, 9, 6.5, 5)
    one("listener", "transcript", 0.6, 0, 3)
async def draw(job, link):
    status, said = await link.ask("POST", "/make", {"prompt": job.wish.prompt})
    if "error" in said: raise link.refused(said)
    return [(base64.b64decode(said["data"]), "audio/wav")]
async def hear(job, link):
    job.hear((await link.ask("POST", "/hear", {}))[1]["text"], 0, 1)
'''
RESTS = {"painter": 0.9, "singer": 0.6, "listener": 0.6}


class Card(world.FakeCard):
    """What makes things has only a part of its room while it rests, as ACE Music does."""
    about = {}          # what the engines find in their files besides

    async def look(self):
        self.programs = list(self.others)
        for one in self.manager.running.values() if self.manager else ():
            if one.inside and one.state != "gone" and one.need["total"]:
                self.programs.append((one.inside, int(float(one.flags["card"]) * GB * RESTS[one.model.name]) if "card" in one.flags else one.need["total"]))
        self.free = max(0, self.total - sum(used for _, used in self.programs))
        if self.manager:
            for file in self.manager.paths.media.rglob("*.gguf"):
                file.write_text(json.dumps({"free": self.free, **self.about}))      # in its place: the engines have it open
        return self


class Room(World):
    models = ("dory", "small")
    settings = {"after": "stay"}

    async def asyncSetUp(self):
        self.addCleanup(setattr, addons, "free_memory", addons.free_memory)
        addons.free_memory = lambda: 30 * GB
        self.addCleanup(setattr, world, "FakeCard", world.FakeCard)
        world.FakeCard = Card
        self.addCleanup(setattr, manager_module, "program", manager_module.program)
        manager_module.program = lambda pid: ("", "Blender")
        await super().asyncSetUp()
        for name in RESTS:
            folder = self.paths.engines / f"fake-{name}-v1"
            folder.mkdir()
            (folder / "maker").write_text(MAKER)
            (folder / "maker").chmod(0o755)
            write_json(folder / "kite.json", {"version": "v1", "program": "maker"})
            file = self.paths.media / "a" / name / f"{name}.gguf"
            file.parent.mkdir(parents=True)
            file.write_text(json.dumps({"free": 16 * GB}))
        await self.kite.scan()

    addons = {"fake": ADDON}

    def here(self):
        return {one.model.name for one in self.kite.running.values() if one.state == "ready"}

    async def sing(self, prompt="a song", **more):
        """(status, what was made or the error)"""
        status, found = await self.ask("/v1/music/generations", {"prompt": prompt, "output_format": "wav", **more}, Accept="audio/wav")
        return status, found["error"] if isinstance(found, dict) else found

    async def draw(self, prompt="a kite"):
        status, found = await self.ask("/v1/images/generations", {"prompt": prompt}, Accept="image/png")
        return status, found["error"] if isinstance(found, dict) else found

    async def finished(self, job):
        while (now := (await self.ask(f"/v1/jobs/{job['id']}", method="GET"))[1])["status"] not in ("completed", "failed"):
            await asyncio.sleep(0.05)
        return now

    # ------------------------------------------ one that grows while it works

    async def test_a_resting_model_gets_its_room_back(self):
        """What happened: a picture after a song, which fits beside it while it rests, and then another song."""
        self.assertEqual(await self.sing(), (200, b"9: a song"))
        self.assertEqual((await self.draw())[0], 200)
        self.assertEqual(self.here(), {"singer", "painter"})
        self.assertEqual(await self.sing(), (200, b"9: a song"))
        self.assertEqual((self.here(), self.kite.count), ({"singer"}, 2))        # the other one left, and this one stayed as it was
        self.assertEqual((await self.sing())[0], 200)
        self.assertEqual(self.kite.count, 2)

    async def test_with_room_for_both_nobody_leaves(self):
        await self.chat("tiny-thinker-1b")
        for _ in range(2):
            self.assertEqual((await self.sing())[0], 200)
        self.assertEqual((self.here(), self.kite.count), ({"tiny-thinker-1b", "singer"}, 2))

    async def test_a_chat_makes_way_and_comes_back(self):
        self.kite.settings["after"] = "back"
        await self.sing()
        await self.chat("dory-2.0")
        self.assertEqual(self.here(), {"singer", "dory-2.0"})                    # it fits beside one that rests
        self.assertEqual(await self.sing(), (200, b"9: a song"))
        self.assertEqual(self.here(), {"singer"})
        await self.until(lambda: "dory-2.0" in self.here())

    async def test_a_chat_is_finished_first(self):
        await self.sing()
        talking = asyncio.create_task(self.raw(self.request(body={"model": "dory-2.0", "messages": [{"role": "user", "content": "SLOW"}]})))
        await self.until(lambda: any(one.busy for one in self.kite.running.values()))
        self.assertEqual((await self.sing())[0], 200)
        self.assertTrue(talking.done())
        self.assertIn(b"[DONE]", talking.result())

    async def test_nobody_takes_the_room_of_one_at_work(self):
        await self.sing()
        singing = asyncio.create_task(self.sing("SLOW"))
        await self.until(lambda: any(one.busy for one in self.kite.running.values()))
        status, _ = await self.chat("dory-2.0")          # there is room at this moment, but the song will need it
        self.assertEqual((status, singing.done(), (await singing)[0]), (200, True, 200))

    async def test_speech_goes_to_the_processor_rather_than_send_anybody_away(self):
        from test_studio import form, sound
        self.kite.settings["listen"] = "card"

        async def hear():
            return (await self.ask("/v1/audio/transcriptions", **form(file=sound(1))))[1]["text"]
        self.assertEqual(await hear(), "on the card")
        self.card.others = [(1, 14 * GB)]
        self.assertEqual(await hear(), "on the processor")
        self.assertEqual(self.here(), {"listener"})

    # ----------------------------------------------- one that gets no memory

    async def test_once_more_with_the_card_to_itself(self):
        self.card.total, self.card.about = 12 * GB, {"worse": {"9.0": 2}}
        await self.chat("tiny-thinker-1b")
        status, job = await self.ask("/v1/music/generations", {"prompt": "a song", "output_format": "wav", "async": True})
        now = await self.finished(job)
        self.assertEqual((now["status"], now["error"]), ("completed", None))
        self.assertEqual((await self.ask(f"/v1/jobs/{job['id']}/content", method="GET"))[1], b"9: a song")     # as good as before, now that it is alone
        self.assertEqual((self.here(), self.kite.count, self.kite.troubles), ({"singer"}, 3, {}))

    async def test_once_more_with_less(self):
        self.card.about = {"worse": {"9.0": 20}}
        self.assertEqual(await self.sing(), (200, b"6.5: a song"))
        self.assertEqual(self.kite.count, 2)
        await self.kite.unload()
        self.kite.tight.clear()
        await self.chat("tiny-thinker-1b")
        self.assertEqual(await self.sing(), (200, b"6.5: a song"))               # also when another one leaves first, and that isn't enough
        self.assertEqual(self.kite.count, 6)
        await self.kite.unload()
        self.assertEqual(await self.sing(), (200, b"6.5: a song"))               # it knows by now
        self.assertEqual(self.kite.count, 7)
        await self.kite.unload()
        self.card.total, self.card.about = 24 * GB, {}
        self.assertEqual(await self.sing(), (200, b"9: a song"))                 # with more room it is worth a try

    async def test_the_chat_comes_back_after_that_too(self):
        self.kite.settings["after"] = "back"
        for worse, status in ((2, 200), (20, 503)):
            self.card.total, self.card.about = 12 * GB, {"worse": {"9.0": worse, "6.5": worse, "5.0": worse}}
            await self.chat("tiny-thinker-1b")
            self.assertEqual((await self.sing())[0], status)
            self.assertNotIn("tiny-thinker-1b", self.here())
            await self.until(lambda: "tiny-thinker-1b" in self.here())
            await self.kite.unload()

    async def test_when_nothing_helps(self):
        self.card.others, self.card.about = [(1, 3 * GB)], {"worse": {"9.0": 20, "6.5": 20, "5.0": 20}}
        status, error = await self.sing()
        self.assertEqual((status, error["code"], error["type"]), (503, "card_full", "server_error"))
        self.assertEqual(error["message"], "Singer can't make this: the graphics card is too full for it. Blender is using 3.0 GB of it. Close what uses the card, or choose a smaller size.")
        self.assertEqual((self.here(), self.kite.count), (set(), 3))             # the broken one doesn't wait for the next
        status, job = await self.ask("/v1/music/generations", {"prompt": "a song", "async": True})
        now = await self.finished(job)
        self.assertEqual((now["status"], now["error"]["code"]), ("failed", "card_full"))
        self.assertNotIn("alloc", now["error"]["message"])
        self.assertEqual((await self.ask(f"/v1/jobs/{job['id']}/content", method="GET"))[1]["error"]["code"], "card_full")
        self.card.about = {}
        self.assertEqual((await self.sing())[0], 200)

    async def test_it_does_not_even_start(self):
        self.card.about = {"no_start": ["9.0"]}
        await self.chat("tiny-thinker-1b")
        self.assertEqual(await self.sing(), (200, b"6.5: a song"))
        self.assertEqual((self.here(), self.kite.troubles, self.kite.crashes), ({"singer"}, {}, {}))
        await self.kite.unload()
        self.card.about = {"no_start": ["9.0", "6.5", "5.0"]}
        status, error = await self.sing()
        self.assertEqual((status, error["code"]), (503, "card_full"))
        self.assertIn("didn't load. The graphics card is too full for it.", error["message"])

    async def test_an_engine_that_does_not_say_why(self):
        status, error = await self.draw("VAGUE")         # there was room, so it isn't said to be the card
        self.assertEqual((status, error["code"]), (502, 502))
        self.assertNotIn("generate_image", error["message"])
        self.card.others = [(1, 8 * GB)]
        status, error = await self.draw("VAGUE")
        self.assertEqual((status, error["code"]), (503, "card_full"))
        self.assertIn("Blender is using 8.0 GB", error["message"])

    async def test_another_program_has_the_card(self):
        self.card.others = [(1, 14 * GB)]
        for ask in (self.sing, lambda: self.chat("dory-2.0")):
            status, found = await ask()
            error = found.get("error", found)
            self.assertEqual((status, error["code"]), (503, "card_full"))
            self.assertIn("Blender is using 14.0 GB", error["message"])

    @unittest.skipUnless(network.address(), "this PC is on no network")
    async def test_all_of_it_from_another_device(self):
        self.kite.change("network", True)
        await self.until(lambda: self.kite.wide and self.kite.door_state == "open")

        async def post(path, body):
            reader, writer = await asyncio.open_connection(network.address(), self.kite.port)
            writer.write(self.request(path, body, Host=f"{network.address()}:{self.kite.port}", Accept="audio/wav"))
            answer = await reader.read(-1)
            writer.close()
            head, _, rest = answer.partition(b"\r\n\r\n")
            return int(head.split(b" ")[1]), rest
        song = {"prompt": "a song", "output_format": "wav"}
        self.assertEqual((await post("/v1/music/generations", song))[0], 200)
        self.assertEqual((await post("/v1/images/generations", {"prompt": "a kite"}))[0], 200)
        self.assertEqual(await post("/v1/music/generations", song), (200, b"9: a song"))
        self.assertEqual(self.here(), {"singer"})
        self.card.about = {"worse": {"9.0": 20}}
        self.assertEqual(await post("/v1/music/generations", song), (200, b"6.5: a song"))
        self.assertEqual((await post("/v1/models/unload", {}))[0], 403)          # that stays with this PC


class Words(unittest.TestCase):
    def test_how_engines_say_it(self):
        for said in ("cannot allocate graph activation workspace", "ace_music.decoder releasable allocation requires an unallocated, owned graph set", b'{"error":{"code":"insufficient_memory","message":"x"}}',
                     {"error": {"message": "failed to allocate ACE-Step planner prefill graph"}}, "CUDA error: out of memory", "Cohere graph allocation failed"):
            self.assertTrue(studio.Refused(said).full, said)
        for said in ("", "not that", {"error": {"message": "width has to be a multiple of 16"}}, "generate_image returned no results"):
            self.assertFalse(studio.Refused(said).full, said)


if __name__ == "__main__":
    unittest.main()
