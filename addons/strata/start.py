"""Starts Strata's own server, with the Python it brings.

Strata listens at an address, and Kite's sandbox has no network. So it listens
inside there, where nothing else is, and this passes on what comes to the
socket that Kite's door knows. On Windows there is no sandbox: Kite gives it an
address of this PC then, and a key without which it answers nobody."""

import asyncio
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

ENGINE, PORT = Path(sys.prefix).parent, 8095
HERE = Path(tempfile.gettempdir())          # in memory, and gone with the sandbox. On Windows Kite clears it away
WORDS, CONFIG = HERE / "words", HERE / "strata.json"


def words(model):
    """Strata wants the model's word list as files. The model has it inside, so nothing more has to be fetched."""
    import nemochonk_tokenizer
    from gguf_reader import GGUFFile
    meta = GGUFFile(Path(model)).metadata
    tokens, merges, types = (meta[f"tokenizer.ggml.{name}"] for name in ("tokens", "merges", "token_type"))
    ends = (meta[f"tokenizer.ggml.{name}_token_id"] for name in ("bos", "eos", "padding"))
    # With Strata's own copy of the chat template: it can't read how the file's own one lists tools.
    nemochonk_tokenizer._write_dir(WORDS, tokens, merges, types, nemochonk_tokenizer.bundled_template(), "the model's own file", *ends)


def program(name):
    return ENGINE / (f"{name}.exe" if os.name == "nt" else name)


def nemochonk(model, context, pictures):
    words(model)
    return {"arch": "nemochonk", "exe": str(program("strata-nemochonk")), "tokenizer": str(WORDS), "model_name": "nemochonk",
            "args": ["--model", model, "--ctx", context, "--vram-reserve-mib", "1024"]}      # a little of the card stays free for the desktop


def qwen4(model, context, pictures):
    """It reads the model's own file, and needs two things made from it first: the small parts in a form
    of its own, and the part that guesses the next words. That takes some 3 seconds and 1.3 GB."""
    from strata_control import qwen4_family
    pack, ahead, profile = HERE / "pack", HERE / "ahead", HERE / "profile.bin"
    made = [subprocess.Popen([sys.executable, "-B", str(ENGINE / "tools" / tool), "--gguf", model, "--out", str(out), *more], cwd=HERE)
            for tool, out, more in (("iq_pack.py", pack, ["--compat-bf16", "--direct-native"]), ("qwen4_mtp_rt.py", ahead, ["--experts", "native"]))]
    if any([one.wait() for one in made]):
        sys.exit("Strata couldn't prepare this file of the model.")
    shutil.copy(ENGINE / "data" / "draft_vocab_latin.bin", ahead / "draft_vocab.bin")
    qwen4_family.write_uniform_profile(profile)
    # Without this it ends at the first long text: "hc_attn_up.weight is not a resident BF16 tensor" (its issue 12633).
    os.environ["STRATA_HC_Q8"] = "0"
    table = re.sub(r"-\d+-of-(\d+)\.gguf$", r"-\1-of-\1.gguf", model)      # the last of its files has the table that stays on the disk
    return {"arch": "qwen4exp_q4_lite", "exe": str(program("strata")), "tokenizer": str(pack / "tokenizer"), "model_name": "qwen4",
            "args": ["--pack", str(pack), "--native", model, "--ple-gguf", table, "--expert-profile", str(profile), "--expert-cache", "auto", "--prefill", "4096", "--kv", "int8",
                     "--mtp", str(ahead), "--spec", "3", "--spec-min-p", "0.5", "--max-context", context, "--vram-reserve-mib", "1024", *(["--vision"] if pictures else [])],
            **({"vision": {"exe": str(program("strata-vision")), "mmproj": pictures[0], "model": model, "gpu": False, "max_tokens": 1024, "threads": 8}} if pictures else {})}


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


def main(model, socket, context, *pictures):
    sys.path[:0] = [str(ENGINE), str(ENGINE / "tools")]
    os.environ["STRATA_ENGINE_NICE"] = "0"       # Kite's models have the PC's usual priority
    windows, port, key = os.name == "nt", PORT, ["--no-api-key"]
    if windows:
        port, key = int(socket.rpartition(":")[2]), []
        os.environ["STRATA_API_KEY"] = os.environ["LLAMA_API_KEY"]
        # Nothing keeps it from writing there, so whatever it would keep goes where Kite clears it away.
        os.environ.update(dict.fromkeys(("STRATA_HOME", "STRATA_DATA_DIR", "APPDATA", "LOCALAPPDATA", "USERPROFILE"), str(HERE)))
    kind = nemochonk if program("strata-nemochonk").exists() else qwen4
    CONFIG.write_text(json.dumps({**kind(model, context, pictures), "lib_dirs": [str(ENGINE)], "cwd": str(HERE),
                                  "allowed_hosts": ["kite"]}))      # the name the door calls it by
    if not windows:
        threading.Thread(target=lambda: asyncio.run(listen(socket)), daemon=True).start()
    from serve import server
    sys.exit(server.main(["--engine", "strata", "--config", str(CONFIG), "--host", "127.0.0.1", "--port", str(port), "--offline", "--any-model", *key]))


main(*sys.argv[1:])
