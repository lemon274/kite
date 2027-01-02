"""Pictures, music and speech: what apps ask for, and the jobs that make it. It runs
in the door, so a prompt or a recording and what comes of it are only ever in memory there."""

import array
import asyncio
import base64
import io
import json
import os
import re
import secrets
import shutil
import struct
import time
import wave
from types import SimpleNamespace

from .http1 import Bad

KEEP = 600         # seconds a result waits for the app that wanted it
WAITING = 50       # jobs at the most
ROOM = 400 << 20   # of results and of pictures sent along, held at once
WHAT = {"image": "make pictures", "music": "make music", "transcript": "write down speech"}
HOURS = 2          # of a recording, at the most
SPOKEN = "wav,mp3,mov,matroska,ogg,flac,aac,amr,asf,aiff,caf,mpeg,mpegts,w64"      # what ffmpeg may take a recording for. Others can name further files
TEXTS = {"json": "application/json", "text": "text/plain; charset=utf-8", "srt": "application/x-subrip; charset=utf-8", "verbose_json": "application/json", "vtt": "text/vtt; charset=utf-8"}
# How the engines say that they got no memory. After that audio.cpp can't go on: it says "releasable" each time it is asked again.
NO_ROOM = re.compile(r"out of memory|insufficient[_ ]memory|(?:cannot|can't|could not|couldn't|failed to|unable to) (?:allocate|reserve)|graph activation workspace|\balloc\w* failed|\breleasable\b", re.IGNORECASE)
NOTHING = re.compile(r"returned (?:no results|empty)", re.IGNORECASE)      # stable-diffusion.cpp says no more than this, whatever the reason
WORDS = 32000      # characters of a prompt, and of lyrics
SOUNDS = {"wav": ("audio/wav", []), "mp3": ("audio/mpeg", ["-c:a", "libmp3lame", "-b:a", "256k", "-f", "mp3"]), "flac": ("audio/flac", ["-c:a", "flac", "-f", "flac"])}
PICTURES = {"png": "image/png", "jpeg": "image/jpeg", "jpg": "image/jpeg", "webp": "image/webp"}


# --------------------------------------------------------- what an app wants

def number(body, name, least, most, whole=False):
    """A number out of a request, or nothing when it isn't said. Forms send all of them as text."""
    value = body.get(name)
    if value is None or value == "" or value == "auto":
        return None
    try:
        value = float(value)
        if isinstance(body[name], bool) or value != value or not least <= value <= most or whole and value != int(value):
            raise ValueError
    except (TypeError, ValueError, OverflowError):
        raise Bad(400, f"{name} has to be a {'whole ' if whole else ''}number from {least} to {most}.") from None
    return int(value) if whole else value


def words(body, name, needed=""):
    value = body.get(name)
    if value is None or value == "":
        if needed:
            raise Bad(400, needed)
        return ""
    if not isinstance(value, str):
        raise Bad(400, f"{name} has to be a text.")
    if len(value) > WORDS:
        raise Bad(400, f"{name} is longer than {WORDS:,} characters.")
    return value


def seed(body):
    found = number(body, "seed", -1, (1 << 53) - 1, whole=True)
    return secrets.randbelow(1 << 31) if found in (None, -1) else found % (1 << 32)


def picture(data):
    """(width, height) of a PNG, JPEG or WebP. Nothing else gets to the engine."""
    try:
        if data[:8] == b"\x89PNG\r\n\x1a\n":
            return struct.unpack(">II", data[16:24])
        if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
            if data[12:16] == b"VP8X":
                return int.from_bytes(data[24:27], "little") + 1, int.from_bytes(data[27:30], "little") + 1
            if data[12:16] == b"VP8L":
                bits = int.from_bytes(data[21:25], "little")
                return (bits & 0x3FFF) + 1, (bits >> 14 & 0x3FFF) + 1
            return tuple(value & 0x3FFF for value in struct.unpack("<HH", data[26:30]))
        if data[:2] == b"\xff\xd8":
            at = 2
            while at < len(data) - 9:
                if data[at] != 0xFF:
                    break
                if 0xC0 <= data[at + 1] <= 0xCF and data[at + 1] not in (0xC4, 0xC8, 0xCC):
                    height, width = struct.unpack(">HH", data[at + 5:at + 9])
                    return width, height
                at += 2 + struct.unpack(">H", data[at + 2:at + 4])[0]
    except (struct.error, IndexError):
        pass
    raise Bad(400, "Kite takes pictures as PNG, JPEG or WebP.")


def shape(text, model, like=None):
    """The width and height that are asked for, as the model can make them."""
    step, most = model["step"], model["most"]
    if text in (None, "", "auto"):
        width, height = map(int, model["sizes"][0].split("x"))
        if like:                                 # a changed picture keeps its shape
            scale = (width * height / (like[0] * like[1])) ** 0.5
            width, height = like[0] * scale, like[1] * scale
    else:
        found = re.fullmatch(r"(\d{2,5})\s*[x×*]\s*(\d{2,5})", str(text).strip().lower())
        if not found:
            raise Bad(400, "size has to look like 1024x1024.")
        width, height = int(found[1]), int(found[2])
        if width * height > most or min(width, height) < 256 or max(width, height) > 4 * min(width, height):
            raise Bad(400, f"{model['title']} makes pictures of up to {most / 1e6:.1f} million pixels, each side at least 256 and neither more than four times the other. It likes {', '.join(model['sizes'])}.")
    return max(256, round(width / step) * step), max(256, round(height / step) * step)


def image_wish(body, model, pictures=(), mask=None, edit=False):
    if edit and not pictures:
        raise Bad(400, "This needs the picture to change, as image.")
    if pictures and not model["edits"]:
        raise Bad(400, f"{model['title']} makes new pictures and can't change one. Those that can have \"image\" among their input_modalities in /v1/models.")
    if len(pictures) > model["edits"]:
        raise Bad(400, f"{model['title']} takes up to {model['edits']} picture{'s' if model['edits'] > 1 else ''} at once.")
    sizes = [picture(one) for one in pictures]
    if mask is not None:
        picture(mask)
    if body.get("response_format") not in (None, "", "b64_json"):
        raise Bad(400, 'Kite keeps no files, so it can\'t give a link. Ask for response_format "b64_json".')
    form = str(body.get("output_format") or "png").lower()
    if form not in PICTURES:
        raise Bad(400, "output_format has to be png, jpeg or webp.")
    width, height = shape(body.get("size"), model, sizes[0] if sizes else None)
    wish = SimpleNamespace(prompt=words(body, "prompt", "This needs a prompt: what should be in the picture?"), negative=words(body, "negative_prompt"), width=width, height=height,
                           n=number(body, "n", 1, 10, whole=True) or 1, steps=number(body, "steps", 1, 150, whole=True), guidance=number(body, "guidance", 0, 30), seed=seed(body),
                           images=list(pictures), mask=mask, format="jpeg" if form == "jpg" else form, quality=number(body, "output_compression", 0, 100, whole=True))
    usual = list(map(int, model["sizes"][0].split("x")))
    wish.units = wish.n * width * height / (usual[0] * usual[1]) * ((wish.steps or model["steps"]) / model["steps"] if model["steps"] else 1)
    return wish


def music_wish(body, model):
    if body.get("response_format") not in (None, "", "b64_json"):
        raise Bad(400, 'Kite keeps no files, so it can\'t give a link. Ask for response_format "b64_json".')
    lyrics = words(body, "lyrics")
    if model["lyrics"] == "needed" and not lyrics.strip():
        raise Bad(400, f"{model['title']} only makes songs with words, so it needs lyrics.")
    form = str(body.get("output_format") or ("mp3" if "mp3" in sounds() else "wav")).lower()
    if form not in SOUNDS:
        raise Bad(400, f"output_format has to be {' or '.join(sounds())}.")
    if form not in sounds():
        raise Bad(400, f"Kite needs ffmpeg for {form}, and this PC doesn't have it. Ask for wav, or install ffmpeg.")
    wish = SimpleNamespace(prompt=words(body, "prompt", "This needs a prompt: what should the music be like?"), lyrics=lyrics, seconds=number(body, "seconds", 1, model["most"]) or model["usual"],
                           language=words(body, "language"), steps=number(body, "steps", 1, 200, whole=True), guidance=number(body, "guidance", 0, 30), seed=seed(body), format=form, n=1)
    wish.units = wish.seconds / 60
    return wish


def sounds():
    """Engines make WAV. For the others it takes ffmpeg, which runs locked in as the door does."""
    return list(SOUNDS) if shutil.which("ffmpeg") else ["wav"]


async def sound(wav, form):
    if form == "wav":
        return wav
    run = await asyncio.create_subprocess_exec("ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "quiet", "-f", "wav", "-i", "pipe:0", "-map_metadata", "-1", *SOUNDS[form][1], "pipe:1",
                                               stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
    try:
        made, _ = await run.communicate(wav)
    except asyncio.CancelledError:
        run.kill()
        raise
    if run.returncode or not made:
        raise Bad(500, f"The music was made, but ffmpeg couldn't turn it into {form}. Ask for wav instead.")
    return made


# -------------------------------------------------------- what is said in it

async def recording(data):
    """(samples, how many a second, channels) of what an app sent. ffmpeg reads nearly everything; without it only WAV will do."""
    if "mp3" in sounds():
        # Many recordings have their table at the end, so ffmpeg has to be able to go back: a file, but one that is only in memory.
        held = os.memfd_create("recording") if hasattr(os, "memfd_create") else None
        try:
            if held is not None:
                with open(held, "wb", closefd=False) as file:
                    file.write(data)
            run = await asyncio.create_subprocess_exec("ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "quiet", "-format_whitelist", SPOKEN, "-i", "pipe:0" if held is None else f"/proc/self/fd/{held}",
                                                       "-vn", "-t", str(HOURS * 3600 + 1), "-ac", "1", "-ar", "16000", "-f", "s16le", "pipe:1", pass_fds=[held] if held is not None else [],
                                                       stdin=asyncio.subprocess.PIPE if held is None else asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
            try:
                made, _ = await run.communicate(data if held is None else None)
            except asyncio.CancelledError:
                run.kill()
                raise
        finally:
            if held is not None:
                os.close(held)
        found = made, 16000, 1
    else:
        try:
            with wave.open(io.BytesIO(data)) as file:
                if file.getsampwidth() != 2:
                    raise ValueError
                found = file.readframes(file.getnframes()), file.getframerate(), file.getnchannels()
        except (wave.Error, EOFError, ValueError):
            raise Bad(400, "Without ffmpeg Kite only takes recordings as WAV with 16 bits. Send that, or install ffmpeg.") from None
    if len(found[0]) < found[1] * found[2] // 50:
        raise Bad(400, "Kite found no sound in this recording.")
    if len(found[0]) / (2 * found[1] * found[2]) > HOURS * 3600:
        raise Bad(413, f"This recording is longer than {HOURS} hours. Send it in parts.")
    return found


def parts(samples, rate, channels, most):
    """(start, length, WAV) of each piece, in seconds. It is cut where it is quietest, so no word is cut in two."""
    frame, block = 2 * channels, rate // 10
    count, at = len(samples) // frame, 0
    while at < count:
        end = count
        if count - at > most * rate:
            first = at + int(most * 0.5 * rate)
            heard = array.array("h", samples[first * frame:(at + int(most * rate)) * frame])
            loud = [sum(map(abs, heard[i:i + block * channels:8 * channels])) for i in range(0, len(heard) - block * channels + 1, block * channels)]
            around = [loud[i] + loud[i + 1] + loud[i + 2] for i in range(len(loud) - 2)]
            end = first + (min(range(len(around)), key=lambda i: (around[i], -i)) + 1) * block + block // 2
        file = io.BytesIO()
        with wave.open(file, "wb") as out:
            out.setnchannels(channels)
            out.setsampwidth(2)
            out.setframerate(rate)
            out.writeframes(samples[at * frame:end * frame])
        yield at / rate, (end - at) / rate, file.getvalue()
        at = end


async def speech_wish(body, model, data):
    form = str(body.get("response_format") or "json").lower()
    form = "json" if form == "diarized_json" else form
    if form not in TEXTS:
        raise Bad(400, f"response_format has to be {', '.join(TEXTS)}.")
    language = words(body, "language").strip().lower()
    if language and language not in model["languages"] and language.partition("-")[0] in model["languages"]:
        language = language.partition("-")[0]
    if language and model["languages"] and language not in model["languages"]:
        raise Bad(400, f"{model['title']} understands {', '.join(model['languages'])}. Leave language out and it finds out by itself.")
    if not data:
        raise Bad(400, "This needs the recording, as file in a form.")
    samples, rate, channels = await recording(data)
    asked = str(body.get("timestamp_granularities") or "")
    wish = SimpleNamespace(prompt=words(body, "prompt"), language=language, format=form, timed=form in ("srt", "vtt", "verbose_json"), words="word" in asked, seconds=len(samples) / (2 * rate * channels), n=1, seed=0,
                           sound=(samples, rate, channels), images=[], mask=None)
    wish.parts = lambda most: parts(*wish.sound, most)
    wish.units = wish.seconds / 60
    return wish


def joined(texts):
    """Chinese and Japanese have no spaces between sentences."""
    whole = ""
    for text in filter(None, (text.strip() for text in texts)):
        near = whole and not (ord(whole[-1]) >= 0x2E80 and not 0xAC00 <= ord(whole[-1]) <= 0xD7AF)
        whole += (" " if near else "") + text
    return whole


def lines(heard):
    """What was said, in lines as for subtitles: (start, end, text). Where the times of the words aren't known, a piece is a line."""
    found = []
    for text, start, end, words in heard:
        if not words:
            if text.strip():
                found.append((start, end, text.strip()))
            continue
        line = []
        for word in words:
            if line and (word[1] - line[-1][2] > 1.2 or word[2] - line[0][1] > 7 or sum(len(one[0]) + 1 for one in line) + len(word[0]) > 84 or line[-1][0][-1:] in ".?!。？！" and word[1] - line[0][1] > 1):
                found.append((line[0][1], line[-1][2], joined(one[0] for one in line)))
                line = []
            line.append(word)
        found.append((line[0][1], line[-1][2], joined(one[0] for one in line)))
    return found


def written(wish, heard):
    """It in the form the app asked for, which are those of OpenAI's API."""
    text = joined(one[0] for one in heard)

    def clock(seconds, mark):
        whole = round(seconds * 1000)
        return f"{whole // 3600000:02}:{whole // 60000 % 60:02}:{whole // 1000 % 60:02}{mark}{whole % 1000:03}"

    if wish.format == "text":
        return text + "\n"
    if wish.format == "srt":
        return "".join(f"{i}\n{clock(start, ',')} --> {clock(end, ',')}\n{line}\n\n" for i, (start, end, line) in enumerate(lines(heard), 1)) or "\n"
    if wish.format == "vtt":
        return "WEBVTT\n\n" + "".join(f"{clock(start, '.')} --> {clock(end, '.')}\n{line}\n\n" for start, end, line in lines(heard))
    found = {"text": text}
    if wish.format == "verbose_json":
        found = {"task": "transcribe", "language": wish.language or None, "duration": round(wish.seconds, 3), "text": text,
                 "segments": [{"id": i, "start": round(start, 3), "end": round(end, 3), "text": line} for i, (start, end, line) in enumerate(lines(heard))]}
        if wish.words:
            found["words"] = [{"word": word, "start": round(start, 3), "end": round(end, 3)} for *_, words in heard for word, start, end in words]
    return json.dumps({**found, "usage": {"type": "duration", "seconds": round(wish.seconds)}}, ensure_ascii=False)


def form_data(kind, raw):
    """A form with files, as OpenAI's API has it for pictures: ({name: text}, {name: [bytes]})."""
    found = re.search(r'boundary=(?:"([^"\r\n]{1,70})"|([^\s;"]{1,70}))', kind)
    if not found:
        raise Bad(400, "This form doesn't say where its parts end.")
    line = b"--" + (found[1] or found[2]).encode("latin-1")
    texts, files = {}, {}
    pieces = (b"\r\n" + raw).split(b"\r\n" + line)
    if len(pieces) < 2 or len(pieces) > 100 or not pieces[-1].startswith(b"--"):
        raise Bad(400, "This form is incomplete.")
    for piece in pieces[1:-1]:
        head, gap, data = piece.partition(b"\r\n\r\n")
        name = re.search(rb'content-disposition:[^\r\n]*?[; ]name="([^"\r\n]*)"', head, re.IGNORECASE)
        if not gap or not name:
            raise Bad(400, "This form has a part without a name.")
        key = name[1].decode("utf-8", "replace").removesuffix("[]")
        if re.search(rb'[; ]filename\*?=', head, re.IGNORECASE):
            files.setdefault(key, []).append(data)
        else:
            value = data.decode("utf-8", "replace")
            texts[key] = f"{texts[key]},{value}" if key in texts and name[1].endswith(b"[]") else value
    return texts, files


def sent(value):
    """Pictures in a JSON body: as base64, as a data: address, or as a list of them."""
    found = []
    for one in value if isinstance(value, list) else [value] if value else []:
        one = one.get("image_url") or one.get("b64_json") if isinstance(one, dict) else one
        one = one.get("url") if isinstance(one, dict) else one
        if not isinstance(one, str) or re.match(r"(?:https?|file):", one):
            raise Bad(400, "Kite has no internet to fetch a picture from. Send it as base64.")
        try:
            found.append(base64.b64decode(re.sub(r"^data:[^,]{0,80},", "", one), validate=True))
        except ValueError:
            raise Bad(400, "A picture in this request isn't base64.") from None
    return found


# -------------------------------------------------------------- an engine

class Link:
    """How an add-on's make() talks to its engine."""

    def __init__(self, socket):
        self.socket = socket

    @staticmethod
    def refused(said=""):
        """For make() to raise, with the engine's answer: it can't do what the app wants."""
        return Refused(said)

    async def _send(self, method, path, body, form=None):
        reader, writer = await asyncio.open_unix_connection(self.socket, limit=1 << 20)
        raw, kind = b"" if body is None else json.dumps(body).encode(), "application/json"
        if form:
            line = secrets.token_hex(16)
            raw = b"".join(f'--{line}\r\nContent-Disposition: form-data; name="{name}"'.encode() + (b'; filename="file"\r\nContent-Type: application/octet-stream\r\n\r\n' + value if isinstance(value, bytes) else b"\r\n\r\n" + str(value).encode()) + b"\r\n"
                           for name, value in form.items()) + f"--{line}--\r\n".encode()
            kind = f"multipart/form-data; boundary={line}"
        about = f"Content-Type: {kind}\r\nContent-Length: {len(raw)}\r\n" if raw else ""
        writer.write(f"{method} {path} HTTP/1.1\r\nHost: localhost\r\n{about}Connection: close\r\n\r\n".encode() + raw)
        try:
            await writer.drain()
            head = (await reader.readuntil(b"\r\n\r\n")).decode("latin-1").lower()
        except BaseException:
            writer.transport.abort()
            raise
        return reader, writer, int(head.split(" ", 2)[1]), "transfer-encoding: chunked" in head, re.search(r"\r\ncontent-length:\s*(\d+)", head)

    @staticmethod
    async def _pieces(reader, chunked, length):
        if not chunked:
            left = int(length[1]) if length else None
            while left is None or left > 0:
                piece = await reader.read(1 << 20)
                if not piece:
                    if left:
                        raise ConnectionResetError
                    return
                left = None if left is None else left - len(piece)
                yield piece
            return
        while True:
            size = (await reader.readline()).split(b";")[0].strip()
            if not size:
                raise ConnectionResetError
            if not (size := int(size, 16)):
                return
            while size:
                piece = await reader.read(min(size, 1 << 20))
                if not piece:
                    raise ConnectionResetError
                size -= len(piece)
                yield piece
            await reader.readline()

    async def ask(self, method, path, body=None, form=None):
        """(status, what it says). JSON comes as what it stands for. In a form, bytes go as a file."""
        reader, writer, status, chunked, length = await self._send(method, path, body, form)
        try:
            data = b"".join([piece async for piece in self._pieces(reader, chunked, length)])
        finally:
            writer.transport.abort()
        try:
            return status, json.loads(data)
        except ValueError:
            return status, data

    async def events(self, path, body):
        """Each `data:` line of an answer that comes bit by bit. Leaving the loop hangs up, and that stops the engine."""
        reader, writer, status, chunked, length = await self._send("POST", path, body)
        try:
            parts = []
            async for piece in self._pieces(reader, chunked, length):
                *ended, rest = piece.split(b"\n")
                for line in ended:
                    line, parts = b"".join([*parts, line]).strip(), []
                    if line.startswith(b"data:") and line[5:].strip() != b"[DONE]":
                        yield json.loads(line[5:])
                parts.append(rest)
            if status >= 400:
                raise Refused(b"".join(parts))
        finally:
            writer.transport.abort()


class Refused(Exception):
    """The engine said no, and maybe why. Its words go to the app that asked, and nowhere else."""

    def __init__(self, said=""):
        super().__init__("refused")
        if isinstance(said, bytes):
            try:
                said = json.loads(said)
            except ValueError:
                said = said.decode("utf-8", "replace")
        whole = said if isinstance(said, str) else json.dumps(said)
        self.full = bool(NO_ROOM.search(whole))         # it got no memory for it
        self.maybe = self.full or bool(NOTHING.search(whole))
        for key in ("error", "message"):
            said = said.get(key, said) if isinstance(said, dict) else said
        self.said = said[:300] if isinstance(said, str) else ""


# ------------------------------------------------------------------- jobs

class Job:
    def __init__(self, makes, model, wish):
        self.id, self.makes, self.model, self.wish = "job_" + secrets.token_urlsafe(18), makes, model, wish
        self.facts = {}                      # what the model's add-on says, for make()
        self.status, self.part, self.preview, self.error, self.code, self.word = "queued", 0.0, None, "", 500, ""
        self.engine = 0                      # the number of the one that is at it
        self.files, self.taken, self.task = [], set(), None
        self.asked = self.began = self.ended = None
        self.held = sum(map(len, getattr(wish, "images", []))) + len(getattr(wish, "mask", None) or b"") + len(getattr(wish, "sound", [b""])[0])
        self.heard, self.news = [], asyncio.Event()      # of a recording: (text, start, end, words) of each piece so far
        self.over = asyncio.Event()

    def tell(self, part, preview=None):
        """From make(): how much of it is done, from 0 to 1, and how it looks by now, as base64."""
        self.part = max(self.part, min(1.0, float(part)))
        self.preview = preview or self.preview

    def hear(self, text, start, end, words=()):
        """From make(): what was said from this second to that one, with (word, start, end) where that is known."""
        self.heard.append((str(text), float(start), float(end), [(str(word), float(since), float(until)) for word, since, until in words]))
        self.news.set()

    def finish(self, status, error="", code=500, word=""):
        if self.ended is None:
            self.status, self.error, self.code, self.word, self.ended = status, error, code, word, time.monotonic()
            self.preview, self.wish.images, self.wish.mask, self.wish.sound = None, [], None, None
            self.over.set()


class Studio:
    """One at a time: two would only share the card, and both take longer. Recordings have a line of their own, as they don't need it."""

    def __init__(self, door):
        self.door, self.jobs, self.line, self.aside = door, {}, asyncio.Lock(), asyncio.Lock()

    def held(self):
        return sum(job.held for job in self.jobs.values())

    def tidy(self):
        now = time.monotonic()
        for job in [job for job in self.jobs.values() if job.ended is not None and now - job.ended > KEEP]:
            del self.jobs[job.id]

    def add(self, makes, model, wish):
        self.tidy()
        job = Job(makes, model, wish)
        if sum(one.ended is None for one in self.jobs.values()) >= WAITING or self.held() + job.held > ROOM and job.held:
            raise Bad(503, "Kite has too much to make already. Try again in a while.")
        self.jobs[job.id] = job
        job.task = asyncio.create_task(self.run(job))
        return job

    def find(self, id_):
        self.tidy()
        if job := self.jobs.get(id_):
            return job
        raise Bad(404, f"There is no such job. Kite keeps what it made until it is fetched, and {KEEP // 60} minutes at most.")

    def row(self, job):
        """The model as the service knows it at this moment."""
        return next((row for row in self.door.state["models"] if row["id"] == job.model["id"]), job.model)

    async def run(self, job):
        try:
            async with self.aside if job.makes == "transcript" else self.line:
                broken, times = None, 0
                while True:
                    try:
                        await self.make(job, broken)
                        break
                    except (OSError, asyncio.IncompleteReadError, Refused) as error:
                        # It got no memory, or its program ended, most likely as the card ran full. The service makes all the
                        # room there is, and a fresh one goes by that. If that is still too little, one that needs less does it.
                        refused = isinstance(error, Refused)
                        if refused and not error.maybe:
                            raise
                        times += 1
                        broken = {"engine": job.engine, "sure": refused and error.full or bool(broken and broken["sure"]), "times": times}
                        if times > 1 + broken["sure"]:
                            found = await self.door.ask(do="over", wish=broken)
                            if "refuse" in found:
                                raise Bad(found.get("status", 503), found["refuse"], found.get("code", "")) from None
                            raise Bad(502, f"{job.model['title']} stopped before it was done." + (" The card may be too full for it: close other programs that use it, or choose a smaller size." if job.makes != "transcript" else "")) from None
                        job.status, job.part, job.preview, job.began, job.heard = "queued", 0.0, None, None, []
                        if not refused:
                            await asyncio.sleep(0.5)
            job.finish("completed")
        except asyncio.CancelledError:
            job.finish("cancelled", "It was stopped.", 499)
        except Bad as bad:
            job.finish("failed", bad.text, bad.status, bad.code)
        except Refused as refused:
            job.finish("failed", f"{job.model['title']} can't {'write this down' if job.makes == 'transcript' else 'make this'}" + (f": {refused.said}" if refused.said else "."), 400)
        except Exception as error:               # an add-on's mistake. Its text may quote the request
            self.door.trouble_of(error)
            job.finish("failed", "Something went wrong in Kite.")

    async def make(self, job, broken=None):
        """`broken` is the engine that had no room for it."""
        door, job.asked = self.door, time.monotonic()
        grant = await door.ask(want=job.model["id"], chosen={}, called=job.model["name"], **({"broken": broken} if broken else {}))
        if "refuse" in grant:
            raise Bad(grant.get("status", 503), grant["refuse"], grant.get("code", ""))
        number, job.engine = door.next(), grant["engine"]
        try:
            engine = next((one for one in door.kite.engines if one.key == grant["by"]), None)
            if not engine:
                raise Bad(503, "The add-on with its engine has changed. Try again in a moment.")
            job.facts, job.status, job.began, unloaded = grant["facts"], "running", time.monotonic(), False
            making = asyncio.create_task(engine.make(job, Link(grant["socket"])))

            def stop():                          # the user wants the card back
                nonlocal unloaded
                unloaded = True
                making.cancel()

            door.active[number] = (grant["engine"], stop)
            try:
                made = await making
            except (asyncio.CancelledError, OSError, asyncio.IncompleteReadError) as end:
                if unloaded:
                    raise Bad(503, "The model was unloaded.") from None
                if isinstance(end, asyncio.CancelledError):
                    door.tell(stopped=grant["engine"])    # an engine that ends over this hasn't failed
                raise
            took = time.monotonic() - job.began
            door.active.pop(number, None)
            if job.makes == "music":
                made = [(await sound(data, job.wish.format), SOUNDS[job.wish.format][0]) for data, _ in made]
            if job.makes == "transcript":
                made = [(written(job.wish, job.heard).encode(), TEXTS[job.wish.format])]
            if not made or not all(data for data, _ in made):
                raise Refused("it gave nothing back")
            size = sum(len(data) for data, _ in made)
            for old in sorted((one for one in self.jobs.values() if one.ended), key=lambda one: one.ended):
                if self.held() + size > ROOM:    # what has waited longest makes room
                    self.jobs.pop(old.id, None)
            job.files, job.held = made, size
            door.tell(made=grant["engine"], took=round(took, 2), units=round(job.wish.units, 4))
        finally:
            door.active.pop(number, None)
            door.tell(done=grant["engine"])

    async def cancel(self, job):
        """Stops it, or forgets what it made."""
        if job.ended is not None:
            self.jobs.pop(job.id, None)
            return
        job.task.cancel()
        await asyncio.wait([job.task], timeout=5)
        job.finish("cancelled", "It was stopped.", 499)      # when it hadn't even begun

    # ------------------------------------------------------ what apps are told

    def left(self, job):
        """Seconds, or nothing while nobody can know."""
        now, row = time.monotonic(), self.row(job)
        usual = row["each"] * job.wish.units if row["each"] else None
        if job.began is not None:
            ran = now - job.began
            if job.part >= 0.1:
                return ran * (1 - job.part) / job.part
            return max(1.0, usual - ran) if usual else None
        load = 0 if row["loaded"] else max(1.0, (row["loads_in"] or 0) - (now - job.asked if job.asked else 0)) if row["loads_in"] else None
        return None if usual is None or load is None else load + usual

    def show(self, job):
        status = job.status
        if status == "queued" and job.asked and self.row(job)["loading"]:
            status = "loading"
        seconds = None
        if job.ended is None:
            ahead = []
            for one in self.jobs.values():
                if one is job:
                    break
                if one.ended is None and (one.makes == "transcript") == (job.makes == "transcript"):
                    ahead.append(self.left(one))
            own = self.left(job)
            seconds = None if own is None or None in ahead else round(own + sum(ahead))
        return {"id": job.id, "object": "job", "kind": job.makes, "model": job.model["name"], "status": status,
                "progress": 100 if status == "completed" else min(99, int(job.part * 100)), "seconds_left": seconds,
                "error": {"message": job.error, "code": job.word or job.code} if job.error else None, "count": len(job.files), **({"preview": job.preview} if job.preview else {}), **({"text": joined(one[0] for one in job.heard)} if job.makes == "transcript" else {})}

    def answer(self, job):
        """What OpenAI's API says when it is done."""
        rows = [{"b64_json": base64.b64encode(data).decode(), "seed": job.wish.seed + i} for i, (data, _) in enumerate(job.files)]
        more = {"size": f"{job.wish.width}x{job.wish.height}"} if job.makes == "image" else {"seconds": job.wish.seconds}
        return {"created": int(time.time()), "model": job.model["name"], "output_format": job.wish.format, **more, "data": rows}

    def fetched(self, job, n):
        """Once all of it has been fetched, nothing of it stays."""
        job.taken.add(n)
        if len(job.taken) >= len(job.files):
            self.jobs.pop(job.id, None)
