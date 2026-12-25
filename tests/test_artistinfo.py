"""Kurztext, Links und Cover zu Künstlern (nachgebautes Discogs)."""
import os
import shutil
import sys
import tempfile
import unittest
from datetime import date
from unittest import mock

sys.path.insert(0, os.path.dirname(__file__))
from fake_musicbrainz import FakeMusicBrainz  # noqa: E402

from seplayer import artistinfo  # noqa: E402
from seplayer.artistinfo import Info, Source  # noqa: E402


class TestInfo(unittest.TestCase):
    def test_plain(self):
        self.assertEqual(artistinfo.plain("[b]Eins[/b] von [a=Anna (2)] auf [l=Klein],\r\n siehe [url=http://x.y]hier[/url] und [a123]."),
                         "Eins von Anna auf Klein,\n siehe hier und ….")
        self.assertEqual(artistinfo.plain(None), "")

    def test_links(self):
        self.assertEqual(artistinfo.links(["http://www.soundcloud.com/anna", "https://anna.bandcamp.com", "anna.example", "javascript:alert(1)",
                                           "ftp://x.y/z", "https://soundcloud.com/zwei", ""]),
                         [["SoundCloud", "http://www.soundcloud.com/anna"], ["Bandcamp", "https://anna.bandcamp.com"], ["anna.example", "https://anna.example"]])

    def test_due(self):
        info, today = Info("2026-12-01", asked=["d:master/1"]), date(2026, 12, 20)
        self.assertFalse(info.is_due(["d:master/1"], today))
        self.assertTrue(info.is_due(["d:master/2"], today))                    # neue Platte
        self.assertFalse(info.is_due(["d:master/2"], date(2026, 12, 1)))       # aber höchstens einmal am Tag
        self.assertTrue(info.is_due([], date(2027, 3, 1)))

    def test_fetch(self):
        fake = FakeMusicBrainz().start(self)
        web = "https://i.discogs.com/"
        fake.about = {7: {"name": "Anna (2)", "realname": "A. B.", "members": [{"name": "Zoe (4)"}]}}
        fake.found = [{"type": "master", "id": 1, "style": ["Jungle", "Dub"], "cover_image": web + "1"},
                      {"type": "release", "id": 2, "style": ["Dub"], "cover_image": web + "spacer.gif"},
                      {"type": "release", "id": 9, "style": ["Schlager"], "cover_image": web + "9"}]
        fake.discogs = [(7, "Anna (2)", [{"type": "release", "id": 2, "thumb": web + "klein"}])]
        with mock.patch.dict(fake.__dict__):
            info = Source("abc", sleep=lambda _s: None).fetch("7", ["d:master/1", "d:release/2"])
        self.assertEqual((info.real, info.members, info.styles), ("A. B.", ["Zoe"], ["Dub", "Jungle"]))
        self.assertEqual(info.covers, {"d:master/1": web + "1", "d:release/2": web + "klein"})

    def test_only_known_places(self):
        with mock.patch.object(artistinfo.urllib.request, "urlopen") as asked:
            for url in ("https://example.com/a.jpg", "http://i.discogs.com/a.jpg", "https://xdiscogs.com/a", "file:///etc/x"):
                self.assertIsNone(artistinfo.load(url))
        asked.assert_not_called()

    def test_cache(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        with mock.patch.dict(os.environ, SEPLAYER_CONFIG_DIR=folder):
            cache = artistinfo.Cache()
            self.addCleanup(cache.close)
            self.assertEqual((cache.info("anna"), cache.cover("r1")), (None, None))
            cache.save_info("anna", Info("2026-12-01", "7", links=[["A", "https://a.b"]]))
            cache.save_cover("r1", b"x")
            cache.save_cover("r2", None)
            self.assertEqual((cache.info("anna").links, cache.cover("r1"), cache.cover("r2")), ([["A", "https://a.b"]], b"x", b""))
            cache.db.execute("UPDATE covers SET day='2020-01-01'")
            self.assertEqual((cache.cover("r1"), cache.cover("r2")), (b"x", None))


if __name__ == "__main__":
    unittest.main()
