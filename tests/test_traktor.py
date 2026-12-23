"""Sterne-Abgleich mit Traktors collection.nml, nur mit erfundenen Dateien."""
import glob
import gzip
import html
import os
import shutil
import sys
import tempfile
import time
import unittest
import wave
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from seplayer import tags as taglib  # noqa: E402
from seplayer import traktor  # noqa: E402


def make_song(path, stars=0):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with wave.open(path, "wb") as w:
        w.setparams((1, 2, 8000, 0, "NONE", ""))
        w.writeframes(b"\0\0" * 80)
    if stars:
        assert taglib.write_rating(path, stars)
    return path


def make_nml(path, songs, edited="2020/1/1", imported="2020/1/1"):
    """`songs`: [(Datei, RANKING oder None, mit INFO?)], Zeilenenden und Umgebung wie bei Traktor."""
    out = ['<?xml version="1.0" encoding="UTF-8" standalone="no" ?>\n<NML VERSION="20"><HEAD PROGRAM="Traktor Pro 4"></HEAD>\n'
           f'<COLLECTION ENTRIES="{len(songs)}">']
    for file, ranking, *info in songs:
        drive, rest = os.path.splitdrive(file)
        folder, name = os.path.split(rest)
        place = "".join("/:" + p for p in folder.split(os.sep) if p) + "/:"
        rank = "" if ranking is None else f' RANKING="{ranking}"'
        out.append(f'<ENTRY MODIFIED_DATE="{edited}" TITLE="a &gt; b" ARTIST="x > y"><LOCATION DIR="{html.escape(place)}" FILE="{html.escape(name)}" '
                   f'VOLUME="{drive}" VOLUMEID="1"></LOCATION>\n'
                   + ("" if info == [False] else f'<INFO BITRATE="1" IMPORT_DATE="{imported}" GENRE="x/y > z"{rank} PLAYTIME="3"></INFO>\n')
                   + '<CUE_V2 NAME="n.n." START="12.5"></CUE_V2>\n</ENTRY>\n')
    out.append('</COLLECTION>\n<PLAYLISTS><NODE NAME="ä RANKING=&quot;1&quot;"></NODE></PLAYLISTS>\n</NML>\n')
    with open(path, "wb") as fh:
        fh.write("".join(out).encode("utf-8"))
    return path


class TraktorCase(unittest.TestCase):
    def setUp(self):
        self.dir = os.path.realpath(tempfile.mkdtemp(prefix="seplayer_traktor_"))
        self.addCleanup(shutil.rmtree, self.dir, True)
        patcher = mock.patch.dict(os.environ, {"SEPLAYER_CONFIG_DIR": os.path.join(self.dir, "cfg")})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.nml = os.path.join(self.dir, "collection.nml")

    def song(self, name, stars=0):
        return make_song(os.path.join(self.dir, "Musik & mehr", name), stars)

    def rankings(self):
        return {os.path.basename(e.path): e.ranking for e in traktor.Collection(self.nml).entries}

    def sync(self, running=lambda: False):
        """Wie im Player: vergleichen, Dateien schreiben, NML schreiben."""
        plan = traktor.plan(self.nml)
        done = {p for p, (stars, _new) in plan.to_file.items() if taglib.write_rating(p, stars)}
        traktor.finish(plan, done, running)
        return plan


class TestRules(TraktorCase):
    def test_resolve(self):
        for here, there, base, want in (
                (3, 3, None, (traktor.SAME, 3)), (0, 4, None, (traktor.TO_FILE, 4)), (4, 0, None, (traktor.TO_NML, 4)),
                (5, 2, None, (traktor.TO_NML, 5)), (3, 5, 3, (traktor.TO_FILE, 5)), (5, 3, 3, (traktor.TO_NML, 5)),
                (0, 3, 3, (traktor.TO_NML, 0)), (3, 0, 3, (traktor.TO_FILE, 0)), (4, 5, 3, (traktor.CONFLICT, None)),
                (4, 4, 3, (traktor.SAME, 4))):
            self.assertEqual(traktor.resolve(here, there, base), want, (here, there, base))

    def test_first_run(self):
        files = [self.song("nur datei.wav", 4), self.song("nur traktor.wav"), self.song("skala.wav", 2),
                 self.song("verschieden.wav", 5), self.song("ohne info.wav", 3), self.song("gleich.wav", 1)]
        make_nml(self.nml, [(files[0], None), (files[1], 153), (files[2], 64), (files[3], 102), (files[4], None, False),
                            (files[5], 51), (os.path.join(self.dir, "weg.wav"), 255), (os.path.join(self.dir, "x.m4a"), 255)])
        before = [open(f, "rb").read() for f in files]
        old = open(self.nml, "rb").read()
        plan = traktor.plan(self.nml)
        self.assertTrue(plan.first)
        self.assertEqual((len(plan.to_nml), plan.both, plan.scale, plan.to_file, plan.conflicts, plan.removed),
                         (3, 1, {files[2]: 2}, {files[1]: (3, False)}, [], 0))
        self.assertEqual((plan.counts[traktor.MISSING], plan.counts[traktor.UNSUPPORTED]), (1, 1))
        self.assertEqual(([open(f, "rb").read() for f in files], open(self.nml, "rb").read()), (before, old))  # nur verglichen
        self.assertEqual(traktor.last_run(self.nml), "")
        for part in ("8 Titel in Traktor, 1 schon gleich", "3× Sterne aus der Datei nach Traktor (davon 1 verschieden",
                     "1× Sterne aus Traktor in die Datei", "1× nur den Zahlenwert", "1× Datei nicht gefunden", "1× Format"):
            self.assertIn(part, plan.summary())
        self.sync()
        self.assertEqual(self.rankings(), {"nur datei.wav": 204, "nur traktor.wav": 153, "skala.wav": 102, "verschieden.wav": 255,
                                           "ohne info.wav": 153, "gleich.wav": 51, "weg.wav": 255, "x.m4a": 255})
        self.assertEqual([taglib.read_rating(f) for f in files], [4, 3, 2, 5, 3, 1])
        for n in (0, 2, 3, 4, 5):
            self.assertEqual(open(files[n], "rb").read(), before[n])  # nur Traktors Zahl war falsch
        self.assertNotEqual(traktor.last_run(self.nml), "")
        self.assertEqual(traktor.plan(self.nml).changes, 0)

    def test_later_runs(self):
        a, b, c, d = (self.song(f"{n}.wav", 3) for n in "abcd")
        make_nml(self.nml, [(f, 153) for f in (a, b, c, d)])
        self.sync()
        taglib.write_rating(a, 5)      # in der Datei geändert
        taglib.write_rating(c, 1)      # auf beiden Seiten verschieden
        taglib.write_rating(d, 0)      # weggenommen
        make_nml(self.nml, [(a, 153), (b, 204), (c, 255), (d, 153)])
        plan = self.sync()
        self.assertEqual((plan.first, plan.to_file, plan.conflicts, plan.removed), (False, {b: (4, True)}, [(c, 1, 5)], 1))
        self.assertEqual(self.rankings(), {"a.wav": 255, "b.wav": 204, "c.wav": 255, "d.wav": 0})
        self.assertEqual([taglib.read_rating(f) for f in (a, b, c, d)], [5, 4, 1, 0])
        self.assertEqual(len(traktor.plan(self.nml).conflicts), 1)  # bleibt gemeldet, bis der Nutzer entscheidet
        plan = traktor.plan(self.nml)
        traktor.settle(plan, True)
        traktor.finish(plan, set(), lambda: False)
        self.assertEqual((self.rankings()["c.wav"], traktor.plan(self.nml).conflicts), (51, []))

    def test_another_collection_starts_over(self):
        a = self.song("a.wav", 3)
        make_nml(self.nml, [(a, 153)])
        self.sync()
        self.nml = make_nml(os.path.join(self.dir, "neu.nml"), [(a, 255)])
        plan = traktor.plan(self.nml)
        self.assertEqual((plan.first, plan.to_nml, plan.to_file), (True, {a: 3}, {}))


class TestTraktorWroteTheFile(TraktorCase):
    """Traktor schreibt Sterne auch selbst in die Dateien."""

    def test_known_track(self):
        a, b = self.song("a.wav", 3), self.song("b.wav", 3)
        make_nml(self.nml, [(a, 153), (b, 153)])
        self.sync()
        for f in (a, b):
            taglib.write_rating(f, 5, confirm=False)
        make_nml(self.nml, [(a, 255), (b, 153)])
        plan = traktor.plan(self.nml)
        self.assertEqual((plan.to_file, plan.echo, plan.to_nml), ({a: (5, True)}, 1, {b: 5}))
        self.sync()
        self.assertEqual(traktor.plan(self.nml).changes, 0)

    def test_new_track_and_found_again(self):
        a = self.song("a.wav", 3)
        make_nml(self.nml, [(a, 153)])
        self.sync()
        new, found = self.song("neu.wav"), self.song("wiedergefunden.wav")
        for f in (new, found):
            taglib.write_rating(f, 4, confirm=False)
        os.utime(found, (1e9, 1e9))
        make_nml(self.nml, [(a, 153), (new, 204), (found, 204)])
        self.assertEqual(self.sync().to_file, {new: (4, True)})
        self.assertEqual(traktor.plan(self.nml).changes, 0)

    def test_newer_stars_of_the_first_run(self):
        names = ("traktor", "datei", "unklar", "seitdem bewertet", "gleich")
        files = [self.song(n + ".wav", 5) for n in names]
        make_nml(self.nml, list(zip(files, (102, 102, 64, 102, 255), strict=True)), edited="2022/5/5")
        day = time.mktime((2022, 5, 5, 12, 0, 0, 0, 0, -1))
        for f in files:
            os.utime(f, (day, day))
        os.utime(files[1], (day + 5 * 86400,) * 2)
        self.sync()
        os.utime(files[3], (time.time() + 60,) * 2)
        plan = traktor.plan(self.nml)
        plan.newer = traktor.newer_in_traktor(plan)
        self.assertEqual(plan.newer, [(files[0], 5, 2, True), (files[2], 5, 2, False)])
        traktor.use_newer(plan, {files[0]})
        self.assertEqual((plan.to_file, plan.to_nml), ({files[0]: (2, False)}, {files[0]: 2}))
        traktor.newer_decided()
        self.assertEqual(traktor.newer_in_traktor(plan), [])


class TestNml(TraktorCase):
    def test_only_rankings_change(self):
        a, b = self.song("a & b.wav"), self.song("c.wav")
        make_nml(self.nml, [(a, 64), (b, None), (a, None)])
        before, songs = open(self.nml, "rb").read(), traktor.Collection(self.nml)
        self.assertEqual({k: len(v) for k, v in songs.by_path().items()}, {a: 2, b: 1})
        out = songs.render([(songs.entries[0], 102), (songs.entries[1], 204)])
        self.assertEqual(out.replace(b'RANKING="102"', b'RANKING="64"').replace(b' RANKING="204"', b""), before)
        self.assertEqual(songs.render([]), before)

    def test_windows_line_ends_stay(self):
        a = self.song("a.wav", 4)
        make_nml(self.nml, [(a, None)])
        data = open(self.nml, "rb").read().replace(b"\n", b"\r\n")
        with open(self.nml, "wb") as fh:
            fh.write(data)
        self.sync()
        self.assertEqual(open(self.nml, "rb").read().replace(b' RANKING="204"', b""), data)

    def test_something_else(self):
        with open(self.nml, "wb") as fh:
            fh.write(b"<html></html>")
        self.assertRaises(traktor.TraktorError, traktor.plan, self.nml)
        self.assertRaises(traktor.TraktorError, traktor.plan, self.nml + "weg")

    def test_backups(self):
        a = self.song("a.wav", 4)
        make_nml(self.nml, [(a, None)])
        before = open(self.nml, "rb").read()
        self.sync()
        [first] = glob.glob(os.path.join(self.dir, "cfg", traktor.BACKUP_DIR, "*"))
        self.assertEqual(gzip.open(first).read(), before)
        for n in range(15):
            with mock.patch.object(traktor.time, "strftime", return_value=f"collection-2999{n:04}-000000.nml.gz"):
                traktor.backup(self.nml)
        traktor.prune()
        left = sorted(glob.glob(os.path.join(self.dir, "cfg", traktor.BACKUP_DIR, "*")))
        self.assertEqual((left[0], len(left)), (first, traktor.BACKUPS + 1))


class TestTraps(TraktorCase):
    def test_unreadable_is_not_zero_stars(self):
        a = self.song("a.wav", 4)
        make_nml(self.nml, [(a, 204)])
        self.sync()
        with open(a, "wb") as fh:
            fh.write(b"kaputt")
        plan = self.sync()
        self.assertEqual((plan.counts[traktor.UNREADABLE], plan.changes), (1, 0))
        self.assertEqual(self.rankings(), {"a.wav": 204})
        self.assertIsNone(taglib.read_rating_or_none(a))
        self.assertEqual(taglib.read_rating(a), 0)

    def test_missing_drive(self):
        a = self.song("a.wav", 4)
        make_nml(self.nml, [(a, 204)])
        self.sync()
        os.rename(os.path.dirname(a), os.path.join(self.dir, "weg"))
        plan = self.sync()
        self.assertEqual((plan.counts[traktor.MISSING], plan.changes), (1, 0))
        os.rename(os.path.join(self.dir, "weg"), os.path.dirname(a))
        self.assertEqual(traktor.plan(self.nml).changes, 0)

    def test_nothing_is_remembered_if_the_nml_fails(self):
        a, b = self.song("a.wav", 3), self.song("b.wav", 3)
        make_nml(self.nml, [(a, 153), (b, 153)])
        self.sync()
        taglib.write_rating(a, 5)
        before = open(self.nml, "rb").read()
        answers = iter((False, True))  # erst zu, beim zweiten Nachsehen offen
        for running in (lambda: True, lambda: next(answers)):
            self.assertRaises(traktor.TraktorError, self.sync, running)
        with mock.patch.object(traktor.os, "replace", side_effect=PermissionError("gesperrt")):
            self.assertRaises(traktor.TraktorError, self.sync)
        self.assertEqual(open(self.nml, "rb").read(), before)
        self.assertEqual(glob.glob(os.path.join(self.dir, ".seplayer-*")), [])
        self.assertEqual(traktor.plan(self.nml).to_nml, {a: 5})  # weiter in die richtige Richtung
        self.sync()
        self.assertEqual((self.rankings()["a.wav"], taglib.read_rating(a)), (255, 5))

    def test_nml_changed_meanwhile(self):
        a = self.song("a.wav", 3)
        make_nml(self.nml, [(a, None)])
        plan = traktor.plan(self.nml)
        make_nml(self.nml, [(a, 255), (a, 255)])
        self.assertRaises(traktor.TraktorError, traktor.finish, plan, set(), lambda: False)
        self.assertEqual(self.rankings(), {"a.wav": 255})

    def test_file_that_could_not_be_written(self):
        a = self.song("a.wav", 3)
        make_nml(self.nml, [(a, 153)])
        self.sync()
        make_nml(self.nml, [(a, 255)])
        traktor.finish(traktor.plan(self.nml), set(), lambda: False)
        self.assertEqual(traktor.plan(self.nml).to_file, {a: (5, True)})  # nächstes Mal wieder

    def test_unchanged_files_are_not_read_again_and_cancel(self):
        files = [self.song(f"{n}.wav", 3) for n in range(3)]
        make_nml(self.nml, [(f, 153) for f in files])
        answers = iter((False, False, True))
        self.assertIsNone(traktor.plan(self.nml, lambda: next(answers)))
        with mock.patch.object(taglib, "read_rating_or_none", wraps=taglib.read_rating_or_none) as read:
            self.assertTrue(traktor.plan(self.nml).first)
            self.assertEqual(read.call_count, 1)  # zwei waren vor dem Abbrechen schon gelesen
            traktor.plan(self.nml)
            self.assertEqual(read.call_count, 1)
            taglib.write_rating(files[0], 5)
            self.assertEqual(traktor.plan(self.nml).to_nml, {files[0]: 5})

    def test_running(self):
        for names, want in ((["explorer.exe"], False), (["Traktor Pro 4.exe"], True), (["TRAKTOR.EXE"], True),
                            (["Traktor Kontrol S4 Service.exe"], False)):
            with mock.patch.object(traktor, "_processes", return_value=names):
                self.assertEqual(traktor.is_running(), want)
        with mock.patch.object(traktor, "_processes", side_effect=OSError):
            self.assertTrue(traktor.is_running())  # im Zweifel nichts schreiben
        self.assertTrue(any("python" in n.casefold() for n in traktor._processes()))

    def test_find(self):
        for n, name in enumerate(("Traktor 3.11.1", "Traktor 4.2.0", "Traktor 4.1.0")):
            folder = os.path.join(self.dir, "Native Instruments", name)
            os.makedirs(folder)
            path = make_nml(os.path.join(folder, "collection.nml"), [])
            os.utime(path, (1000 + (n == 1) * 99, 1000 + (n == 1) * 99))
        with mock.patch.object(traktor, "_documents", return_value=[self.dir]):
            self.assertIn("4.2.0", traktor.find_collection())
        with mock.patch.object(traktor, "_documents", return_value=[os.path.join(self.dir, "leer")]):
            self.assertEqual(traktor.find_collection(), "")


if __name__ == "__main__":
    unittest.main()
