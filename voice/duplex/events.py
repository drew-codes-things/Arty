import asyncio
import hashlib
import hmac
import json
import re

MAX_HEADER_BYTES = 4096
MAX_DATA_BYTES = 4096
MAX_PAYLOAD_BYTES = 64 * 1024
NONCE = re.compile(r"[0-9a-f]{32}")


class HungUp(Exception):
    pass


class NotAnEvent(ValueError):
    pass


def is_a_nonce(given) -> bool:
    return isinstance(given, str) and NONCE.fullmatch(given) is not None


def proof(secret: str, side: str, callers_nonce: str, services_nonce: str) -> str:
    return hmac.new(secret.encode(), f"{side} {callers_nonce} {services_nonce}".encode(), hashlib.sha256).hexdigest()


def encode(kind: str, data: dict | None = None, payload: bytes = b"") -> bytes:
    body = json.dumps(data).encode() if data else b""
    header = {"type": kind, "data_length": len(body), "payload_length": len(payload)}
    return json.dumps(header).encode() + b"\n" + body + payload


async def read_line(reader: asyncio.StreamReader) -> bytes:
    try:
        return await reader.readuntil(b"\n")
    except (asyncio.IncompleteReadError, ConnectionError):
        raise HungUp() from None
    except asyncio.LimitOverrunError:
        raise NotAnEvent("the header is too long") from None


async def read_exactly(reader: asyncio.StreamReader, size: int) -> bytes:
    try:
        return await reader.readexactly(size) if size else b""
    except (asyncio.IncompleteReadError, ConnectionError):
        raise HungUp() from None


def parsed(raw: bytes) -> dict:
    try:
        found = json.loads(raw)
    except (ValueError, RecursionError):
        raise NotAnEvent("that isn't JSON") from None
    if not isinstance(found, dict):
        raise NotAnEvent("that isn't a JSON object")
    return found


def length_in(header: dict, name: str, most: int) -> int:
    length = header.get(name, 0)
    if type(length) is not int or not 0 <= length <= most:
        raise NotAnEvent(f"{name} must be a whole number from 0 to {most}")
    return length


async def read(reader: asyncio.StreamReader) -> tuple[str, dict, bytes]:
    header = parsed(await read_line(reader))
    data_length = length_in(header, "data_length", MAX_DATA_BYTES)
    payload_length = length_in(header, "payload_length", MAX_PAYLOAD_BYTES)
    data = parsed(await read_exactly(reader, data_length)) if data_length else {}
    return str(header.get("type", "")), data, await read_exactly(reader, payload_length)
