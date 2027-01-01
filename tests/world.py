"""A little world for the tests: made-up models, a made-up engine and a made-up
card, with the real service, the real door and the real sandbox around them."""

import asyncio
import json
import os
import shutil
import socket
import struct
import sys
import tempfile
import unittest
from pathlib import Path

SOURCE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SOURCE))

from kite import hub, manager as manager_module  # noqa: E402
from kite.common import Paths, write_json  # noqa: E402
from kite.manager import Manager  # noqa: E402

GB = 1 << 30


def gguf(path, kind, size=4096, experts=0, table=0, **facts):
    """A model file with a header and nothing much behind it. `experts` of its bytes are experts, or `table` of them the table that stays on the disk."""
    def text(value):
        data = value.encode()
        return struct.pack("<Q", len(data)) + data

    def value(one):
        if isinstance(one, bool):
            return struct.pack("<I?", 7, one)
        if isinstance(one, int):
            return struct.pack("<II", 4, one)
        if isinstance(one, float):
            return struct.pack("<If", 6, one)
        if isinstance(one, list):
            return struct.pack("<IIQ", 9, 4, len(one)) + b"".join(struct.pack("<I", each) for each in one)
        return struct.pack("<I", 8) + text(one)

    meta = {"general.architecture": kind, **{name if name.startswith(("general.", "tokenizer.")) else f"{kind}.{name}": each for name, each in facts.items()}}
    data = b"GGUF" + struct.pack("<IQQ", 3, 2 if experts or table else 1, len(meta)) + b"".join(text(name) + value(each) for name, each in meta.items())
    data += text("output.weight") + struct.pack("<IQIQ", 1, 32, 0, 0)
    if experts:
        data += text("blk.0.ffn_up_exps.weight") + struct.pack("<IQIQ", 1, 32, 0, size - experts)
    elif table:
        data += text("per_layer_token_embd.weight") + struct.pack("<IQIQ", 1, 32, 0, size - table)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "wb") as file:
        file.write(data)
        file.truncate(max(size, len(data)))   # takes no room on the disk
    return path


ENGINE = r'''#!/usr/bin/python3
import json, os, socket, sys, threading, time
flags = sys.argv[1:]
def flag(name): return flags[flags.index(name) + 1]
print("load_model: loading", flag("-m"))
if "broken" in flag("--alias"):
    print("error loading model: unknown model architecture: 'zzz'"); sys.exit(1)
time.sleep(0.3 if "slowly" not in flag("--alias") else 1.5)
def reach():
    found = []
    for folder in ("/", "/usr", "/engine", "/model", "/home"):
        try: open(folder + "/x", "w"); found.append("wrote " + folder)
        except OSError: pass
    try: socket.create_connection(("127.0.0.1", int(os.environ.get("X", "8085"))), 0.2); found.append("connected")
    except OSError: pass
    return found
REACH = reach()
def serve(line):
    data = b""
    while b"\r\n\r\n" not in data: data += line.recv(65536)
    head, _, body = data.partition(b"\r\n\r\n")
    first, *rest = head.decode().split("\r\n")
    headers = {row.split(":")[0].lower(): row.split(":", 1)[1].strip() for row in rest}
    while len(body) < int(headers.get("content-length", 0)): body += line.recv(65536)
    def answer(value, status="200 OK"):
        text = json.dumps(value).encode()
        line.sendall(b"HTTP/1.1 %s\r\nContent-Type: application/json\r\nAccess-Control-Allow-Origin: *\r\nContent-Length: %d\r\n\r\n" % (status.encode(), len(text)) + text)
    path = first.split(" ")[1]
    if path == "/health": return answer({"status": "ok"})
    said = body.decode(errors="replace")
    print("unparsed output:", said, flush=True)   # as llama-server does with a reply it doesn't understand
    timings = {"cache_n": 3, "prompt_n": 20, "prompt_ms": 100.0, "predicted_n": 40, "predicted_per_second": 50.5}
    if "CRASH" in said:
        line.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\nTransfer-Encoding: chunked\r\n\r\n5\r\ndata:\r\n")
        time.sleep(0.2); os.kill(os.getpid(), 11)
    if "REFUSE" in said:
        return answer({"error": {"message": "too long: " + said, "code": 400}}, "400 Bad Request")
    if "TOOLONG" in said:          # word for word as llama.cpp b13849 says it, but for the quote
        return answer({"error": {"code": 400, "message": "request (71204 tokens) exceeds the available context size (32768 tokens), try increasing it: " + said, "type": "exceed_context_size_error", "n_prompt_tokens": 71204, "n_ctx": 32768}}, "400 Bad Request")
    if "SLOW" in said:
        line.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\nTransfer-Encoding: chunked\r\n\r\n")
        for i in range(60):
            piece = b'data: {"choices":[{"delta":{"content":"w%d"}}]}\n\n' % i
            line.sendall(b"%x\r\n%s\r\n" % (len(piece), piece)); time.sleep(0.05)
        end = b'data: {"timings":%s}\n\ndata: [DONE]\n\n' % json.dumps(timings).encode().replace(b" ", b"")
        line.sendall(b"%x\r\n%s\r\n0\r\n\r\n" % (len(end), end)); return
    answer({"path": path, "headers": headers, "body": json.loads(body) if body[:1] == b"{" else None, "flags": flags, "reach": REACH, "env": sorted(os.environ), "timings": timings})
def one(line):
    try: serve(line)
    except OSError: pass
    finally: line.close()
s = socket.socket(socket.AF_UNIX); s.bind(flag("--host")); s.listen(50)
while True: threading.Thread(target=one, args=(s.accept()[0],), daemon=True).start()
'''


class FakeCard:
    """16 GB, of which each running engine takes what it was reckoned to need."""

    def __init__(self):
        self.name, self.total, self.manager = "Test card", 16 * GB, None
        self.others, self.programs, self.free = [], [], 16 * GB

    async def look(self):
        self.programs = list(self.others)
        for one in self.manager.running.values() if self.manager else ():
            if one.inside and one.state != "gone":
                self.programs.append((one.inside, one.need["total"] if one.need["least"] == one.need["total"] else max(one.need["least"], 12 * GB)))
        self.free = max(0, self.total - sum(used for _, used in self.programs))
        return self

    def biggest(self, but=()):
        return max(((pid, used) for pid, used in self.programs if pid not in but), key=lambda one: one[1], default=None)


def free_port():
    with socket.socket() as test:
        test.bind(("127.0.0.1", 0))
        return test.getsockname()[1]


class World(unittest.IsolatedAsyncioTestCase):
    addons = {}        # name -> source, for the user's own folder
    models = ()        # of the usual ones
    settings = {}

    async def asyncSetUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="kite-test-"))
        os.environ["KITE_ROOT"] = str(self.root)
        self.paths = Paths()
        self.paths.make()
        for name, source in self.addons.items():
            (self.paths.own_addons / f"{name}.py").write_text(source)
        if self.settings:
            write_json(self.paths.settings, self.settings)
        usual = {"block_count": 4, "embedding_length": 256, "attention.head_count": 4, "context_length": 131072}
        makes = {
            "dory": lambda: gguf(self.paths.models / "nvidia/NVIDIA-Nemotron-Labs-Dory2.0-4B-GGUF/Dory-BF16.gguf", "dory2", 7 * GB, **usual),
            "glimmer": lambda: gguf(self.paths.models / "meta-models/Muse-Glimmer-1.5-30B-GGUF/Glimmer-Q4_K_M.gguf", "muse-glimmer", 12 * GB, **usual),
            "small": lambda: gguf(self.paths.models / "someone/Tiny-Thinker-1B-GGUF/Tiny-Thinker-1B-Q8_0.gguf", "llama", 1 * GB, **usual, **{"tokenizer.chat_template": "{% if enable_thinking %}"}),
            "slowly": lambda: gguf(self.paths.models / "someone/Slowly-2B-GGUF/Slowly-2B-Q8_0.gguf", "llama", 2 * GB, **usual),
            "large": lambda: gguf(self.paths.models / "ISTA-DASLab/NemoChonk-Nano-95B-A7B-Preview-GSQ-RCO-GGUF/NemoChonk-Nano-IQ2_S.gguf", "nemochonk", 32 * GB, experts=30 * GB, **usual),
            "tabled": lambda: [gguf(self.paths.models / f"unsloth/Qwen4-35B-A3B-GGUF/Qwen4-35B-A3B-UD-IQ4_XS-0000{i}-of-00002.gguf", "qwen4exp", size * GB, experts, table, nextn_predict_layers=1, **{**usual, "tokenizer.chat_template": "{% if enable_thinking %}"})
                               for i, size, experts, table in ((1, 20, 17 * GB, 0), (2, 12, 0, 11 * GB))],
            "agnes": lambda: gguf(self.paths.models / "Preyazz/Agnes-3.1-Flash-GGUF/Agnes-3.1-Flash-IQ3_M.gguf", "qwen4exp", 30 * GB, table=11 * GB, nextn_predict_layers=1, expert_count=256,
                                  **{**usual, "block_count": 49, "general.name": "Agnes-3.1-Flash", "tokenizer.chat_template": "{% if enable_thinking %}"}),
            "inkling": lambda: gguf(self.paths.models / "unsloth/Inkling-2-Mini-GGUF/Inkling-2-Mini-UD-Q4_K_XL.gguf", "inkling2_loop", 17 * GB, experts=15 * GB, **usual, expert_count=128, expert_used_count=8),
            "ajax": lambda: [gguf(self.paths.models / "pewdsiepie/Ajax-9B-GGUF/ajax-base-Q4_K_M.gguf", "qwen35", 5 * GB, **{**usual, "block_count": 33, "general.name": "Ajax 9B base", "full_attention_interval": 4, "attention.head_count_kv": 4, "attention.key_length": 256, "attention.value_length": 256}),
                             gguf(self.paths.models / "pewdsiepie/Ajax-9B-GGUF/ajax-adapter-f32.gguf", "qwen35", GB, **{"general.type": "adapter"})],
            "broken": lambda: gguf(self.paths.models / "someone/Broken-9B-GGUF/Broken-9B-Q4_K_M.gguf", "zzz", 2 * GB, **usual),
        }
        for name in self.models:
            makes[name]()
        for key, version, kinds in (("llama", "b13712", ["llama", "muse-glimmer", "nemochonk", "qwen4exp", "inkling2_loop", "qwen35"]), ("dory", "c7a2009584", ["dory2"])):
            folder = self.paths.engines / f"{key}-{version}"
            folder.mkdir()
            (folder / "llama-server").write_text(ENGINE)
            (folder / "llama-server").chmod(0o755)
            write_json(folder / "kite.json", {"version": version, "program": "llama-server", "kinds": kinds, "flags": []})
        for name in ("recommended", "files"):        # no test asks Hugging Face
            self.addCleanup(setattr, hub, name, getattr(hub, name))
        hub.recommended = lambda repo, base="": {"from": "", "values": {}}
        self.card = FakeCard()
        self.kite = Manager(self.paths, free_port(), self.card)
        self.card.manager = self.kite
        self.told = []
        self.kite.notify = lambda title, text: self.told.append((title, text))
        await self.kite.start()
        await self.until(lambda: self.kite.door_state)
        self.assertEqual(self.kite.door_state, "open")

    async def asyncTearDown(self):
        await self.kite.stop()
        shutil.rmtree(self.root, ignore_errors=True)
        os.environ.pop("KITE_ROOT", None)

    async def until(self, true, seconds=8):
        for _ in range(int(seconds / 0.02)):
            if true():
                return
            await asyncio.sleep(0.02)
        self.fail("It didn't happen in time")

    async def raw(self, data, seconds=15):
        """Sends exactly these bytes, and gives all that comes back."""
        reader, writer = await asyncio.open_connection("127.0.0.1", self.kite.port)
        writer.write(data)
        try:
            return await asyncio.wait_for(reader.read(-1), seconds)
        except ConnectionError:
            return b""
        finally:
            writer.close()

    def request(self, path="/v1/chat/completions", body=None, method="POST", **headers):
        data = b"" if body is None else body if isinstance(body, bytes) else json.dumps(body).encode()
        lines = {"Host": f"127.0.0.1:{self.kite.port}", **({"Content-Length": len(data)} if method == "POST" else {}), **{name.replace("_", "-"): value for name, value in headers.items()}}
        return (f"{method} {path} HTTP/1.1\r\n" + "".join(f"{name}: {value}\r\n" for name, value in lines.items() if value is not None) + "\r\n").encode() + data

    async def ask(self, path="/v1/chat/completions", body=None, method="POST", **headers):
        """(status, answer)"""
        answer = await self.raw(self.request(path, body, method, **headers))
        head, _, rest = answer.partition(b"\r\n\r\n")
        self.head = head.decode()
        status = int(head.split(b" ")[1]) if head else 0
        return status, json.loads(rest) if rest[:1] in (b"{", b"[") else rest

    async def chat(self, model="", text="hello", **more):
        return await self.ask(body={"model": model, "messages": [{"role": "user", "content": text}], **more})


__all__ = ["World", "ENGINE", "GB", "gguf", "FakeCard", "manager_module", "SOURCE"]
