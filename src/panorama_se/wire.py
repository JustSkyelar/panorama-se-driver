"""Small protobuf subset for the Panorama SE printer interface."""
import struct
from collections.abc import Iterator

MAX_PACKET = 1 << 20


def varint(number: int) -> bytes:
    if not 0 <= number < 1 << 64:
        raise ValueError("Expected an unsigned 64-bit integer")
    out = bytearray()
    while number >= 128:
        out.append(128 | (number & 127))
        number >>= 7
    out.append(number)
    return bytes(out)


def field(tag: int, value: bytes | int) -> bytes:
    if isinstance(value, int):
        return varint(tag << 3) + varint(value)
    return varint(tag << 3 | 2) + varint(len(value)) + value


def fields(data: bytes) -> Iterator[tuple[int, bytes | int, bytes]]:
    if not isinstance(data, bytes):
        raise ValueError('Expected a binary protobuf message')
    pos = 0

    def integer():
        nonlocal pos
        result = 0
        for shift in range(0, 70, 7):
            if pos == len(data):
                break
            b = data[pos]
            pos += 1
            result |= (b & 127) << shift
            if b < 128 and result < 1 << 64:
                return result
        raise ValueError("Invalid protobuf varint")

    while pos < len(data):
        start = pos
        tag, kind = divmod(integer(), 8)
        if not 0 < tag < 1 << 29 or kind not in (0, 1, 2, 5):
            raise ValueError("Invalid protobuf field")
        if kind == 0:
            value = integer()
        else:
            size = integer() if kind == 2 else (8 if kind == 1 else 4)
            if size > len(data) - pos:
                raise ValueError("Truncated message")
            value = data[pos:pos + size]
            pos += size
        yield tag, value, data[start:pos]


def get(data, tag, default=b""):
    if not isinstance(data, bytes):
        raise ValueError(f'Expected a message while reading field {tag}')
    matches = [v for k, v, _ in fields(data) if k == tag]
    if len(matches) > 1:
        raise ValueError(f"Duplicate field {tag}")
    return matches[0] if matches else default


def replace(data, changes):
    # Copy unknown fields verbatim, including fixed-width fields.
    return (b"".join(raw for k, _, raw in fields(data) if k not in changes)
            + b"".join(field(k, v) for k, v in changes.items() if v is not None))


def packet(command: int, body: bytes, version: int, track: int) -> bytes:
    header = (field(1, version) if version else b"") + (field(2, track) if track else b"")
    payload = field(1, header) + field(command, body)
    return b"TRYX" + struct.pack("<I", len(payload)) + payload
