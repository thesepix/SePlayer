"""Überflüssige Einträge finden, entfernen und zurückholen (seplayer/tidy.py)."""
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from mutagen.flac import FLAC  # noqa: E402
from mutagen.id3 import COMM, ID3, POPM, PRIV, TIT2, TXXX  # noqa: E402

from seplayer import tidy  # noqa: E402

FRAME = b"\xff\xfb\x90\x00" + bytes(413)  # 128 kbps, 44,1 kHz
STREAMINFO = bytes.fromhex("10001000" + "00" * 6 + "0ac442f000000000" + "00" * 16)


def make_flac(path, **tags):
    with open(path, "wb") as fh:
        fh.write(b"fLaC\x80\x00\x00\x22" + STREAMINFO)
    audio = FLAC(path)
    for name, value in (tags or {"albumartist": "Band", "album artist": "Band", "ensemble": "band ", "comment": "Breakcore All",
                                 "traktor4": "abc", "rating": "100"}).items():
        audio[name.replace("_", " ")] = value
    audio.save()


def make_mp3(path):
    with open(path, "wb") as fh:
        fh.write(FRAME * 20)
    tag = ID3()
    for frame in (TIT2(encoding=3, text="Titel"), TXXX(encoding=3, desc="TraktorPeakDB", text="0.0"),
                  TXXX(encoding=3, desc="TraktorReleaseDate", text="2002/01/01"), TXXX(encoding=3, desc="TraktorRemixer", text="Wer"),
                  TXXX(encoding=3, desc="DJTAGS", text="Breakcore"), PRIV(owner="TRAKTOR4", data=b"abc"),
                  POPM(email="traktor@native-instruments.de", rating=255), COMM(encoding=3, lang="eng", desc="", text="Breakcore All")):
        tag.add(frame)
    tag.save(path, v2_version=3)


class TestTidy(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)
        patcher = mock.patch.dict(os.environ, {"SEPLAYER_CONFIG_DIR": os.path.join(self.dir, "cfg")})
        patcher.start()
        self.addCleanup(patcher.stop)

    def flac(self, **tags):
        path = os.path.join(self.dir, "a.flac")
        make_flac(path, **tags)
        return path

    def test_only_equal_copies_go_and_return(self):
        path = self.flac()
        before = dict(FLAC(path).tags)
        self.assertEqual(tidy.look(path), (path, "artist", "Band", ("album artist", "ensemble")))
        self.assertTrue(tidy.clean(path, "1"))
        after = dict(FLAC(path).tags)
        self.assertEqual(after, {k: v for k, v in before.items() if k not in ("album artist", "ensemble")})
        self.assertIsNone(tidy.look(path))
        entry, = tidy.last_run()
        self.assertTrue(tidy.restore(entry))
        self.assertEqual(dict(FLAC(path).tags), before)
        tidy.restored("1")
        self.assertEqual(tidy.last_run(), [])

    def test_different_or_single_names_stay(self):
        for tags in ({"albumartist": "Band", "album_artist": "Andere"}, {"album_artist": "Band", "ensemble": "Band"},
                     {"albumartist": ["Band", "Gast"], "ensemble": ["Band", "Gast"]}, {"albumartist": "Band"}):
            with self.subTest(tags):
                self.assertIsNone(tidy.look(self.flac(**tags)))

    def test_same_name_twice_in_one_field(self):
        path = self.flac(albumartist=["Band", "Band"])
        self.assertEqual(tidy.look(path).gone, ("albumartist",))
        self.assertTrue(tidy.clean(path, "1"))
        self.assertEqual(FLAC(path)["albumartist"], ["Band"])
        self.assertTrue(tidy.restore(tidy.last_run()[0]))
        self.assertEqual(FLAC(path)["albumartist"], ["Band", "Band"])

    def test_old_traktor_goes_everything_else_stays(self):
        path = os.path.join(self.dir, "a.mp3")
        make_mp3(path)
        before = set(ID3(path))
        self.assertEqual(tidy.look(path)[1:], ("traktor", "", ("TraktorPeakDB",)))  # das Datum steht sonst nirgends
        self.assertTrue(tidy.clean(path, "1"))
        self.assertEqual(before - set(ID3(path)), {"TXXX:TraktorPeakDB"})
        self.assertTrue(tidy.restore(tidy.last_run()[0]))
        self.assertEqual(set(ID3(path)), before)

    def test_nothing_is_written_without_a_note(self):
        path = self.flac()
        with open(path, "rb") as fh:
            before = fh.read()
        with mock.patch.object(tidy, "_note", side_effect=OSError("voll")):
            self.assertFalse(tidy.clean(path, "1"))
        with open(path, "rb") as fh:
            self.assertEqual(fh.read(), before)


if __name__ == "__main__":
    unittest.main()
