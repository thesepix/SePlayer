"""Einzelne Titel nachschlagen und Groß-/Kleinschreibung, ohne Fenster und ohne Netz."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from seplayer import fileops, missing, songs, spelling


def recording(title, *releases, length=200, note=""):
    return {"title": title, "length": length * 1000, "disambiguation": note, "artist-credit": [{"name": "Band"}],
            "releases": [{"id": f"{title}{n}", "title": name, "date": day, "release-group": {"primary-type": kind, "secondary-types": more}}
                         for n, (name, day, kind, *more) in enumerate(releases)]}


class Service(songs.MusicBrainz):
    def __init__(self, answers):
        super().__init__()
        self.answers, self.asked = answers, []

    def _get(self, what, **params):
        self.asked.append(params["query"])
        found = next((v for k, v in self.answers.items() if k in params["query"]), [])
        if isinstance(found, Exception):
            raise found
        return {"recordings": found}


class TestSongs(unittest.TestCase):
    def names(self, track, answers):
        hits, problem = songs.look_up(track, [Service(answers)])
        return [(h.album, h.year, h.exact) for h in hits], problem

    def test_album_comes_before_samplers_and_twice_is_once(self):
        rec = [recording("Song", ("Hits", "1990", "Album", "Compilation"), ("Platte", "1997-05-01", "Album"), ("Platte", "2005", "Album"))]
        self.assertEqual(self.names({"artist": "Band", "title": "song", "duration": 201}, {"Song": rec, "song": rec}),
                         ([("Platte", "1997", True), ("Hits", "1990", True)], ""))

    def test_other_versions_are_marked(self):
        rec = [recording("Song (Live)", ("Tour", "1999", "Album")), recording("Song", ("Platte", "2001", "Album")),
               recording("Something Else", ("Falsch", "2001", "Album"))]
        self.assertEqual(self.names({"artist": "Band", "title": "Song", "duration": 200}, {"Song": rec})[0],
                         [("Platte", "2001", True), ("Tour", "1999", False)])
        self.assertEqual(self.names({"artist": "Band", "title": "Song", "duration": 300}, {"Song": rec})[0][0][2], False)

    def test_remix_is_looked_up_under_the_original_artist(self):
        service = Service({'artist:"Erfinder"': [recording("Stück (Bastler Remix)", ("Remixe", "2003", "EP"))]})
        hits, _p = songs.look_up({"artist": "Bastler", "title": "Erfinder - Stück (Bastler Remix)", "duration": 200}, [service])
        self.assertEqual(([h.album for h in hits], hits[0].exact, len(service.asked)), (["Remixe"], True, 1))
        self.assertEqual(hits[0].writes, {"album": "Remixe", "year": "2003"})

    def test_borrowed_song_is_not_his_version(self):
        song = lambda name, by, album: {**recording(name, (album, "2003", "Album")), "artist-credit": [{"name": by}]}
        star, mine = [song("Lied", "Star", "Hits")], [song("Lied (Bastler Remix)", "Star", "Remixe")]
        look = lambda track, answers: [(h.album, h.original) for h in songs.look_up({"duration": 200, **track}, [Service(answers)], "Bastler")[0]]
        remix, plain = {"artist": "Star", "title": "Lied (Bastler Remix)"}, {"artist": "Star", "title": "Lied"}
        self.assertEqual(look(remix, {'"Star"': star}), [("Hits", True)])
        self.assertEqual(look(remix, {'"Star"': star + mine}), [("Remixe", False)])           # dann ohne die Originale
        self.assertEqual(look(plain, {'"Star"': star}), [("Hits", True)])
        self.assertEqual(look(plain, {'"Bastler"': [song("Lied", "Bastler", "Seine EP")], '"Star"': star}), [("Seine EP", False)])
        own = [song("Lied", "Bastler", "Sampler"), song("Lied (Freund)", "Bastler", "EP")]
        self.assertEqual(look({"artist": "Bastler", "title": "Lied"}, {'"Bastler"': own}), [("Sampler", False), ("EP", False)])

    def test_remixer(self):
        for title, who in (("A (Bastler Remix)", "Bastler"), ("A [der bastler rmx]", "der bastler"), ("A (Zoe's Dub Mix)", "Zoe"), ("A (Radio Edit)", ""),
                           ("A (Extended Club Mix)", ""), ("A (Remix)", ""), ("A (Freund)", "")):
            self.assertEqual(songs.remixer(title), who)

    def test_trouble_is_told(self):
        self.assertEqual(self.names({"artist": "Band", "title": "Song"}, {"Song": missing.Busy("überlastet")}), ([], "überlastet"))
        self.assertEqual(self.names({"artist": "", "title": "Song"}, {}), ([], ""))


class TestSpelling(unittest.TestCase):
    def test_words(self):
        for old, new in (("nightmares on wax", "Nightmares On Wax"), ("Boards of Canada", "Boards of Canada"), ("BBH", "BBH"),
                         ("EAST HASTINGS", "East Hastings"), ("don't look", "Don't Look"), ("the 3rd ear", "The 3rd Ear"),
                         ("a feat. b", "A feat. B"), ("name@host.com", "Name@host.com"), ("song v2", "Song v2"), ("über alles", "Über Alles"),
                         ("µ-ziq", "µ-Ziq"), ("", ""), ("東京", "東京")):
            self.assertEqual(spelling.tidy(old), new)

    def test_same_name_everywhere(self):
        tracks = [{"artist": "deadmau5", "title": "One"}, {"artist": "Aphex TWIN", "title": "Two"}, {"artist": "Aphex TWIN", "title": "three"},
                  {"artist": "aphex twin", "title": "Four"}]
        self.assertEqual([(k, a, b) for _t, k, a, b in spelling.plan(tracks)],
                         [("artist", "deadmau5", "Deadmau5"), ("title", "three", "Three"), ("artist", "aphex twin", "Aphex TWIN")])


class TestNames(unittest.TestCase):
    def test_no_number_is_invented(self):
        tracks = [{"path": "a/x.mp3", "track": "", "artist": "Band", "title": "One"}, {"path": "a/y.mp3", "track": "3", "artist": "Band", "title": "Two"}]
        self.assertEqual([n for _t, n in fileops.planned_names(tracks, fileops.DEFAULT_PATTERN)], ["Band - One.mp3", "03 - Band - Two.mp3"])
