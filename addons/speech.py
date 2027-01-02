"""Speech to text: audio.cpp again, as the small program that runs on any processor.

It stays off the card, so dictation never makes a chat or a picture wait. A better
engine or model is one more file like this one."""

import json

from kite.addons import MediaSize, Release, Way, Written

GIB = 1 << 30
PIECE = 30         # seconds of sound at a time: what these models were made for

COHERE = "ar zh nl en fr de el it ja ko pl pt es vi".split()
QWEN = {"zh": "Chinese", "en": "English", "yue": "Cantonese", "ar": "Arabic", "de": "German", "fr": "French", "es": "Spanish", "pt": "Portuguese", "id": "Indonesian", "it": "Italian",
        "ko": "Korean", "ru": "Russian", "th": "Thai", "vi": "Vietnamese", "ja": "Japanese", "tr": "Turkish", "hi": "Hindi", "ms": "Malay", "nl": "Dutch", "sv": "Swedish", "da": "Danish",
        "fi": "Finnish", "pl": "Polish", "cs": "Czech", "fil": "Filipino", "fa": "Persian", "el": "Greek", "hu": "Hungarian", "mk": "Macedonian", "ro": "Romanian"}


def setup(kite):
    kite.engine("audio-any", "audio.cpp", Release("0xShug0/audio.cpp", "v0.9.9", ["audio-v*-bin-ubuntu-x64-vulkan-portable.tar.gz"], program="audiocpp_server", whole=True, windows=["audio-v*-bin-windows-x64-vulkan.zip"]),
                kinds=["cohere-asr2", "qwen3-asr"], llama=False, makes="transcript", command=command, make=make, size="95 MB",
                # Its threads would otherwise spin while they wait for each other. On a busy PC that made it twenty times slower.
                env={"OMP_WAIT_POLICY": "PASSIVE", "GOMP_SPINCOUNT": "0"})

    cohere, qwen = "audio-cpp/audio.cpp-gguf/Cohere-Transcribe-2-GGUF/cohere-transcribe-2.0-", "audio-cpp/audio.cpp-gguf/"
    # The ranks follow the Open ASR Leaderboard at the end of 2026.
    kite.media("cohere-transcribe-2", "Cohere Transcribe 2", "transcript", "cohere-asr2", by="Cohere", rank=2, licence="Apache 2.0", address="https://huggingface.co/CohereLabs/cohere-transcribe-2.0",
               about="The most accurate open one, in 14 languages, and it knows when each word was said", languages=COHERE, facts={"family": "cohere_asr2", "words": True}, sizes=[
        MediaSize("BF16", "The original", {"model": (cohere + "bf16.gguf", 4341053024)}, ways(5.0, 4.9), "In full, slower, and hardly better", advise=False),
        MediaSize("Q8", "Best", {"model": (cohere + "q8_0.gguf", 2365879904)}, ways(3.0, 2.9), "Practically the original"),
        MediaSize("Nano", "Small and quick", {"model": (cohere + "nano-q8_0.gguf", 544394400)}, ways(1.2, 1.1), "About four times as quick, with a few more mistakes")])
    kite.media("qwen3-asr", "Qwen3-ASR", "transcript", "qwen3-asr", by="Alibaba", rank=1, licence="Apache 2.0", address="https://huggingface.co/Qwen/Qwen3-ASR-1.7B",
               about="For more languages: 30 of them, and many accents", languages=list(QWEN), facts={"family": "qwen3_asr", "words": False}, sizes=[
        MediaSize("1.7B", "Best", {"model": (qwen + "Qwen3-ASR-1.7B-GGUF/qwen3-asr-1.7b-q8_0.gguf", 2473017600)}, ways(4.0, 3.6), "The more accurate one"),
        MediaSize("0.6B", "Smaller", {"model": (qwen + "Qwen3-ASR-0.6B-GGUF/qwen3-asr-0.6b-q8_0.gguf", 1151279968)}, ways(2.2, 1.9), "Quicker, with more mistakes")])


def ways(memory, card):
    """On the processor, or on the card for who wants that."""
    return [Way(0, int(memory * GIB), "Runs on the processor, so your card stays free."), Way(int(card * GIB), GIB // 2, "Runs on the card.", {"on": "vulkan"})]


def command(files, socket, facts):
    return ["--config", Written("speech.json", json.dumps({
        "host": f"unix:{socket}", "backend": facts.get("on", "cpu"), "threads": facts["threads"], "ui": False, "cancel_on_disconnect": True, "busy_timeout_ms": 0,
        "models": [{"id": "speech", "family": facts["family"], "path": files["model"], "task": "asr", "mode": "offline"}]})), "--no-ui"]


async def make(job, link):
    """Piece by piece, cut where it is quiet: so it shows how far it is, and stops when nobody wants it any more."""
    wish, facts = job.wish, job.facts
    form = {"model": "speech"}
    if wish.language:
        form["language"] = wish.language if facts["family"] != "qwen3_asr" else QWEN.get(wish.language, wish.language)
    if wish.prompt and facts["family"] == "qwen3_asr":        # names and words to expect
        form["prompt"] = wish.prompt
    timed = facts["words"] and wish.timed
    if timed:
        form["options"] = json.dumps({"return_timestamps": True})
    for start, length, wav in wish.parts(PIECE):
        status, said = await link.ask("POST", "/v1/audio/transcriptions/details", form={**form, "file": wav})
        if status >= 400:
            raise link.refused(said)
        rate = said.get("sample_rate") or 16000
        words = [(one["word"], start + one["start_sample"] / rate, start + one["end_sample"] / rate) for one in said.get("words") or []] if timed else []
        job.hear(said.get("text", ""), start, start + length, words)
        job.tell((start + length) / wish.seconds)
