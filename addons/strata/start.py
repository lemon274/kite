"""Starts Strata's own server inside Kite's sandbox, with the Python it brings.

Strata listens at an address, and the sandbox has no network. So it listens
inside there, where nothing else is, and this passes on what comes to the
socket that Kite's door knows."""

import asyncio
import json
import os
import sys
import threading
from pathlib import Path

ENGINE, PORT = Path("/engine"), 8095
WORDS, CONFIG = Path("/tmp/words"), Path("/tmp/strata.json")      # in memory, and gone with the sandbox


def words(model):
    """Strata wants the model's word list as files. The model has it inside, so nothing more has to be fetched."""
    import nemochonk_tokenizer
    from gguf_reader import GGUFFile
    meta = GGUFFile(Path(model)).metadata
    tokens, merges, types = (meta[f"tokenizer.ggml.{name}"] for name in ("tokens", "merges", "token_type"))
    ends = (meta[f"tokenizer.ggml.{name}_token_id"] for name in ("bos", "eos", "padding"))
    # With Strata's own copy of the chat template: it can't read how the file's own one lists tools.
    nemochonk_tokenizer._write_dir(WORDS, tokens, merges, types, nemochonk_tokenizer.bundled_template(), "the model's own file", *ends)


async def pass_on(reader, writer):
    """One request. When either side leaves, so does the other, which is how a reply is stopped."""
    try:
        back, on = await asyncio.open_connection("127.0.0.1", PORT)
    except OSError:                 # still loading
        return writer.close()

    async def pump(source, to):
        try:
            while data := await source.read(1 << 16):
                to.write(data)
                await to.drain()
        except OSError:
            pass

    both = [asyncio.create_task(pump(reader, on)), asyncio.create_task(pump(back, writer))]
    await asyncio.wait(both, return_when=asyncio.FIRST_COMPLETED)
    for one in both:
        one.cancel()
    on.close()
    writer.close()


async def listen(path):
    async with await asyncio.start_unix_server(pass_on, path) as server:
        await server.serve_forever()


def main(model, socket, context):
    sys.path[:0] = [str(ENGINE), str(ENGINE / "tools")]
    os.environ["STRATA_ENGINE_NICE"] = "0"       # Kite's models have the PC's usual priority
    words(model)
    CONFIG.write_text(json.dumps({
        "arch": "nemochonk", "exe": str(ENGINE / "strata-nemochonk"), "lib_dirs": [str(ENGINE)], "cwd": "/tmp", "tokenizer": str(WORDS), "model_name": "nemochonk",
        "args": ["--model", model, "--ctx", context, "--vram-reserve-mib", "1024"],      # a little of the card stays free for the desktop
        "allowed_hosts": ["kite"]}))             # the name the door calls it by
    threading.Thread(target=lambda: asyncio.run(listen(socket)), daemon=True).start()
    from serve import server
    sys.exit(server.main(["--engine", "strata", "--config", str(CONFIG), "--port", str(PORT), "--offline", "--any-model", "--no-api-key"]))


main(*sys.argv[1:])
