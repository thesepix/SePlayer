"""Schutz vor Datenverlust: gesperrte und beschädigte Dateien, v2.3-Angaben, mehrere Werte, Umbenennen, Fehlerdatei."""
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from mutagen.flac import FLAC  # noqa: E402
from mutagen.id3 import ID3, TDAT, TIT2, TPE1, TRCK, TSOP, TYER  # noqa: E402

from seplayer import errorlog, fileops  # noqa: E402
from seplayer import state as statelib  # noqa: E402
from seplayer import tags as taglib  # noqa: E402

FRAME = b"\xff\xfb\x90\x00" + bytes(413)  # 128 kbps, 44,1 kHz


class TestSafety(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.mp3 = os.path.join(self.dir, "a.mp3")
        with open(self.mp3, "wb") as fh:
            fh.write(FRAME * 20)
        tag = ID3()
        for frame in (TIT2(encoding=1, text="Titel"), TPE1(encoding=1, text=["Eins", "Zwei"]), TYER(encoding=0, text="1997"),
                      TDAT(encoding=0, text="2807"), TSOP(encoding=0, text="Sortiert"), TRCK(encoding=0, text="3/12")):
            tag.add(frame)
        tag.save(self.mp3, v2_version=3, v23_sep=None)

    def head(self):
        with open(self.mp3, "rb") as fh:
            return fh.read(2000)

    def test_unreadable_tag_is_never_replaced(self):
        before = self.head()
        real = taglib.ID3

        def locked(*args, **more):
            if args:
                raise PermissionError(13, "gesperrt")
            return real(**more)
        with mock.patch.object(taglib, "ID3", locked), mock.patch.object(taglib.time, "sleep"):
            for write in (lambda: taglib.write_rating(self.mp3, 4), lambda: taglib.write_dj(self.mp3, "Breakcore"),
                          lambda: taglib.write_metadata(self.mp3, {"title": "x"}), lambda: taglib.write_cover(self.mp3, b"x")):
                self.assertFalse(write())
        self.assertEqual(self.head(), before)

    def test_waits_for_a_locked_file(self):
        real, tries = taglib.ID3, []

        def locked_once(*args, **more):
            if args and not tries:
                tries.append(1)
                raise taglib.MutagenError(PermissionError(13, "gesperrt"))  # so verpackt es mutagen
            return real(*args, **more)
        with mock.patch.object(taglib, "ID3", locked_once), mock.patch.object(taglib.time, "sleep"):
            self.assertTrue(taglib.write_rating(self.mp3, 4))
        meta = taglib.read_metadata(self.mp3)
        self.assertEqual((meta["title"], meta["rating"]), ("Titel", 4))

    def test_read_only_file(self):
        os.chmod(self.mp3, 0o444)
        self.assertTrue(taglib.write_rating(self.mp3, 3))
        self.assertEqual(taglib.read_rating(self.mp3), 3)

    def test_old_tag_version_keeps_its_year(self):
        self.assertTrue(taglib.write_rating(self.mp3, 4))
        head = self.head()
        self.assertEqual((head[3], b"TYER" in head, b"TDAT" in head, b"TDRC" in head, b"TSOP" in head), (3, True, True, False, True))
        self.assertEqual(ID3(self.mp3)["TPE1"].text, ["Eins", "Zwei"])
        self.assertTrue(taglib.write_metadata(self.mp3, {"year": "1997-07"}))
        self.assertEqual(taglib.read_metadata(self.mp3)["date"], "1997-07")
        self.assertIn(b"TYER", self.head())

    def test_other_values_survive_saving(self):
        meta = taglib.read_metadata(self.mp3)
        self.assertTrue(taglib.write_metadata(self.mp3, {"title": "Neu", "artist": meta["artist"], "track": meta["track"]}))
        tag = ID3(self.mp3)
        self.assertEqual((tag["TIT2"].text, tag["TPE1"].text, tag["TRCK"].text), (["Neu"], ["Eins", "Zwei"], ["03/12"]))
        self.assertTrue(taglib.write_metadata(self.mp3, {"artist": "Drei", "track": ""}))
        tag = ID3(self.mp3)
        self.assertEqual((tag["TPE1"].text, "TRCK" in tag), (["Drei"], False))

    def test_flac_keeps_second_genre(self):
        path = os.path.join(self.dir, "a.flac")
        info = (4096).to_bytes(2, "big") * 2 + bytes(6) + bytes.fromhex("0ac442f000000000") + bytes(16)
        with open(path, "wb") as fh:
            fh.write(b"fLaC\x80\x00\x00\x22" + info)
        audio = FLAC(path)
        audio.add_tags()
        audio["genre"] = ["Breakcore", "Glitch"]
        audio.save()
        self.assertTrue(taglib.write_metadata(path, {"genre": "Breakcore", "title": "T"}))
        self.assertEqual(FLAC(path)["genre"], ["Breakcore", "Glitch"])

    def test_rename_only_changes_case(self):
        track = {"path": self.mp3, "filename": "a.mp3"}
        self.assertEqual(fileops.rename_tracks([(track, "A.mp3")]), (["A.mp3"], [], []))
        self.assertEqual(os.listdir(self.dir), ["A.mp3"])

    def test_failed_conversion_leaves_nothing(self):
        with open(os.path.join(self.dir, "kaputt.wav"), "wb") as fh:
            fh.write(b"nichts")
        target = os.path.join(self.dir, "kaputt.flac")
        self.assertFalse(fileops.convert_file(fh.name, target, "flac", fileops.find_ffmpeg()))
        self.assertEqual(sorted(os.listdir(self.dir)), ["a.mp3", "kaputt.wav"])

    def test_state_survives_a_crash_while_saving(self):
        with mock.patch.dict(os.environ, SEPLAYER_CONFIG_DIR=self.dir):
            statelib.save_state({"favorites": ["a"]})
            with mock.patch.object(statelib.json, "dump", side_effect=OSError):
                self.assertFalse(statelib.save_state({"favorites": []}))
            self.assertEqual(statelib.load_state()["favorites"], ["a"])

    def test_errors_are_logged_without_console(self):
        shown = []
        hooks = sys.excepthook, errorlog.threading.excepthook
        self.addCleanup(lambda: (setattr(sys, "excepthook", hooks[0]), setattr(errorlog.threading, "excepthook", hooks[1])))
        with mock.patch.dict(os.environ, SEPLAYER_CONFIG_DIR=self.dir), mock.patch.object(sys, "stderr", None):
            errorlog.install(shown.append)
            for _ in range(3):  # derselbe Fehler immer wieder, etwa beim Zeichnen
                try:
                    raise ValueError("Umlaut ä")
                except ValueError:
                    sys.excepthook(*sys.exc_info())
            thread = errorlog.threading.Thread(target=lambda: 1 / 0)
            thread.start()
            thread.join()
            with open(errorlog.path(), encoding="utf-8") as fh:
                text = fh.read()
        self.assertEqual((len(shown), text.count("Umlaut ä\n"), "ZeroDivisionError" in text), (1, 1, True))


if __name__ == "__main__":
    unittest.main()
