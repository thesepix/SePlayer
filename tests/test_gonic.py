"""Weiterhören mit gonic (seplayer/gonic.py) gegen einen nachgebauten Server, ohne GUI."""
import os
import shutil
import sys
import tempfile
import threading
import time
import unicodedata
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from fake_gonic import PASSWORD, USER, FakeGonic  # noqa: E402

from seplayer import gonic  # noqa: E402

ALBUM = "µ-Ziq/[1995] In Pine Effect"
A, B, C = (f"{ALBUM}/{n}.flac" for n in ("01 - Eins", "02 - Grüße", "03 - Drei"))
OTHER = "Björk/Début/01 - Über.mp3"
FILES = [A, B, C, OTHER, "Band/CD1/Same.mp3", "Band/CD1/same.mp3"]


class GonicCase(unittest.TestCase):
    def setUp(self):
        cfg = tempfile.mkdtemp(prefix="seplayer_gonic_")
        self.root = os.path.realpath(tempfile.mkdtemp(prefix="seplayer_musik_"))
        for d in (cfg, self.root):
            self.addCleanup(shutil.rmtree, d, True)
        patcher = mock.patch.dict(os.environ, {"SEPLAYER_CONFIG_DIR": cfg})
        patcher.start()
        self.addCleanup(patcher.stop)
        for f in (A, B, C, "Band/CD1/Same.mp3"):  # OTHER gibt es nur am Server
            os.makedirs(os.path.dirname(self.local(f)), exist_ok=True)
            open(self.local(f), "wb").close()
        self.server = FakeGonic(FILES)
        self.addCleanup(self.server.close)
        self.offers = []

    def local(self, path):
        return os.path.join(self.root, *path.split("/"))

    def client(self, password=PASSWORD, **kw):
        return gonic.Client(self.server.url, USER, *gonic.make_token(password), name="SePlayer-Test", **kw)

    def sync(self, client=None, **cfg):
        s = gonic.Sync({"music_dir": self.root, **cfg}, self.offers.append, client or self.client())
        self.addCleanup(s.stop, 1)
        return s

    def wait(self, cond, seconds=5):
        end = time.monotonic() + seconds
        while not cond():
            self.assertLess(time.monotonic(), end, "Zeitüberschreitung")
            time.sleep(0.01)

    def play(self, sync, path, pos, playing=True, **kw):
        sync.report(self.local(path), pos, [self.local(p) for p in (A, B, C)], playing, **kw)


class TestClient(GonicCase):
    def test_config_holds_no_password(self):
        salt, token = gonic.make_token("Pässwört")
        gonic.save_config({"salt": salt, "token": token})
        with open(gonic.config_path(), encoding="utf-8") as fh:
            self.assertNotIn("Pässwört", fh.read())
        self.assertEqual(gonic.load_config()["token"], token)

    def test_clean_url(self):
        for text, expected in (("server:4747", "http://server:4747"), (" https://a.b/rest/ ", "https://a.b"),
                               ("", ""), ("ftp://x", ""), ("http://", ""), ("http://x:abc", "")):
            self.assertEqual(gonic.clean_url(text), expected, text)

    def test_wrong_password_and_unreachable(self):
        with self.assertRaises(gonic.GonicError) as e:
            self.client("falsch").ping()
        self.assertEqual(e.exception.kind, "auth")
        self.server.close()
        with self.assertRaises(gonic.GonicError) as e:
            self.client().ping()
        self.assertEqual(e.exception.kind, "offline")
        self.server.http.server_close = self.server.http.shutdown = lambda: None

    def test_connection_message(self):
        self.assertIn("2 von 3", gonic.check_connection(self.client(), self.root))
        empty = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, empty, True)
        self.assertIn("kein Ordner", gonic.check_connection(self.client(), empty))


class TestPaths(GonicCase):
    def test_song_ids(self):
        lib = gonic.Library(self.client(), self.root)
        nfd = unicodedata.normalize("NFD", self.local(B))
        self.assertNotEqual(nfd, self.local(B))
        greek = self.local(A).replace("\u00b5", "\u03bc")  # griechisches My statt Mikrozeichen
        for path, expected in ((self.local(A), A), (nfd, B), (self.local(B).upper(), B), (greek, A),
                               (self.local(OTHER), OTHER)):
            self.assertEqual(lib.song_id(path), self.server.id(expected), path)

    def test_never_guesses(self):
        lib = gonic.Library(self.client(), self.root)
        self.assertEqual(lib.song_id(self.local("Band/CD1/same.mp3")), self.server.id("Band/CD1/same.mp3"))
        for path in (self.local("Band/CD1/SAME.mp3"), self.local(f"{ALBUM}/04 - Fehlt.flac"),
                     self.local("Unbekannt/x.mp3"), os.path.join(self.root, "direkt.mp3"),
                     self.root + "2" + os.sep + "Band" + os.sep + "CD1" + os.sep + "same.mp3"):
            self.assertIsNone(lib.song_id(path), path)

    def test_folders_are_read_once(self):
        lib = gonic.Library(self.client(), self.root)
        for f in (A, B, C, A):
            lib.song_id(self.local(f))
        self.assertEqual((len(self.server.calls("getIndexes")), len(self.server.calls("getMusicDirectory"))), (1, 2))

    def test_changed_folder_ids_are_resolved_again(self):
        lib = gonic.Library(self.client(), self.root)
        lib.song_id(self.local("Band/CD1/same.mp3"))
        self.server.dirs = {d: i.replace("al-", "al-9") for d, i in self.server.dirs.items()}
        self.assertIsNone(lib.song_id(self.local(A)))
        self.assertEqual(lib.song_id(self.local(A)), self.server.id(A))

    def test_local_path(self):
        self.assertEqual(gonic.local_path(self.root, A), self.local(A))
        other = gonic.local_path(self.root, unicodedata.normalize("NFD", B).upper().replace(".FLAC", ".flac"))
        self.assertTrue(other and os.path.samefile(other, self.local(B)))
        for bad in ("../x.mp3", "/etc/passwd", "Band/../../x", "", None, "Band/CD1/fehlt.mp3"):
            self.assertIsNone(gonic.local_path(os.path.join(self.root, "Band"), bad), bad)


class TestReport(GonicCase):
    def test_playing_writes_bookmark_and_queue(self):
        s = self.sync()
        s.user_played()
        self.play(s, B, 192.5)
        self.wait(lambda: self.server.queue)
        self.assertEqual(self.server.bookmarks, {self.server.id(B): (192500, "SePlayer-Test")})
        q = self.server.queue
        self.assertEqual((q["ids"], q["current"], q["position"], q["by"]),
                         ([self.server.id(p) for p in (A, B, C)], self.server.id(B), 192500, "SePlayer-Test"))

    def test_only_own_bookmarks_are_deleted(self):
        foreign = self.server.id(OTHER)
        self.server.bookmarks = {foreign: (5000, "anderes Gerät"), self.server.id(C): (7000, "Handy")}
        s = self.sync()
        s.user_played()
        for i, path in enumerate((A, C, B)):  # C trägt schon ein fremdes Lesezeichen
            self.play(s, path, 10 + i)
            self.wait(lambda p=path: self.server.queue and self.server.queue["current"] == self.server.id(p))
        s.stop()
        self.assertEqual(self.server.bookmarks, {foreign: (5000, "anderes Gerät"), self.server.id(C): (11000, "Handy"),
                                                 self.server.id(B): (12000, "SePlayer-Test")})

    def test_own_bookmark_taken_over_by_phone_stays(self):
        s = self.sync()
        s.user_played()
        self.play(s, A, 10)
        self.wait(lambda: self.server.queue)
        self.server.bookmarks[self.server.id(A)] = (99000, "Handy")
        self.play(s, B, 1)
        self.wait(lambda: self.server.queue["current"] == self.server.id(B))
        s.stop()
        self.assertEqual(self.server.bookmarks[self.server.id(A)], (99000, "Handy"))

    def test_bookmark_of_last_session_is_cleaned_up(self):
        s = self.sync()
        s.user_played()
        self.play(s, A, 10)
        self.wait(lambda: self.server.queue)
        s.stop()
        self.assertIn(self.server.id(A), self.server.bookmarks)  # bleibt fürs Handy
        s = self.sync(**{k: v for k, v in gonic.load_config().items() if k != "music_dir"})
        s.user_played()
        self.play(s, B, 5)
        self.wait(lambda: list(self.server.bookmarks) == [self.server.id(B)])

    def test_finished_removes_bookmark(self):
        s = self.sync()
        s.user_played()
        self.play(s, A, 10)
        self.wait(lambda: self.server.queue)
        s.finished(self.local(A))
        self.wait(lambda: not self.server.bookmarks)

    def test_unknown_track_is_skipped(self):
        s = self.sync()
        s.user_played()
        self.play(s, "Band/neu.mp3", 10)
        s.stop()
        self.assertIsNone(s.last_error)
        self.assertEqual((self.server.bookmarks, self.server.queue), ({}, None))

    def test_server_away_then_back(self):
        s = self.sync()
        s.user_played()
        with mock.patch.object(s.client, "url", "http://127.0.0.1:9"):
            self.play(s, A, 10)
            self.wait(lambda: s.last_error)
        self.assertEqual(s.last_error.kind, "offline")
        self.play(s, A, 40)
        self.wait(lambda: self.server.bookmarks)
        self.assertEqual(self.server.bookmarks[self.server.id(A)][0], 40000)

    def test_stop_never_waits_long(self):
        self.server.delay = 6
        s = self.sync()
        s.user_played()
        self.play(s, A, 10)
        time.sleep(0.1)
        started = time.monotonic()
        s.stop()
        self.assertLess(time.monotonic() - started, 2.5)


class TestOffer(GonicCase):
    def test_phone_state_is_offered_and_protected(self):
        self.server.phone_plays(B, [A, B, OTHER, C], 192)
        s = self.sync()
        s.check()
        self.wait(lambda: self.offers)
        offer = self.offers[0]
        self.assertEqual((offer.title, offer.position, offer.device), ("02 - Grüße", 192.0, "vom Handy"))
        self.assertEqual((offer.paths, offer.index), ([self.local(p) for p in (A, B, C)], 1))
        self.play(s, A, 10)  # automatisch fortgesetzt: darf den Stand vom Handy nicht überschreiben
        s.stop()
        self.assertEqual(self.server.queue["by"], "Tempus")

    def test_older_or_own_state_is_not_offered(self):
        for client, ago in (("Tempus", 600), ("SePlayer-Test", 0)):
            self.server.phone_plays(B, [B], 5, client, ago)
            self.offers.clear()
            s = self.sync(last_own=time.time() - 60)
            s.check()
            self.wait(lambda: self.offers)
            self.assertEqual(self.offers, [None])
            self.assertTrue(s.armed)

    def test_paused_state_does_not_overwrite_newer_phone(self):
        s = self.sync()
        s.user_played()
        self.server.phone_plays(B, [B], 100, ago=-5)
        self.play(s, A, 10, playing=False)
        s.stop()
        self.assertEqual((self.server.queue["by"], self.server.bookmarks), ("Tempus", {}))

    def test_dismissed_offer_stays_away(self):
        self.server.phone_plays(B, [A, B], 60)
        s = self.sync()
        s.check()
        self.wait(lambda: self.offers)
        s.dismiss(self.offers[0], playing=False)
        s.check()
        self.wait(lambda: len(self.offers) > 1)
        self.assertIsNone(self.offers[1])
        self.server.phone_plays(A, [A, B], 5)  # am Handy weitergegangen: wieder interessant
        s.check()
        self.wait(lambda: len(self.offers) > 2)
        self.assertEqual(self.offers[2].title, "01 - Eins")

    def test_missing_file_or_empty_queue_gives_no_offer(self):
        for prepare in (lambda: None, lambda: self.server.phone_plays(OTHER, [A, OTHER], 60)):
            prepare()
            self.offers.clear()
            s = self.sync()
            s.check()
            self.wait(lambda: self.offers)
            self.assertEqual(self.offers, [None])

    def test_device_names(self):
        def device(client):
            return gonic.Offer("", "", 0, client, 0, [], [], 0).device
        self.assertEqual([device(c) for c in ("Tempus", "SePlayer-Laptop", "Web", "")],
                         ["vom Handy", "von Laptop", "von Web", "von einem anderen Gerät"])



class TestShelf(GonicCase):
    """Lieblingsalben und Playlists."""

    def setUp(self):
        super().setUp()
        client = self.client()
        self.shelf = gonic.Shelf(client, gonic.Library(client, self.root))

    def files(self, *paths):
        return [self.local(p) for p in paths]

    def test_star_and_unstar_folder(self):
        folder = self.local(ALBUM)
        albums = self.shelf.star(folder, True)
        self.assertEqual([(a.path, a.artist) for a in albums], [(folder, "Band")])
        self.assertEqual(self.server.stars, [self.server.dirs[ALBUM]])
        self.server.stars.append(self.server.dirs["Björk/Début"])  # am Handy, hier nicht vorhanden
        self.assertEqual([a.path for a in self.shelf.albums()], [None, folder])
        self.assertEqual(len(self.shelf.star(folder, False)), 1)

    def test_only_folders_with_songs_can_be_starred(self):
        for folder in ("µ-Ziq", "Unbekannt", ""):
            with self.assertRaises(gonic.GonicError):
                self.shelf.star(self.local(folder) if folder else self.root, True)
        self.assertEqual(self.server.stars, [])

    def test_create_add_rename_remove_delete(self):
        self.assertEqual(self.shelf.create("Mix", self.files(B, A)), (2, 0, 0))
        with self.assertRaises(gonic.GonicError):
            self.shelf.create("mix", [])
        (mix,) = self.shelf.playlists()
        self.assertEqual((mix.name, mix.count, mix.own), ("Mix", 2, True))
        self.assertEqual(self.shelf.add(mix.id, self.files(A, C, "Band/fehlt.mp3")), (1, 1, 1))
        opened = self.shelf.open(mix.id)
        self.assertEqual([p for _i, p in opened.entries], self.files(B, A, C))
        self.shelf.remove(opened, [0, 2])
        self.assertEqual(self.server.lists[mix.id][1], [self.server.id(A)])
        with self.assertRaises(gonic.GonicError):  # alter Stand: träfe jetzt andere Titel
            self.shelf.remove(opened, [0])
        self.assertEqual(self.server.lists[mix.id][1], [self.server.id(A)])

    def test_drop_and_marks(self):
        self.shelf.create("Mix", self.files(A, B, C))
        (mix,) = self.shelf.playlists()
        self.assertEqual(mix.paths, {os.path.normcase(p) for p in self.files(A, B, C)})
        self.server.log.clear()
        self.shelf.playlists()
        self.assertEqual([n for n, _ in self.server.log], ["getPlaylists"])  # Unverändertes nicht neu lesen
        self.assertEqual(self.shelf.drop(mix.id, self.files(A, C, OTHER)), 2)
        self.assertEqual(self.shelf.playlists()[0].paths, {os.path.normcase(self.local(B))})

    def test_remove_refused_when_server_hides_entries(self):
        self.server.lists["pl-9"] = ["Alt", ["tr-999", self.server.id(A), self.server.id(OTHER)], USER]
        opened = self.shelf.open("pl-9")
        self.assertEqual((opened.hidden, [p for _i, p in opened.entries]), (1, [self.local(A), None]))
        with self.assertRaises(gonic.GonicError):
            self.shelf.remove(opened, [0])
        self.assertEqual(len(self.server.lists["pl-9"][1]), 3)

    def test_nothing_known_creates_no_playlist(self):
        with self.assertRaises(gonic.GonicError):
            self.shelf.create("Leer", [self.local("Band/fehlt.mp3")])
        self.assertEqual(self.server.lists, {})

    def test_stale_song_ids_are_resolved_again(self):
        self.shelf.library.song_id(self.local(A))
        self.server.songs = {f"neu-{i}": f for i, f in enumerate(FILES)}
        self.assertEqual(self.shelf.create("Mix", self.files(A)), (1, 0, 0))
        self.assertEqual(self.server.lists["pl-1"][1], ["neu-0"])

    def test_foreign_playlist_is_not_own(self):
        self.server.lists["pl-1"] = ["Fremd", [], "andere"]
        self.assertFalse(self.shelf.playlists()[0].own)

    def test_change_is_finished_when_closing(self):
        s, done = self.sync(), []
        self.server.delay = 0.05
        s.submit(lambda: s.shelf.create("Mix", self.files(A, B, C)), lambda r, e: done.append((r, e)), changes=True)
        s.submit(s.shelf.albums, lambda r, e: done.append("gelesen"))
        s.stop(2)
        self.assertEqual(done, [((3, 0, 0), None)])


class TestRatings(GonicCase):
    """Sterne aus den Dateien zum Server."""

    def setUp(self):
        super().setUp()
        self.stars = {}
        patcher = mock.patch.object(gonic.taglib, "read_rating",
                                    lambda p: self.stars.get(os.path.relpath(p, self.root).replace(os.sep, "/"), 0))
        patcher.start()
        self.addCleanup(patcher.stop)

    def rated(self):
        return {self.server.songs[i]: n for i, n in self.server.ratings.items()}

    def add_file(self, path):
        os.makedirs(os.path.dirname(self.local(path)), exist_ok=True)
        open(self.local(path), "wb").close()

    def test_upload_fills_gaps_only(self):
        for path in ("Neu/x.mp3", ".stversions/y.mp3", "oben.mp3", "Neu/cover.jpg"):
            self.add_file(path)
            self.stars[path] = 5
        self.stars.update({A: 4, B: 3, C: 2})
        self.server.ratings = {self.server.id(B): 5, self.server.id(C): 2}
        up = gonic.Upload(self.client(), self.root)
        up.run()
        self.assertEqual(self.rated(), {A: 4, B: 5, C: 2})
        self.assertEqual((up.sent, up.same, up.kept, up.unknown, up.refused), (1, 1, 1, 2, 0))
        self.assertIn("2 Titel mit Sternen kennt der Server nicht", up.summary())
        again = gonic.Upload(self.client(), self.root)
        again.run()
        self.assertEqual((again.sent, again.same), (0, 2))

    def test_upload_waits_when_server_hangs(self):
        self.stars.update({A: 4, B: 3})
        client, real, hangs = self.client(), None, [2]
        real = client.set_rating

        def flaky(*args):
            if hangs[0]:
                hangs[0] -= 1
                raise gonic.GonicError("offline", "Der Server ist nicht erreichbar.")
            real(*args)
        client.set_rating = flaky
        up = gonic.Upload(client, self.root, waits=(0, 0))
        up.run()
        self.assertEqual(self.rated(), {A: 4, B: 3})
        hangs[0] = 5
        self.stars[C] = 2
        stubborn = gonic.Upload(client, self.root, waits=(0, 0))
        stubborn.run()
        self.assertEqual((stubborn.failed, stubborn.same), (1, 2))
        self.assertIn("1 Titel: Server hat nicht geantwortet", stubborn.summary())

    def test_folder_server_cannot_list_is_searched(self):
        self.stars.update({A: 4, B: 3, "Band/CD1/Same.mp3": 2})
        up = gonic.Upload(self.client(), self.root, waits=(0,), list_waits=(0,))
        real = up.lister.rated_directory

        def slow(folder):
            found = real(folder)
            if any(name == os.path.basename(A) for name, _ in found[1]):
                raise gonic.GonicError("offline", "Der Server ist nicht erreichbar.")
            return found
        up.lister.rated_directory = slow
        up.run()
        self.assertEqual(self.rated(), {A: 4, B: 3, "Band/CD1/Same.mp3": 2})
        self.assertEqual((up.sent, up.skipped, up.searching), (3, [], False))
        self.server.ratings[self.server.id(B)] = 5
        again = gonic.Upload(self.client(), self.root, waits=(0,), list_waits=(0,))
        again.lister.rated_directory = slow
        again.run()
        self.assertEqual((again.sent, again.same, again.kept), (0, 2, 1))

    def test_upload_can_be_cancelled_while_waiting(self):
        self.stars.update({A: 4})
        client = self.client()
        client.url = "http://127.0.0.1:9"
        up = gonic.Upload(client, self.root, lambda: setattr(up, "cancelled", up.waiting), waits=(60,))
        started = time.monotonic()
        up.run()
        self.assertTrue(up.cancelled)
        self.assertLess(time.monotonic() - started, 10)

    def test_upload_stops(self):
        self.stars.update({A: 4, B: 3})
        up = gonic.Upload(self.client(), self.root, lambda: setattr(up, "cancelled", True))
        up.run()
        self.assertEqual(up.checked, 1)

    def test_new_rating_is_sent_and_removed(self):
        s = self.sync()
        s.rate(self.local(A), 4)
        self.wait(lambda: self.rated() == {A: 4})
        s.rate(self.local(A), 0)
        self.wait(lambda: self.rated() == {A: 0} and not s._ratings)
        s.rate(os.path.join(tempfile.gettempdir(), "woanders.mp3"), 3)
        self.assertEqual(s._ratings, {})

    def test_server_away_rating_survives_restart(self):
        away = self.client()
        away.url = "http://127.0.0.1:9"
        s = self.sync(away)
        s.rate(self.local(A), 4)
        self.wait(lambda: s.last_error)
        s.stop(1)
        self.assertEqual(gonic.load_config()["ratings"], {self.local(A): 4})
        s = self.sync(ratings=gonic.load_config()["ratings"])
        self.wait(lambda: self.rated() == {A: 4} and not s._ratings)
        s.stop(1)
        self.assertEqual(gonic.load_config()["ratings"], {})

    def test_not_yet_scanned_track_is_sent_later(self):
        self.add_file("Neu/x.mp3")
        s = self.sync()
        s.rate(self.local("Neu/x.mp3"), 5)
        self.wait(lambda: self.server.calls("getIndexes"))
        done = threading.Event()  # erst weiter, wenn der vergebliche Versuch ganz vorbei ist
        s.submit(lambda: None, lambda *_: done.set())
        self.assertTrue(done.wait(5))
        self.server.dirs["Neu"], self.server.songs["tr-99"] = "al-99", "Neu/x.mp3"
        s.library.forget()  # sonst erst nach CACHE_SECONDS
        s.retry_ratings()
        self.wait(lambda: self.server.ratings == {"tr-99": 5} and not s._ratings)

    def test_last_rating_is_sent_when_closing(self):
        s = self.sync()
        s.library.song_id(self.local(A))
        s.rate(self.local(A), 2)
        s.stop(2)
        self.assertEqual(self.rated(), {A: 2})

    # --- Gehörtes ---
    def test_listen_is_sent_with_its_start(self):
        s = self.sync()
        s.listened(self.local(A), 1700000000.5)
        s.listened(os.path.join(tempfile.gettempdir(), "woanders.mp3"), 1)
        self.wait(lambda: self.server.plays == [(A, 1700000000.5)] and not s.listens.waiting)
        self.assertIn("gehört gemeldet: 1", s.status())

    def test_playing_now(self):
        s = self.sync()
        s.playing(self.local(A))
        self.wait(lambda: self.server.now == [A])
        self.assertEqual((self.server.plays, s.listens.waiting), ([], []))

    def test_server_away_listen_survives_restart(self):
        away = self.client()
        away.url = "http://127.0.0.1:9"
        s = self.sync(away)
        now = time.time()
        s.listened(self.local(A), now)
        self.wait(lambda: s.listens.problem)
        self.assertIn("Der Server ist nicht erreichbar. Nächster Versuch um", s.status())
        s.stop(1)
        kept = gonic.load_config()["listens"]
        self.assertEqual([x[:3] for x in kept], [[self.local(A), now, 0]])
        s = self.sync(listens=kept)
        self.wait(lambda: len(self.server.plays) == 1 and not s.listens.waiting)
        s.stop(1)
        self.assertEqual(gonic.load_config()["listens"], [])

    def test_slow_listenbrainz_holds_nothing_up(self):
        self.server.slow = 1.5
        client = self.client()
        client.timeout = 0.5  # so lange dürfte jeder andere Aufruf brauchen
        s = self.sync(client)
        s.listened(self.local(A), time.time())
        self.wait(lambda: self.server.calls("scrobble"))
        s.rate(self.local(B), 3)
        self.wait(lambda: self.server.ratings)
        self.assertEqual(self.server.plays, [])
        self.wait(lambda: self.server.plays and not s.listens.waiting)
        self.assertEqual(len(self.server.calls("scrobble")), 1)

    def test_listenbrainz_down_tries_one_title_and_loses_none(self):
        self.server.reject = "http post: EOF"
        s = self.sync()
        now = time.time()
        for n, f in enumerate((A, B, C)):
            s.listened(self.local(f), now + n)
        self.wait(lambda: s.listens.problem)
        s.playing(self.local(A))
        time.sleep(0.1)
        self.assertEqual(len(self.server.calls("scrobble")), 1)
        self.assertIn("gonic erreicht ListenBrainz gerade nicht", s.status())
        for n in range(1, 9):  # öfter als LISTEN_TRIES, die Pausen werden länger
            self.assertAlmostEqual(s.listens._pause - time.time(), min(300 * 2 ** (n - 1), 1800), delta=3)
            with s.listens._cond:
                s.listens._pause = 0
                s.listens._cond.notify()
            self.wait(lambda: s.listens._fails == n + 1)
        self.server.reject = ""
        with s.listens._cond:
            s.listens._pause = 0
            s.listens._cond.notify()
        self.wait(lambda: not s.listens.waiting)
        self.assertEqual(sorted(self.server.plays), sorted((f, int((now + n) * 1000) / 1000) for n, f in enumerate((A, B, C))))
        self.assertEqual(s.listens.problem, "")

    def test_wrong_token_is_named(self):
        self.server.reject = "unauthorized: listenbrainz error"
        s = self.sync()
        s.listened(self.local(A), time.time())
        self.wait(lambda: "Token" in s.status())
        self.assertEqual(len(s.listens.waiting), 1)

    def test_rejected_listen_waits_and_gives_up(self):
        self.server.reject = ">= 400: 400: listenbrainz error"
        s = self.sync()
        s.listened(self.local(A), time.time())
        self.wait(lambda: s.listens.waiting and s.listens.waiting[0][2] == 1)
        time.sleep(0.1)  # noch nicht wieder dran
        self.assertEqual(len(self.server.calls("scrobble")), 1)
        with mock.patch.object(gonic, "LISTEN_WAIT", 0):
            with s.listens._cond:
                s.listens.waiting[0][3] = 0
                s.listens._cond.notify()
            self.wait(lambda: not s.listens.waiting)
        self.assertEqual(len(self.server.calls("scrobble")), gonic.LISTEN_TRIES)


if __name__ == "__main__":
    unittest.main()
