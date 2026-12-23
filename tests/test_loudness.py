"""Gleiche Lautstärke: messen, merken, umrechnen."""
import math
import os
import shutil
import struct
import tempfile
import unittest
import wave
from unittest import mock

from seplayer import loudness
from seplayer.fileops import find_ffmpeg


def tone(path, level, seconds=3):
    with wave.open(path, "wb") as w:
        w.setparams((1, 2, 22050, 0, "NONE", ""))
        w.writeframes(b"".join(struct.pack("<h", int(32767 * level * math.sin(2 * math.pi * 997 * n / 22050)))
                               for n in range(int(22050 * seconds))))


class TestLoudness(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="seplayer_laut_")
        self.addCleanup(shutil.rmtree, self.dir, True)
        patcher = mock.patch.dict(os.environ, {"SEPLAYER_CONFIG_DIR": self.dir})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.meter = loudness.Loudness()
        self.addCleanup(self.meter.close)

    def path(self, name):
        return os.path.join(self.dir, name)

    def test_factor(self):
        self.assertAlmostEqual(loudness.factor(loudness.TARGET), 1)
        self.assertAlmostEqual(loudness.factor(loudness.TARGET + 20), 0.1)
        self.assertEqual(loudness.factor(None), loudness.factor(loudness.TYPICAL))
        self.assertEqual(loudness.factor(-60), loudness.factor(-40))  # Anheben hat eine Grenze

    def test_parse(self):
        self.assertEqual(loudness.parse("  Integrated loudness:\n    I:         -8.3 LUFS\n    Threshold: -18 LUFS"), -8.3)
        self.assertIsNone(loudness.parse("I: -70.0 LUFS"))
        self.assertIsNone(loudness.parse("Invalid data"))

    @unittest.skipUnless(find_ffmpeg(), "ffmpeg fehlt")
    def test_measure_and_remember(self):
        tone(self.path("laut.wav"), 0.8)
        tone(self.path("leise.wav"), 0.08)
        _done, loud = self.meter.get(self.path("laut.wav"), 3)
        _done, quiet = self.meter.get(self.path("leise.wav"), 3)
        self.assertAlmostEqual(loud - quiet, 20, delta=0.3)
        with mock.patch.object(self.meter, "_measure", side_effect=AssertionError):
            self.assertEqual(self.meter.get(self.path("laut.wav"), 3), (True, loud))
        with mock.patch.object(self.meter, "_measure", return_value=(True, -5.0)):  # anderer Titel, gleicher Name
            self.assertEqual(self.meter.get(self.path("laut.wav"), 200), (True, -5.0))

    @unittest.skipUnless(find_ffmpeg(), "ffmpeg fehlt")
    def test_unreadable_file_is_not_remembered(self):
        with open(self.path("kaputt.mp3"), "wb") as fh:
            fh.write(b"<html>")
        self.assertEqual(self.meter.get(self.path("kaputt.mp3"), 0), (False, None))
        self.assertEqual(self.meter.db.execute("SELECT count(*) FROM loudness").fetchone(), (0,))


if __name__ == "__main__":
    unittest.main()
