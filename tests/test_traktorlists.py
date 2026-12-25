"""Traktors Listen lesen, zusammenführen und zurückschreiben, nur mit erfundenen Dateien."""
import html
import os
import sys
import unittest

sys.path[:0] = [os.path.join(os.path.dirname(__file__), ".."), os.path.dirname(__file__)]
from seplayer import traktor, traktorlists  # noqa: E402
from seplayer.traktorlists import merge  # noqa: E402
from test_traktor import TraktorCase, make_nml  # noqa: E402

NO = lambda: False  # noqa: E731


def key(path):
    return html.escape(path.replace(os.sep, "/:"))


def load(nml):
    with open(nml, encoding="utf-8", newline="") as fh:
        return fh.read()


def add_lists(nml, lists):
    """`lists`: [(Ordner oder "", Name, Kennung, [Dateien])] an die Stelle der Playlists einer Sammlung aus make_nml."""
    def node(name, uid, files):
        body = "".join(f'<ENTRY><PRIMARYKEY TYPE="TRACK" KEY="{key(f)}"></PRIMARYKEY>\n</ENTRY>\n' for f in files)
        return (f'<NODE TYPE="PLAYLIST" NAME="{html.escape(name)}"><PLAYLIST ENTRIES="{len(files)}" TYPE="LIST" UUID="{uid}">{body}'
                '</PLAYLIST>\n</NODE>\n')
    folders = {}
    for folder, *rest in lists:
        folders.setdefault(folder, []).append(node(*rest))
    top = folders.pop("", [])
    smart = '<NODE TYPE="SMARTLIST" NAME="Schlau"><SMARTLIST UUID="s"><SEARCH_EXPRESSION VERSION="1" QUERY="$GENRE % &quot;x&quot;"></SEARCH_EXPRESSION>\n</SMARTLIST>\n</NODE>\n'
    inner = "".join(f'<NODE TYPE="FOLDER" NAME="{html.escape(f)}"><SUBNODES COUNT="{len(n)}">{"".join(n)}</SUBNODES>\n</NODE>\n'
                    for f, n in folders.items())
    text = load(nml)
    at = text.index("<PLAYLISTS>")
    text = (text[:at] + f'<PLAYLISTS><NODE TYPE="FOLDER" NAME="$ROOT"><SUBNODES COUNT="{len(folders) + len(top) + 1}">{inner}{smart}{"".join(top)}'
            "</SUBNODES>\n</NODE>\n</PLAYLISTS>\n<INDEXING></INDEXING>\n</NML>\n")
    with open(nml, "w", encoding="utf-8", newline="") as fh:
        fh.write(text)


class TestMerge(unittest.TestCase):
    def test_both_sides_count(self):
        for base, mine, theirs, want in (
                ("abc", "abc", "abc", "abc"), ("abc", "ab", "abc", "ab"), ("abc", "abc", "ac", "ac"),
                ("abc", "abxc", "abc", "abxc"), ("abc", "abxc", "abcy", "abxcy"), ("abc", "cab", "abc", "cab"),
                ("abc", "abc", "cab", "cab"), ("abc", "cab", "abyc", "cabxy".replace("x", "")), ("abc", "bc", "abcd", "bcd"),
                ("abc", "", "abcd", "d"), ("", "ab", "", "ab"), ("ab", "abx", "abx", "abx"), ("aba", "ab", "aba", "ab"),
                ("aa", "aa", "aa", "aa"), ("abc", "xabc", "abc", "xabc")):
            self.assertEqual("".join(merge(base, mine, theirs)), want, (base, mine, theirs))


class TestLists(TraktorCase):
    def setUp(self):
        super().setUp()
        self.a, self.b, self.c, self.d = (self.song(f"{n} & ä.wav") for n in "abcd")
        make_nml(self.nml, [(f, 51) for f in (self.a, self.b, self.c)])
        add_lists(self.nml, [("Archiv", "Alt", "u1", [self.a, self.b]), ("", "Neu", "u2", [self.b, self.c, self.b])])
        self.lists = self.open()

    def open(self):
        lists = traktorlists.Lists()
        lists.open(self.nml)
        lists.look()
        return lists

    def text(self):
        return load(self.nml)

    def stored(self):
        return {p.id: p.paths for p in traktorlists.read(self.nml)}

    def test_read(self):
        self.assertEqual([(p.folder, p.name, p.paths) for p in self.lists.all()],
                         [(("Archiv",), "Alt", [self.a, self.b]), ((), "Neu", [self.b, self.c, self.b])])
        self.assertFalse(self.lists.look())

    def test_same_content_is_the_same_file(self):
        self.assertEqual(traktorlists.render(self.text(), {p.id: p.paths for p in self.lists.all()}), (self.text(), {"u1": [], "u2": []}))

    def test_change_waits_and_only_touches_that_list(self):
        before = self.text()
        self.lists.change("u1", [self.b, self.c])
        self.assertEqual((self.text(), self.lists.waiting(), self.lists.get("u1").paths), (before, 1, [self.b, self.c]))
        with self.assertRaises(traktor.TraktorError):
            self.lists.write(lambda: True)       # Traktor ist offen
        self.assertEqual((self.text(), self.lists.waiting()), (before, 1))
        again = self.open()                      # übersteht einen Neustart
        self.assertEqual(again.write(NO), 1)
        self.assertEqual((self.stored(), again.waiting()), ({"u1": [self.b, self.c], "u2": [self.b, self.c, self.b]}, 0))
        now = self.text()
        self.assertEqual((now[:now.index("<PLAYLISTS")], now[now.index("<NODE TYPE=\"SMART"):]),
                         (before[:before.index("<PLAYLISTS")], before[before.index("<NODE TYPE=\"SMART"):]))
        self.assertEqual(again.write(NO), 0)

    def test_traktor_changed_it_too(self):
        self.lists.change("u1", [self.a, self.b, self.c])
        new = traktorlists.render(self.text(), {"u1": [self.b]})[0]
        with open(self.nml, "w", encoding="utf-8", newline="") as fh:
            fh.write(new)
        self.lists.write(NO)
        self.assertEqual(self.stored()["u1"], [self.b, self.c])

    def test_new_list(self):
        one = self.lists.create("Mix & \"Match\"", [self.a, self.a, self.c], ("Archiv",))
        two = self.lists.create("Leer", (), ("gibt es nicht",))
        self.assertTrue(self.lists.fresh(one))
        self.assertEqual(self.lists.write(NO), 2)
        found = {p.id: p for p in traktorlists.read(self.nml)}
        self.assertEqual((found[one].name, found[one].folder, found[one].paths), ("Mix & \"Match\"", ("Archiv",), [self.a, self.c]))
        self.assertEqual((found[two].folder, found[two].paths), ((), []))
        self.assertIn('NAME="Archiv"><SUBNODES COUNT="2">', self.text())
        self.assertIn('NAME="$ROOT"><SUBNODES COUNT="4">', self.text())
        self.assertFalse(self.lists.waiting())

    def test_title_traktor_does_not_know_waits(self):
        self.lists.add("u1", [self.a, self.d])
        self.assertEqual(self.lists.strangers("u1"), [])     # das zeigt sich erst beim Schreiben
        self.assertEqual(self.lists.write(NO), 0)
        self.assertEqual((self.lists.strangers("u1"), self.lists.get("u1").paths, self.stored()["u1"]),
                         ([self.d], [self.a, self.b, self.d], [self.a, self.b]))
        playlists = [("Archiv", "Alt", "u1", [self.a, self.b])]
        make_nml(self.nml, [(f, 51) for f in (self.a, self.b, self.c, self.d)])
        add_lists(self.nml, playlists)
        self.assertEqual(self.lists.write(NO), 1)
        self.assertEqual((self.stored()["u1"], self.lists.waiting()), ([self.a, self.b, self.d], 0))

    def test_deleted_in_traktor(self):
        self.lists.change("u1", [self.a])
        make_nml(self.nml, [(self.a, 51)])
        add_lists(self.nml, [("", "Neu", "u2", [self.b])])
        self.assertEqual((self.lists.write(NO), self.lists.waiting(), list(self.stored())), (0, 0, ["u2"]))

    def test_discard_and_back_to_the_same(self):
        self.lists.change("u1", [self.b])
        self.lists.discard("u1")
        self.assertEqual((self.lists.get("u1").paths, self.lists.waiting()), ([self.a, self.b], 0))
        self.lists.change("u1", [self.b])
        self.lists.change("u1", [self.a, self.b])
        self.assertEqual(self.lists.waiting(), 0)

    def test_edited_again_while_writing(self):
        self.lists.change("u1", [self.a, self.b, self.c])

        def running():
            if self.lists.get("u1").paths != [self.a, self.b]:
                self.lists.change("u1", [self.a, self.b])
                self.lists.change("u1", [self.b])
            return False
        self.lists.change("u2", [self.c])
        self.lists.write(running)
        self.assertEqual(self.lists.get("u1").paths, [self.b])
        self.lists.write(NO)
        self.assertEqual((self.stored()["u1"], self.stored()["u2"], self.lists.waiting()), ([self.b], [self.c], 0))


if __name__ == "__main__":
    unittest.main()
