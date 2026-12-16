import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from panorama_se.display import CHUNK, Display, ResponseTimeout
from panorama_se.wire import field, fields, get, packet
from panorama_se.media import media_header


class DisplayTests(unittest.TestCase):
    def test_device_info(self):
        send = Mock()
        data = packet(10, b"", 0, 0) + packet(500, field(4, b"PanoSE_CV"), 1, 0)
        display = Display((send, Mock(side_effect=[data[:4], data[4:10], data[10:]])))
        self.assertEqual(display.info(), ("PanoSE_CV", ""))
        send.assert_called_once_with(bytes.fromhex("545259580b0000000a020801a206040a024e41"))

    def test_malformed(self):
        for invalid in [b"\x0a\x02x", b"\x80", b"\x00"]:
            with self.assertRaises(ValueError):
                list(fields(invalid))

    def test_metadata(self):
        data = media_header(True, 119)
        self.assertEqual(len(data), 70)
        self.assertEqual(get(data[4:], 1), 0x4D584844)
        self.assertEqual(get(data[4:], 5), 60)
        still = media_header(False, 1)[4:]
        self.assertEqual([get(still, k) for k in (3, 5, 6, 7, 8)], [2, 30, 2240, 1080, 1])

    def test_config_preservation(self):
        original = field(3, field(1, 1) + field(4, b"left")) + field(5, b"settings")
        expected = field(3, field(3, b"new"))
        display = Display((Mock(), None))
        display.request = Mock(side_effect=[original, ResponseTimeout(), expected])
        display.apply(b"new")
        updated = display.request.call_args_list[1].args[1]
        self.assertEqual(get(updated, 5), b"settings")
        self.assertEqual(get(get(updated, 3), 4), b"left")
        self.assertEqual(get(get(updated, 3), 3), b"new")
        display.request = Mock(side_effect=[original, ResponseTimeout(), original])
        with self.assertRaises(OSError):
            display.apply(b"new")

    def test_transfer(self):
        display = Display((Mock(), None))
        display.request = Mock(side_effect=[b"", b"", b"", b"", b"", field(1, field(1, b"demo") + field(3, CHUNK+1))])
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "data"
            path.write_bytes(b"x" * (CHUNK + 1))
            display.upload(b"demo", path)
        calls = [c.args for c in display.request.call_args_list]
        self.assertEqual([c[0] for c in calls], [103, 400, 401, 401, 402, 103])
        self.assertEqual(len({c[2] for c in calls[1:-1]}), 1)
        self.assertEqual(get(calls[3][1], 1), b"x")

    def test_session_only_triggers_layout_once(self):
        send = Mock()
        display = Display((send, None))
        display.request = Mock(return_value=b"config")
        display.read = Mock(side_effect=ResponseTimeout())
        self.assertEqual(display.activate(), b"config")
        display.hold(lambda: display.read.call_count >= 4)
        display.request.assert_called_once_with(104)
        sent = [call.args[0] for call in send.call_args_list]
        self.assertEqual(get(sent[0][8:], 201, None), b"")
        self.assertEqual(sent[1:], [packet(10, field(1, b"hello?"), 0, 0)] * 4)

    def test_write_timeout_never_treated_as_silent_ack(self):
        display = Display((Mock(), None))
        display.request = Mock(side_effect=[field(3, b""), TimeoutError()])
        with self.assertRaises(TimeoutError):
            display.apply(b"new")
        self.assertEqual(display.request.call_count, 2)

    def test_bad_header_and_truncated_frame(self):
        for frame in (b"BAD!" + bytes(4), b"TRYX" + b"\xff" * 4):
            with self.assertRaises(ValueError):
                Display((Mock(), Mock(return_value=frame))).info()
        display = Display((Mock(), Mock(side_effect=[b"TRY", TimeoutError()])))
        with self.assertRaises(ResponseTimeout):
            display.hold()

    def test_unrelated_track_is_ignored(self):
        data = packet(504, b"wrong", 1, 2) + packet(504, b"right", 1, 3)
        display = Display((Mock(), Mock(return_value=data)))
        self.assertEqual(display.request(104, track=3), b"right")

    def test_unsupported_model_stops_before_configuration(self):
        display = Display((Mock(), None))
        display.request = Mock(return_value=field(4, b"other"))
        with self.assertRaises(ValueError):
            display.begin()
        display.request.assert_called_once_with(100, field(1, b"NA"), 0)

    def test_rejection(self):
        reply = packet(800, field(1, 1), 0, 123)
        display = Display((Mock(), Mock(return_value=reply)))
        with self.assertRaises(OSError):
            display.request(400, b"", 123)


if __name__ == "__main__":
    unittest.main()
