"""Gemerkt, welche Alben schon online verglichen wurden."""
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from seplayer import compared  # noqa: E402

TRACKS = [{"duration": 200.1}, {"duration": 180.0}]
WITH_ID = [{**t, "mb_group": "g"} for t in TRACKS]


class TestCompared(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        patch = mock.patch.dict(os.environ, SEPLAYER_CONFIG_DIR=tmp.name)
        patch.start()
        self.addCleanup(patch.stop)
        self.file = os.path.join(tmp.name, compared.FILE)

    def test_survives_restart_and_renaming(self):
        store = compared.Compared()
        self.assertIsNone(store.get("/m/a", TRACKS))
        store.put("/m/a", TRACKS, "Discogs")
        again = compared.Compared()
        self.assertEqual(again.get("/m/a", [])[1], "Discogs")
        self.assertEqual(again.get("/m/b", TRACKS)[1], "Discogs")
        self.assertIsNone(again.get("/m/b", TRACKS[:1]))
        with mock.patch("os.path.isdir", return_value=True):  # ein anderes Album mit gleich langen Titeln
            self.assertIsNone(again.get("/m/b", TRACKS))
        self.assertIsNone(again.get("/m/b", []))

    def test_id_in_the_files_counts(self):
        store = compared.Compared()
        self.assertEqual(store.get("/m/a", WITH_ID), ("", "MusicBrainz"))
        self.assertIsNone(store.get("/m/a", [WITH_ID[0], TRACKS[1]]))
        store.put("/m/a", TRACKS, "")
        self.assertEqual(store.get("/m/a", TRACKS)[1], "")
        self.assertEqual(store.get("/m/a", WITH_ID), ("", "MusicBrainz"))

    def test_broken_file(self):
        for text in ("{", "[]", '{"a": 1}'):
            with open(self.file, "w", encoding="utf-8") as fh:
                fh.write(text)
            self.assertIsNone(compared.Compared().get("/m/a", TRACKS))


if __name__ == "__main__":
    unittest.main()
