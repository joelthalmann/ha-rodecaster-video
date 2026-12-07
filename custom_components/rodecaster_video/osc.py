"""Minimal OSC encoder/decoder for the RØDECaster Video TCP protocol.

The RØDECaster Video speaks OSC over TCP (default port 10024). Every OSC
packet is prefixed with a 4-byte *little-endian* signed length. The OSC
payload itself is standard (big-endian) OSC 1.0.

No external dependencies so the integration installs without pip packages.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import struct
from typing import Any

# Refuse frames bigger than this; protects against a corrupted stream.
MAX_FRAME_SIZE = 16 * 1024 * 1024


@dataclass
class OscMessage:
    """A decoded OSC message."""

    address: str
    args: list[Any] = field(default_factory=list)


class OscDecodeError(ValueError):
    """Raised when an OSC packet cannot be decoded."""


def _pad4(data: bytes) -> bytes:
    return data + b"\x00" * (-len(data) % 4)


def _encode_string(value: str) -> bytes:
    return _pad4(value.encode("utf-8") + b"\x00")


def encode_message(address: str, *args: Any) -> bytes:
    """Encode an OSC message (without TCP framing)."""
    tags = ","
    payload = b""
    for arg in args:
        if isinstance(arg, bool):
            tags += "T" if arg else "F"
        elif isinstance(arg, int):
            tags += "i"
            payload += struct.pack(">i", arg)
        elif isinstance(arg, float):
            tags += "f"
            payload += struct.pack(">f", arg)
        elif isinstance(arg, str):
            tags += "s"
            payload += _encode_string(arg)
        elif isinstance(arg, (bytes, bytearray)):
            tags += "b"
            payload += struct.pack(">I", len(arg)) + _pad4(bytes(arg))
        else:
            raise TypeError(f"Unsupported OSC argument type: {type(arg)!r}")
    return _encode_string(address) + _encode_string(tags) + payload


def frame(packet: bytes) -> bytes:
    """Add the RØDECaster 4-byte little-endian length prefix."""
    return struct.pack("<i", len(packet)) + packet


def _read_string(data: bytes, offset: int) -> tuple[str, int]:
    end = data.find(b"\x00", offset)
    if end < 0:
        raise OscDecodeError("Unterminated OSC string")
    value = data[offset:end].decode("utf-8", errors="replace")
    return value, (end + 4) & ~3


def _decode_message(data: bytes) -> OscMessage:
    address, offset = _read_string(data, 0)
    if offset >= len(data):
        return OscMessage(address)
    tags, offset = _read_string(data, offset)
    if not tags.startswith(","):
        return OscMessage(address)

    args: list[Any] = []
    for tag in tags[1:]:
        if tag == "i":
            args.append(struct.unpack_from(">i", data, offset)[0])
            offset += 4
        elif tag == "f":
            args.append(struct.unpack_from(">f", data, offset)[0])
            offset += 4
        elif tag == "h":
            args.append(struct.unpack_from(">q", data, offset)[0])
            offset += 8
        elif tag == "d":
            args.append(struct.unpack_from(">d", data, offset)[0])
            offset += 8
        elif tag in ("s", "S"):
            value, offset = _read_string(data, offset)
            args.append(value)
        elif tag == "b":
            size = struct.unpack_from(">I", data, offset)[0]
            offset += 4
            args.append(bytes(data[offset : offset + size]))
            offset += size + (-size % 4)
        elif tag == "T":
            args.append(True)
        elif tag == "F":
            args.append(False)
        elif tag in ("N", "I"):
            args.append(None)
        else:
            # Unknown type: we cannot know its size, stop parsing args.
            break
    return OscMessage(address, args)


def decode_packet(data: bytes) -> list[OscMessage]:
    """Decode an OSC message or bundle into a flat list of messages."""
    try:
        if data.startswith(b"#bundle\x00"):
            messages: list[OscMessage] = []
            offset = 16  # "#bundle\0" + 8 byte timetag
            while offset + 4 <= len(data):
                size = struct.unpack_from(">i", data, offset)[0]
                offset += 4
                if size <= 0 or offset + size > len(data):
                    break
                messages.extend(decode_packet(data[offset : offset + size]))
                offset += size
            return messages
        if data.startswith(b"/"):
            return [_decode_message(data)]
    except (struct.error, IndexError) as err:
        raise OscDecodeError(str(err)) from err
    return []


class FrameReader:
    """Reassembles length-prefixed OSC packets from a TCP byte stream."""

    def __init__(self) -> None:
        self._buffer = bytearray()

    def feed(self, data: bytes) -> list[bytes]:
        """Add received bytes, return all complete packets."""
        self._buffer.extend(data)
        packets: list[bytes] = []
        while len(self._buffer) >= 4:
            (length,) = struct.unpack_from("<i", self._buffer, 0)
            if length <= 0:
                del self._buffer[:4]
                continue
            if length > MAX_FRAME_SIZE:
                # Stream is out of sync; drop everything and start over.
                self._buffer.clear()
                break
            if len(self._buffer) < length + 4:
                break
            packets.append(bytes(self._buffer[4 : 4 + length]))
            del self._buffer[: 4 + length]
        return packets
