"""Rating nach RATING_SPEC.md (gemeinsam mit SeNMLsync): Skalen, Lese-Priorität, Schreiben,
ID3-Version erhalten, fremde Frames (PRIV:TRAKTOR4) bleiben unangetastet."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import wave

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from mutagen.id3 import ID3, POPM, PRIV, TIT2, TXXX  # noqa: E402

from seplayer import tags as taglib  # noqa: E402

WMP = "Windows Media Player 9 Series"
TRAKTOR = "traktor@native-instruments.de"


def _make_mp3(path, frames=20):
    """Minimale gültige MP3 (MPEG-1 Layer III, 128 kbit/s, 44,1 kHz, stille Frames)."""
    frame = b"\xff\xfb\x90\x64" + b"\x00" * (417 - 4)
    with open(path, "wb") as fh:
        fh.write(frame * frames)


def _ffmpeg():
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return shutil.which("ffmpeg")


def _make_with_ffmpeg(path):
    exe = _ffmpeg()
    if not exe:
        return False
    r = subprocess.run([exe, "-v", "error", "-y", "-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono",
                        "-t", "0.2", path], capture_output=True)
    return r.returncode == 0 and os.path.exists(path)


def _id3_major(path):
    with open(path, "rb") as fh:
        head = fh.read(4)
    return head[3] if head[:3] == b"ID3" else None


class TestScales(unittest.TestCase):
    def test_255_table(self):
        cases = {0: 0, 1: 1, 51: 1, 54: 1, 55: 2, 64: 2, 102: 2, 115: 2, 116: 3, 128: 3,
                 153: 3, 175: 3, 176: 4, 196: 4, 204: 4, 229: 4, 230: 5, 255: 5}
        for raw, stars in cases.items():
            self.assertEqual(taglib.stars_from_255(raw), stars, raw)

    def test_100_table(self):
        cases = {0: 0, 1: 1, 3: 3, 5: 5, 6: 1, 20: 1, 29: 1, 30: 2, 40: 2, 50: 3, 60: 3,
                 70: 4, 80: 4, 90: 5, 100: 5}
        for raw, stars in cases.items():
            self.assertEqual(taglib.stars_from_100(raw), stars, raw)

    def test_fmps(self):
        self.assertEqual(taglib.stars_from_fmps("0.8"), 4)
        self.assertEqual(taglib.stars_from_fmps("1.0"), 5)
        self.assertEqual(taglib.stars_from_fmps("1"), 5)
        self.assertEqual(taglib.stars_from_fmps("3"), 3)  # alte SePlayer: 0–5
        self.assertEqual(taglib.stars_from_fmps("0"), 0)


class TestId3(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="seplayer_rating_")
        self.mp3 = os.path.join(self.dir, "t.mp3")
        _make_mp3(self.mp3)

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def _tag(self, *frames, v2=3):
        t = ID3()
        for f in frames:
            t.add(f)
        t.save(self.mp3, v2_version=v2)

    def test_mediamonkey_popm_64_is_2_stars(self):
        self._tag(POPM(email="no@email", rating=64, count=0))
        self.assertEqual(taglib.read_rating(self.mp3), 2)

    def test_traktor_popm_51_is_1_star(self):
        self._tag(POPM(email=TRAKTOR, rating=51, count=0))
        self.assertEqual(taglib.read_rating(self.mp3), 1)

    def test_read_priority(self):
        self._tag(POPM(email="", rating=255, count=0),
                  POPM(email=TRAKTOR, rating=153, count=0),
                  POPM(email=WMP, rating=64, count=0))
        self.assertEqual(taglib.read_rating(self.mp3), 2)  # WMP9 gewinnt
        self._tag(POPM(email="", rating=255, count=0), POPM(email="no@email", rating=128, count=0))
        self.assertEqual(taglib.read_rating(self.mp3), 3)  # no@email vor leerer E-Mail
        self._tag(TXXX(encoding=3, desc="RATING MM", text=["80"]))
        self.assertEqual(taglib.read_rating(self.mp3), 4)  # TXXX nur als Fallback
        self._tag(POPM(email=WMP, rating=0, count=5), POPM(email=TRAKTOR, rating=204, count=0))
        self.assertEqual(taglib.read_rating(self.mp3), 4)  # erstes Feld mit Wert > 0

    def test_write_keeps_v23_and_foreign_frames(self):
        self._tag(TIT2(encoding=3, text=["Titel"]),
                  PRIV(owner="TRAKTOR4", data=b"\x01\x02cues"),
                  POPM(email="no@email", rating=64, count=7),
                  POPM(email="MusicBee", rating=128, count=12),
                  TXXX(encoding=3, desc="RATING MM", text=["40"]))
        self.assertEqual(_id3_major(self.mp3), 3)
        self.assertTrue(taglib.write_rating(self.mp3, 4), taglib.last_error)
        self.assertEqual(_id3_major(self.mp3), 3)  # v2.3 bleibt v2.3
        t = ID3(self.mp3)
        popms = {f.email: f for f in t.getall("POPM")}
        self.assertEqual(set(popms), {WMP, TRAKTOR})
        self.assertEqual(popms[WMP].rating, 196)
        self.assertEqual(popms[TRAKTOR].rating, 204)
        self.assertEqual(popms[WMP].count, 12)  # höchster Zähler übernommen
        self.assertFalse([f for f in t.getall("TXXX") if f.desc == "RATING MM"])
        priv = t.getall("PRIV:TRAKTOR4")
        self.assertEqual(len(priv), 1)
        self.assertEqual(priv[0].data, b"\x01\x02cues")  # Cues/Beatgrid unangetastet
        self.assertEqual(str(t["TIT2"]), "Titel")
        self.assertEqual(taglib.read_rating(self.mp3), 4)

    def test_write_keeps_v24(self):
        self._tag(TIT2(encoding=3, text=["x"]), v2=4)
        self.assertTrue(taglib.write_rating(self.mp3, 2))
        self.assertEqual(_id3_major(self.mp3), 4)

    def test_untagged_mp3_gets_v23(self):
        self.assertTrue(taglib.write_rating(self.mp3, 5), taglib.last_error)
        self.assertEqual(_id3_major(self.mp3), 3)
        self.assertEqual(taglib.read_rating(self.mp3), 5)

    def test_zero_stars_removes_but_keeps_counter(self):
        self._tag(POPM(email=WMP, rating=196, count=0), POPM(email=TRAKTOR, rating=204, count=0))
        self.assertTrue(taglib.write_rating(self.mp3, 0))
        self.assertEqual(ID3(self.mp3).getall("POPM"), [])
        self._tag(POPM(email="no@email", rating=64, count=9))
        self.assertTrue(taglib.write_rating(self.mp3, 0))
        popms = ID3(self.mp3).getall("POPM")
        self.assertEqual([(p.email, p.rating, p.count) for p in popms], [(WMP, 0, 9)])
        self.assertEqual(taglib.read_rating(self.mp3), 0)

    def test_fields_show_each_popm(self):
        self._tag(POPM(email=TRAKTOR, rating=204, count=0), POPM(email="no@email", rating=64, count=0))
        names = list(taglib.read_rating_fields(self.mp3))
        self.assertTrue(any(TRAKTOR in n for n in names), names)
        self.assertTrue(any("no@email" in n for n in names), names)

    def test_metadata_write_keeps_v23(self):
        self._tag(TIT2(encoding=3, text=["x"]))
        self.assertTrue(taglib.write_metadata(self.mp3, {"title": "Neu"}), taglib.last_error)
        self.assertEqual(_id3_major(self.mp3), 3)
        self.assertEqual(taglib.read_metadata(self.mp3)["title"], "Neu")


class TestWav(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="seplayer_rating_wav_")
        self.wav = os.path.join(self.dir, "t.wav")
        with wave.open(self.wav, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(8000)
            w.writeframes(b"\x00\x00" * 800)

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_wav_rating_and_cover_keep_riff(self):
        self.assertTrue(taglib.write_rating(self.wav, 3), taglib.last_error)
        self.assertEqual(taglib.read_rating(self.wav), 3)
        self.assertTrue(taglib.write_cover(self.wav, b"\x89PNG fake"), taglib.last_error)
        with open(self.wav, "rb") as fh:
            self.assertEqual(fh.read(4), b"RIFF")  # kein ID3-Kopf vor dem RIFF-Header
        self.assertEqual(taglib.read_cover(self.wav), b"\x89PNG fake")
        self.assertEqual(taglib.read_rating(self.wav), 3)


@unittest.skipUnless(_ffmpeg(), "ffmpeg nicht verfügbar")
class TestVorbis(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="seplayer_rating_flac_")

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def _file(self, ext):
        p = os.path.join(self.dir, "t" + ext)
        if not _make_with_ffmpeg(p):
            self.skipTest(f"ffmpeg kann {ext} nicht erzeugen")
        return p

    def _set(self, path, **fields):
        from mutagen import File
        a = File(path)
        if a.tags is None:
            a.add_tags()
        for k, v in fields.items():
            a.tags[k.replace("_", " ") if k == "RATING_WMP" else k] = v
        a.save()

    def test_flac_traktor_rating_wmp(self):
        flac = self._file(".flac")
        self._set(flac, RATING_WMP="204")
        self.assertEqual(taglib.read_rating(flac), 4)
        self._set(flac, RATING="40")
        self.assertEqual(taglib.read_rating(flac), 2)  # RATING hat Vorrang

    def test_flac_write(self):
        from mutagen import File
        flac = self._file(".flac")
        self._set(flac, FMPS_RATING="0.6", RATING_WMP="100")
        self.assertTrue(taglib.write_rating(flac, 4), taglib.last_error)
        tags = File(flac).tags
        self.assertEqual(tags["RATING"], ["80"])
        self.assertEqual(tags["RATING WMP"], ["204"])
        self.assertNotIn("FMPS_RATING", tags)
        self.assertTrue(taglib.write_rating(flac, 0))
        tags = File(flac).tags
        self.assertNotIn("RATING", tags)
        self.assertNotIn("RATING WMP", tags)

    def test_ogg_write_read(self):
        ogg = self._file(".ogg")
        self.assertTrue(taglib.write_rating(ogg, 5), taglib.last_error)
        self.assertEqual(taglib.read_rating(ogg), 5)

    def test_m4a_not_supported(self):
        m4a = self._file(".m4a")
        self.assertEqual(taglib.read_rating(m4a), 0)
        self.assertFalse(taglib.write_rating(m4a, 3))
        self.assertIn("M4A", taglib.last_error or "")


if __name__ == "__main__":
    unittest.main()
