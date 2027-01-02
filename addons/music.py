"""Music: audio.cpp, by 0xShug0, and the best open models it runs.

As with pictures, a better engine or model is one more file like this one."""

import base64
import json

from kite.addons import MediaSize, Release, Way, Written

GIB = 1 << 30


def setup(kite):
    kite.engine("audio", "audio.cpp", Release("0xShug0/audio.cpp", "v0.9.9", ["audio-v*-bin-ubuntu-x64-cuda13.0-colab.tar.gz", "audio-v*-cudart-ubuntu-x64-cuda13.3.tar.gz"], program="audiocpp_server", whole=True,
                                              windows=["audio-v*-bin-windows-x64-cuda13.3.zip", "audio-v*-cudart-windows-x64-cuda13.3.zip"],
                                              # NVIDIA's library for several cards at once. It doesn't use it here, and doesn't start without it.
                                              beside=[("https://files.pythonhosted.org/packages/f7/c1/dcd3a0487af6ba348626baed686f5eced5e3a78dc76d1bd6570cb0462eaa/nvidia_nccl_cu13-2.32.7-py3-none-manylinux_2_27_x86_64.whl",
                                                       206591681, "aeb74cd018c1825f5bd5a7c3420a288c648001368b85ac3c5569aa4e7658d4ca")]),
                kinds=["ace-music", "minimax-music3"], llama=False, makes="music", command=command, make=make, size="1.0 GB")

    flash = "audio-cpp/ACE-Music-V1-Flash-GGUF/ace-music-v1-flash-"
    kite.media("ace-music", "ACE Music V1 Flash", "music", "ace-music", by="ACE Studio", rank=2, licence="ACE Music License", address="https://acemusic.ai", credit=("ACE Music", "https://acemusic.ai"),
               terms="Companies with a turnover of 500,000 dollars a year or more need a licence of their own.", about="The best open one: songs with words, or without, in any style, and quick",
               most=600, usual=60, facts={"family": "ace_music", "steps": 15, "stream": True}, sizes=[
        MediaSize("F16", "The original", {"model": (flash + "f16.gguf", 10301631456)}, levels(12.0, 9.2, 7.5), "In full, and hardly better", advise=False),
        MediaSize("Q8", "Best", {"model": (flash + "q8_0.gguf", 6772988896)}, levels(8.7, 6.5, 5.5), "Practically the original"),
        MediaSize("Q4", "Smaller", {"model": (flash + "q4_0.gguf", 4889680864)}, levels(7.0, 5.0, 4.2), "Close to the original")])

    large = "audio-cpp/MiniMax-Music3-GGUF/"
    def minimax(label, title, note, model, count, transformer, its, card):
        return MediaSize(label, title, {"model": (large + f"language_model_{model}.gguf", count), "depth": (large + "rvq_depth_decoder_q8_0.gguf", 714028960), "condition": (large + "condition_encoder.gguf", 100678368),
                                        "transformer": (large + f"transformer_{transformer}.gguf", its), "vocoder": (large + "vocoder.gguf", 216705376)}, [Way(int(card * GIB), its, "Its parts take turns on the card.")], note)
    kite.media("minimax-music-3", "MiniMax Music 3", "music", "minimax-music3", by="MiniMax", rank=1, licence="MiniMax Community License", address="https://huggingface.co/MiniMaxAI/MiniMax-Music-3", lyrics="needed",
               terms="Its licence has limits for companies. Read it before you sell what it makes.", about="Songs with very natural voices. It only makes songs with words",
               most=300, usual=60, facts={"family": "minimax_music3", "steps": 0, "stream": False}, sizes=[
        minimax("BF16", "The original", "In full", "bf16", 17169013056, "bf16", 9727687200, 19.0),
        minimax("Q8", "Best", "Practically the original", "q8_0", 9889350208, "q8_0", 2606842688, 11.8),
        minimax("Q4", "Smaller", "Close to the original", "q4_0", 6006866496, "q4_0", 1396392768, 8.2)])


def levels(*card):
    """What ACE Music takes of the card, measured: as a whole, with the part that reads the words on the processor, and with less room to work in."""
    return [Way(int(card[0] * GIB), 0, "", {"saving": "0"}), Way(int(card[1] * GIB), 2 * GIB, "The part that reads the words runs on the processor.", {"saving": "1"}),
            Way(int(card[2] * GIB), 2 * GIB, "Its parts take turns on the card, so each song takes longer.", {"saving": "2"}, slow=True)]


def command(files, socket, facts):
    if facts["family"] == "ace_music":
        # Less than level 2 leaves room for can't be had bit by bit, so there it makes the song in one go.
        facts = {**facts, "stream": facts["stream"] and facts.get("saving") != "2"}
        options = {"ace_music.mem_saver_level": facts.get("saving", "1")}
        path = files["model"]
    else:
        names = {"model": "language_model_gguf", "depth": "rvq_depth_decoder_gguf", "condition": "condition_encoder_gguf", "transformer": "transformer_gguf", "vocoder": "vocoder_gguf"}
        options = {f"minimax_music3.{names[role]}": file.rsplit("/", 1)[-1] for role, file in files.items()}
        path = files["model"].rsplit("/", 1)[0]
    return ["--config", Written("audio.json", json.dumps({
        "host": f"unix:{socket}", "backend": "cuda", "threads": 4, "ui": False, "cancel_on_disconnect": True, "busy_timeout_ms": 0,
        "models": [{"id": "music", "family": facts["family"], "path": path, "task": "gen", "mode": "streaming" if facts["stream"] else "offline", "session_options": options}]})), "--no-ui"]


async def make(job, link):
    wish, facts = job.wish, job.facts
    options = {"lyrics": wish.lyrics, "duration_sec": wish.seconds, "seed": wish.seed}
    if wish.steps:
        options["num_inference_steps"] = wish.steps
    if wish.language:
        options["language"] = wish.language
    body = {"model": "music", "request": {"text": wish.prompt, "options": options}}
    if facts["stream"] and facts.get("saving") != "2":
        options["stream_frames_per_event"] = 128              # a piece every few seconds, which says how far it is
        made = 0
        async for event in link.events("/v1/tasks/stream", {**body, "stream_format": "sse"}):
            if event.get("type") == "task.stream.done":
                return [(base64.b64decode(event["result"]["audio"]), "audio/wav")]
            if event.get("type") == "error":
                raise link.refused(event)
            made += len((event.get("event") or {}).get("audio") or "") * 3 / 4 / (48000 * 2 * 2)
            job.tell(0.05 + 0.9 * made / wish.seconds)
        raise ConnectionResetError
    status, said = await link.ask("POST", "/v1/tasks/run", body)
    if status >= 400:
        raise link.refused(said)
    return [(base64.b64decode(said["audio"]), "audio/wav")]
