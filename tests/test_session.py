import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from panorama_se import autostart, session


class SessionTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, LOCALAPPDATA=str(self.home),
                                     XDG_STATE_HOME=str(self.home), XDG_CONFIG_HOME=str(self.home)))

    def test_foreground_exclusion_and_release(self):
        with session.foreground():
            self.assertTrue(session.busy("foreground"))
            with self.assertRaises(OSError), session.foreground():
                self.fail("duplicate session")
        self.assertFalse(session.busy("foreground"))

    def test_retry_after_disconnect(self):
        with patch("panorama_se.session.transport.connect", side_effect=OSError("offline")), \
                patch("panorama_se.session.time.sleep") as wait, self.assertLogs(level="WARNING"):
            wait.side_effect = lambda _: (session.state_dir() / "stop").touch()
            session.serve()
        self.assertFalse(session.busy("usb"))
        self.assertFalse(session.busy("service"))

    def test_desktop_login_round_trip(self):
        with patch.object(sys, "platform", "linux"), \
                patch.object(sys, "executable", "/path with spaces/100%/python"):
            autostart.configure(True)
            entry = self.home / "autostart/panorama-se.desktop"
            self.assertIn('Exec="/path with spaces/100%%/python" -P -m panorama_se serve',
                          entry.read_text(encoding="utf-8"))
            autostart.configure(True)
            autostart.configure(False)
            self.assertFalse(entry.exists())
            self.assertTrue((session.state_dir() / "stop").exists())

    def test_existing_entry_preserved(self):
        with patch.object(sys, "platform", "linux"):
            folder = self.home / "autostart"
            folder.mkdir()
            entry = folder / "panorama-se.desktop"
            entry.write_text("custom", encoding="utf-8")
            for enabled in (True, False):
                with self.assertRaises(ValueError):
                    autostart.configure(enabled)
            self.assertEqual(entry.read_text(encoding="utf-8"), "custom")
