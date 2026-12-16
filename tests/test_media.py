import os
import shutil
import struct
import subprocess
import tempfile
import unittest
import zlib
from pathlib import Path
from unittest.mock import patch

from panorama_se import cli, media
from panorama_se.wire import get


def png():
    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))

    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 6, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(b"\x00\xff\x00\x00\x80"))
        + chunk(b"IEND", b"")
    )


def gif():
    header = b"GIF89a" + bytes.fromhex("01000100800000 ff0000 0000ff")
    frame = bytes.fromhex("21f904000a000000 2c000000000100010000 0202")
    return header + frame + b"\x44\x01\x00" + frame + b"\x4c\x01\x00;"


class MediaTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def test_unsupported_format_never_touches_usb(self):
        with patch("panorama_se.transport.connect") as usb, self.assertLogs(level="ERROR"):
            self.assertEqual(cli.main(["show", "bad.svg"]), 1)
        usb.assert_not_called()

    def test_offline_preview(self):
        with patch("panorama_se.transport.connect") as usb, \
                patch("panorama_se.media.prepare", return_value=(b"name", None, "file")), \
                patch("panorama_se.media.preview") as preview:
            self.assertEqual(cli.main(["preview", "in.gif", "out.mp4"]), 0)
            preview.assert_called_once_with("file", Path("out.mp4"))
            usb.assert_not_called()

    def test_real_encoding(self):
        if not (os.getenv("PANORAMA_SE_FFMPEG") or shutil.which("ffmpeg")):
            try:
                media.encoder()
            except OSError:
                self.skipTest("FFmpeg not installed")
        for ext, source, kind, frames in (("png", png(), 2, 1), ("gif", gif(), 3, 12)):
            with self.subTest(ext=ext):
                folder = self.folder / ext
                folder.mkdir()
                path = folder / ("example image." + ext)
                path.write_bytes(source)
                name, blob, raw = media.prepare(path, folder, crop=ext == "gif")
                self.assertTrue(name.endswith(f".{ext}.h264_2240x1080".encode()))
                data = blob.read_bytes()
                length, = struct.unpack_from("<I", data)
                meta = data[4:4 + length]
                self.assertEqual((get(meta, 3), get(meta, 8)), (kind, frames))
                self.assertEqual(data[4 + length:], raw.read_bytes())
                output = folder / "result.mp4"
                media.preview(raw, output)
                subprocess.run([media.encoder(), "-v", "error", "-xerror", "-i", str(output),
                                "-f", "null", "-"], timeout=30, check=True)
