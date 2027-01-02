"""Just enough HTTP, and strict about it: one request on a connection, and
anything that could be read in two ways is refused."""

import asyncio
import json
import re

HEAD, BODY = 64 << 10, 100 << 20
TOKEN = re.compile(rb"^[A-Za-z0-9!#$%&'*+.^_`|~-]+$")
REASONS = {200: "OK", 202: "Accepted", 204: "No Content", 400: "Bad Request", 401: "Unauthorized", 403: "Forbidden", 404: "Not Found", 405: "Method Not Allowed",
           408: "Request Timeout", 409: "Conflict", 413: "Content Too Large", 431: "Request Header Fields Too Large", 500: "Internal Server Error",
           502: "Bad Gateway", 503: "Service Unavailable", 505: "HTTP Version Not Supported"}


class Bad(Exception):
    def __init__(self, status, text, code=""):
        super().__init__(text)
        self.status, self.text, self.code = status, text, code       # code: a word for apps, where the number says too little


def parse_head(data):
    """(first line's three words, {name: value}). Names in lower case."""
    lines = data.split(b"\r\n")
    if any(b"\n" in line or b"\r" in line or b"\0" in line for line in lines):
        raise Bad(400, "This request has broken lines.")
    first = lines[0].split(b" ")
    if len(first) != 3 or not first[1]:
        raise Bad(400, "This isn't an HTTP request.")
    headers = {}
    for line in lines[1:]:
        name, colon, value = line.partition(b":")
        if not colon or not TOKEN.match(name):
            raise Bad(400, "This request has a broken header.")
        key = name.lower().decode()
        if key in headers and key in ("host", "content-length", "transfer-encoding", "origin", "content-type", "authorization", "x-api-key"):
            raise Bad(400, f"This request has {key} twice.")
        headers[key] = value.strip().decode("latin-1")
    return [part.decode("latin-1") for part in first], headers


async def read_head(reader, seconds=10):
    try:
        data = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), seconds)
    except asyncio.IncompleteReadError:
        return None
    except asyncio.LimitOverrunError:
        raise Bad(431, "The headers of this request are too long.") from None
    except asyncio.TimeoutError:
        raise Bad(408, "This request didn't arrive in time.") from None
    return parse_head(data[:-4])


async def read_body(reader, headers, budget):
    """The whole body. `budget(count)` is asked before memory is used for it."""
    length, coding = headers.get("content-length"), headers.get("transfer-encoding")
    if length is not None and coding is not None:
        raise Bad(400, "This request gives its length in two ways.")

    async def take(wait):
        try:
            return await asyncio.wait_for(wait, 30)
        except asyncio.TimeoutError:
            raise Bad(408, "This request stopped arriving.") from None
        except (asyncio.IncompleteReadError, asyncio.LimitOverrunError):
            raise Bad(400, "This request is incomplete.") from None

    if coding is not None:
        if coding.lower() != "chunked":
            raise Bad(400, "Kite can't read this kind of request.")
        parts, total = [], 0
        while True:
            line = (await take(reader.readuntil(b"\r\n")))[:-2].split(b";")[0].strip()
            if not re.fullmatch(rb"[0-9A-Fa-f]{1,8}", line):
                raise Bad(400, "This request is broken.")
            size = int(line, 16)
            total += size
            if total > BODY:
                raise Bad(413, "This request is larger than 100 MB.")
            if size == 0:
                for _ in range(32):  # trailers, which nobody needs
                    if await take(reader.readuntil(b"\r\n")) == b"\r\n":
                        return b"".join(parts)
                raise Bad(400, "This request is broken.")
            budget(size)
            parts.append(await _exactly(reader, size, take))
            if await take(reader.readexactly(2)) != b"\r\n":
                raise Bad(400, "This request is broken.")
    if length is None:
        return b""
    if not re.fullmatch(r"\d{1,12}", length):
        raise Bad(400, "This request gives a broken length.")
    if int(length) > BODY:
        raise Bad(413, "This request is larger than 100 MB.")
    budget(int(length))
    return await _exactly(reader, int(length), take)


async def _exactly(reader, size, take):
    """A slow but steady sender is fine; one that stops for 30 seconds isn't."""
    parts = []
    while size:
        part = await take(reader.read(min(size, 1 << 20)))
        if not part:
            raise Bad(400, "This request is incomplete.")
        parts.append(part)
        size -= len(part)
    return b"".join(parts)


def head(status, headers):
    lines = [f"HTTP/1.1 {status} {REASONS.get(status, 'Status')}"] + [f"{name}: {value}" for name, value in headers.items()]
    return ("\r\n".join(lines) + "\r\n\r\n").encode("latin-1", "replace")


def answer(status, value, headers=None):
    body = b"" if value is None else json.dumps(value, ensure_ascii=False).encode()
    return head(status, {"Content-Type": "application/json", "Content-Length": len(body), "Connection": "close", **(headers or {})}) + body


def error(status, text, headers=None, code=""):
    kind = "invalid_request_error" if status < 500 else "server_error"
    return answer(status, {"error": {"message": text, "type": kind, "code": code or status, "param": None}}, headers)
