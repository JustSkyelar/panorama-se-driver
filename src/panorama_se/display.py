"""Synchronous display transactions over a single open transport."""
from collections.abc import Callable, Iterator
import logging
import secrets
import struct
import time
from pathlib import Path

from .wire import MAX_PACKET, field, fields, get, packet, replace

CHUNK = 256 * 1024
MAX_MEDIA = 500 * 1024**2
LOG = logging.getLogger(__name__)


class ResponseTimeout(TimeoutError):
    """No reply after a complete write. A write timeout is never recoverable here."""


class Display:
    def __init__(self, io: tuple[Callable[[bytes], None], Callable[[float], bytes]]):
        self.send, self.receive = io
        self.buffer = bytearray()

    def read(self, deadline: float) -> bytes:
        while True:
            if len(self.buffer) >= 8:
                size = struct.unpack_from("<I", self.buffer, 4)[0]
                if self.buffer[:4] != b"TRYX" or not 0 < size <= MAX_PACKET:
                    raise ValueError("Invalid TRYX frame")
                if len(self.buffer) >= size + 8:
                    data = bytes(self.buffer[8:8 + size])
                    del self.buffer[:8 + size]
                    return data
            left = deadline - time.monotonic()
            if left <= 0:
                raise ResponseTimeout("Timed out waiting for a complete TRYX frame")
            try:
                chunk = self.receive(left)
            except TimeoutError as error:
                raise ResponseTimeout("USB response timed out") from error
            if not chunk:
                raise OSError("USB read returned no data")
            self.buffer.extend(chunk)

    def request(self, command: int, body: bytes = b"", track: int | None = None) -> bytes:
        transfer = command in (400, 401, 402)
        if track is None:
            track = secrets.randbits(63) or 1
        self.send(packet(command, body, int(not transfer), track))
        deadline = time.monotonic() + (30 if transfer else 0.6 if command == 200 else 5)
        for _ in range(128):
            response = self.read(deadline)
            if get(response, 822, None) is not None:
                raise OSError("Display reported an application exception")
            if any(k in (10, 820, 821, 987) for k, _, _ in fields(response)):
                continue
            header = get(response, 1, None)
            if header is None or get(header, 2, 0) != track:
                continue
            if get(header, 1, 0) not in ((0, 1) if transfer else (1,)) or get(header, 3, 0):
                raise ValueError("Unexpected response header")
            error = get(get(response, 2), 1, 0)
            if error:
                raise OSError(f"Command {command} rejected with code {error}")
            result = get(response, command + 400, None)
            if not isinstance(result, bytes):
                raise ValueError(f"Unexpected response to command {command}")
            if transfer and get(result, 1, 0):
                raise OSError(f"Upload failed with status {get(result, 1)}")
            return result
        raise OSError("Too many unrelated responses")

    def info(self) -> tuple[str, str]:
        info = self.request(100, field(1, b"NA"), 0)
        values = (get(info, 4), get(info, 3))
        if not all(isinstance(value, bytes) for value in values):
            raise ValueError("Invalid device identity")
        return tuple(value.decode(errors="replace") for value in values)

    def begin(self) -> None:
        product, firmware = self.info()
        LOG.info("Model %r, firmware %r", product, firmware)
        if product != "PanoSE_CV":
            raise ValueError(f"Unsupported display {product!r}")
        self.request(102, field(1, b"NA"), 0)
        self.request(101, field(1, 1), 0)
        self.ping()

    def ping(self) -> None:
        self.send(packet(10, field(1, b"hello?"), 0, 0))

    def catalog(self) -> Iterator[tuple[bytes, int]]:
        for tag, entry, _ in fields(self.request(103)):
            if tag != 1:
                continue
            if not isinstance(get(entry, 1), bytes) or not isinstance(get(entry, 2), bytes):
                raise ValueError("Invalid media catalog entry")
            name = get(entry, 1).replace(b"\\", b"/").split(b"/")[-1]
            ext = get(entry, 2)
            if ext and not name.lower().endswith(ext.lower()):
                name += b"." + ext.lstrip(b".")
            size = get(entry, 3, 0)
            if not isinstance(size, int):
                raise ValueError("Invalid media size")
            yield name, size

    def upload(self, name: bytes, path: Path) -> None:
        size = path.stat().st_size
        if not 0 < size <= MAX_MEDIA:
            raise ValueError("Empty file or file larger than 500 MiB")
        for existing, length in self.catalog():
            if existing == name:
                if size != length:
                    raise ValueError("Existing file has a different size")
                LOG.info("Reusing existing media")
                return
        track = secrets.randbits(63) or 1
        with path.open("rb") as stream:
            self.request(400, field(1, name) + field(2, size), track)
            remaining = size
            while remaining:
                block = stream.read(min(CHUNK, remaining))
                if not block:
                    raise OSError("File truncated during transfer")
                self.request(401, field(1, block), track)
                remaining -= len(block)
                LOG.debug("Uploaded %d of %d bytes", size - remaining, size)
            self.request(402, field(1, b"media"), track)
        if (name, size) not in self.catalog():
            raise OSError("Device catalog did not confirm the upload")

    def apply(self, name: bytes) -> None:
        current = self.request(104)
        work = get(current, 3, None)
        if work is None:
            raise ValueError("Missing work configuration, refusing to modify display")
        single = replace(work, {1: None, 2: None, 3: name})
        updated = b"".join(
            field(3, single) if k == 3 else raw for k, _, raw in fields(current)
        )
        try:
            self.request(200, updated)
        except ResponseTimeout:
            # PanoSE_CV 5.10.4 stores the selection without replying to 200.
            # Do not repeat the write. Require an exact readback below.
            if self.buffer:
                raise
        check = get(self.activate(), 3)
        if get(check, 3) != name or get(check, 1, 0) or get(check, 2, 0):
            raise OSError("Device did not confirm media selection")

    def activate(self) -> bytes:
        current = self.request(104)
        # One layout trigger per activation. Never repeat it on the ping timer.
        self.send(packet(201, b"", 1, secrets.randbits(63) or 1))
        return current

    def hold(self, stop: Callable[[], bool] | None = None) -> None:
        while stop is None or not stop():
            deadline = time.monotonic() + 1
            try:
                while True:
                    msg = self.read(deadline)
                    if get(msg, 822, None) is not None or get(get(msg, 2), 1, 0):
                        raise OSError("Display reported a playback error")
            except ResponseTimeout:
                if self.buffer:
                    raise
                self.ping()
