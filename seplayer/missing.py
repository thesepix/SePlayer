"""Was fehlt in der Sammlung? Offizielle Alben und EPs der eigenen Künstler laut MusicBrainz und (discogs.py) Discogs, abzüglich dessen, was da ist
oder was der Nutzer absichtlich nicht hat. Ohne Oberfläche; hinaus gehen nur Künstlernamen."""
import http.client
import json
import os
import re
import sqlite3
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, timedelta
from difflib import SequenceMatcher

from . import state as statelib
from .check import norm

API = "https://musicbrainz.org/ws/2/"
AGENT = "MusicCollectionPlayer/1.0"
PAUSE = 1.2                       # Sekunden zwischen zwei Anfragen; erlaubt ist überall etwa eine pro Sekunde
WAITS = (2, 3, 5, 8, 12, 20)      # MusicBrainz ist oft überlastet und bittet dann um Geduld
AGAIN_AFTER = 30                  # Tage, bis ein Künstler neu nachgesehen wird
NEW_DAYS = 365                    # so lange gilt eine Veröffentlichung als neu
GOOD, ENOUGH = 4, 3               # „meine Künstler“: mindestens drei Titel mit vier oder mehr Sternen
PAGE, MOST = 100, 600
CANDIDATES = 4
DB_FILE = "missing.sqlite"
TABLES = {"MusicBrainz": "artists", "Discogs": "discogs"}
HAVE, NO = "have", "no"
SINGLE = "Single"
SONGS = 2                         # so viele eigene Titel müssen Singles sein, damit er ohne Album sicher erkannt ist

_NOBODY = {"", "various", "variousartists", "va", "unknown", "unknownartist", "diverse", "div", "artist", "untitled"}
_YEAR = re.compile(r"^\s*[\[(]?(19|20)\d\d[\])]?\s*[-–.]?\s+")
_BRACKETS = re.compile(r"\s*[\[(][^\])]*[\])]")
_KIND = re.compile(r"[\s,-]+(e\.?\s?p\.?|l\.?p\.?|album|single|maxi)\s*$", re.I)
_OTHER = re.compile(r"\b(remix\w*|rmx\w*|live|demos?|instrumentals?|b-?sides|sampler|best|sessions?)\b", re.I)
_TOGETHER = re.compile(r"\s*(?:[&,;/+×]|\b(?:and|und|vs\.?|feat\.?|ft\.?|featuring|with|x)\s)\s*", re.I)  # „A & B“, „A vs. B“
_COUNT = re.compile(r"\d+|\b[ivx]+\b", re.I)


class Offline(Exception):
    pass


class Busy(Exception):
    pass


class Refused(Busy):
    """Schlüssel ungültig: später noch einmal hilft nicht."""


@dataclass
class Release:
    id: str
    title: str
    kind: str          # „Album“, „EP“ oder „Single“
    extra: list        # „Live“, „Remix“, „Compilation“ …
    day: str           # „2013“, „2013-04“, „2013-04-22“ oder leer

    @property
    def year(self):
        return self.day[:4]

    def is_new(self, today=None):
        """Ohne genaues Datum zählt das Jahr; was erst angekündigt ist, gilt auch als neu."""
        first = (today or date.today()) - timedelta(days=NEW_DAYS)
        return bool(self.day) and self.day >= first.isoformat()[:len(self.day)]


@dataclass
class Artist:
    """Ein Künstler der Sammlung."""
    key: str
    name: str = ""
    good: int = 0
    albums: set = field(default_factory=set)  # Namen aus Tags und Ordnern
    songs: set = field(default_factory=set)   # seine Titel, mit `_song` vereinfacht
    folders: set = field(default_factory=set)
    genres: Counter = field(default_factory=Counter)
    tracks: int = 0
    stars: list = field(default_factory=list)


@dataclass
class Found:
    """Was eine Datenbank über ihn weiß. `id` leer: nicht gefunden oder nicht sicher derselbe."""
    day: str
    id: str = ""
    releases: list = field(default_factory=list)


# ---------- Sammlung ----------

def _song(title):
    """Vereinfachter Titel; Klammern bleiben nur, wenn sie eine andere Fassung nennen."""
    bare = _BRACKETS.sub("", str(title or ""))
    return norm(bare) if norm(bare) and not _OTHER.search(title) else norm(title)


def artists(albums):
    """`albums`: {Ordner: {Datei: Angaben}} -> {Schlüssel: Artist}"""
    out, names, shared = {}, {}, {}
    for folder, files in albums.items():
        home = norm(os.path.basename(os.path.dirname(folder)))
        for facts in files.values():
            key = norm(facts["artist"])
            if key in _NOBODY:
                continue
            a = out.setdefault(key, Artist(key))
            names.setdefault(key, Counter())[facts["artist"].strip()] += 1
            a.good += (facts["rating"] or 0) >= GOOD
            a.albums.add(facts["album"].strip())
            a.songs.add(_song(facts.get("title")))
            a.folders.add(folder)
            a.tracks += 1
            a.genres.update(g.strip() for g in re.split(r"[,;/]", str(facts.get("genre") or "")) if g.strip())
            if facts["rating"]:
                a.stars.append(facts["rating"])
            a.albums.add(os.path.basename(folder))
            shared.setdefault(facts["artist"], set()).update((facts["album"].strip(), os.path.basename(folder)))
        if home in out:  # sein eigener Ordner: auch wenn in den Tags „A & B“ steht
            out[home].albums.add(os.path.basename(folder))
    for name, titles in shared.items():  # gemeinsame Alben zählen für jeden von ihnen
        parts = _TOGETHER.split(name)
        for key in {norm(p) for p in parts} if len(parts) > 1 else ():
            if key in out:
                out[key].albums |= titles
    for key, a in out.items():
        a.name = names[key].most_common(1)[0][0]
        a.albums.discard("")
        a.songs.discard("")
    return out


def favourites(all_artists):
    """Nur wer dem Nutzer etwas bedeutet, die Liebsten zuerst."""
    return sorted((a for a in all_artists.values() if a.good >= ENOUGH), key=lambda a: (-a.good, a.name.casefold()))


# ---------- Vergleichen ----------

ALIKE = 0.86        # so ähnlich gelten zwei Namen als derselbe

def _forms(title, artist=""):
    """Schreibweisen eines Titels: mit und ohne Jahr, Künstler, Klammern und „EP“."""
    title = _YEAR.sub("", title.replace("×", "x").strip())
    title = re.sub(r"^\s*" + re.escape(artist) + r"\s*[-–:]\s*", "", title, flags=re.I) if artist else title
    out = {title}
    for change in (lambda t: _BRACKETS.sub("", t), lambda t: _KIND.sub("", t)):
        out |= {change(t) for t in out}
    return {t for t in out if norm(t)}


class _Spelling:
    """Eine Schreibweise mit allem, was der Vergleich braucht: bei großen Sammlungen sind es Millionen Paare."""
    __slots__ = ("text", "key", "other", "count", "letters")

    def __init__(self, title):
        self.text, self.key, self.letters = title.casefold(), norm(title), None
        self.other = {m.lower() for m in _OTHER.findall(title)}
        self.count = [m.lower() for m in _COUNT.findall(title)]


def spellings(title, artist=""):
    return [_Spelling(t) for t in _forms(title, artist)]


def alike(a, b):
    """Zwei Titel bis auf Tippfehler gleich?"""
    return Owned._close(_Spelling(a), _Spelling(b))


class Owned:
    """Die Alben eines Künstlers, vorbereitet zum Vergleichen."""

    def __init__(self, artist):
        self.artist = artist
        self.spelled = [_Spelling(f) for f in {f for a in artist.albums for f in _forms(a, artist.name)}]
        self.keys = {s.key for s in self.spelled}

    def has(self, title):
        return self.like(spellings(title, self.artist.name))

    def like(self, mine):
        """`mine`: `spellings` eines Titels, damit er für viele Vergleiche nur einmal zerlegt wird."""
        if any(s.key in self.keys for s in mine):
            return True
        return any(self._close(t, o) for t in mine if len(t.key) >= 6 for o in self.spelled)

    def has_songs(self, title):
        """Single: Sind alle Titel da, die sie im Namen trägt („A / B“)?"""
        title = re.sub(r"^\s*" + re.escape(self.artist.name) + r"\s*[-–:]\s*", "", title, flags=re.I) if self.artist.name else title
        parts = [_song(_KIND.sub("", p)) for p in re.split(r"\s+/\s*|\s*/\s+", title)]
        return all(p in self.artist.songs for p in parts)

    @staticmethod
    def _close(title, owned):
        """Tippfehler oder ein Zusatz wie die Katalognummer. „Vol. 2“ ist nicht „Vol. 3“ und Remixe sind ein anderes Album."""
        a, b = title.key, owned.key
        inside, both = a in b, len(a) + len(b)
        if not inside and 2 * min(len(a), len(b)) <= ALIKE * both or title.other != owned.other:
            return False
        if inside and re.search(r"(^|[\W_])" + re.escape(title.text) + r"($|[\W_])", owned.text):
            rest = owned.text.replace(title.text, " ", 1)
            return not re.search(r"\b(vol|volume|part|pt|no|chapter|teil)\b", rest)
        if title.count != owned.count or 2 * min(len(a), len(b)) <= ALIKE * both:
            return False
        for s in (title, owned):
            s.letters = s.letters or Counter(s.key)
        if 2 * (title.letters & owned.letters).total() <= ALIKE * both:  # so ähnlich können sie höchstens sein
            return False
        return SequenceMatcher(None, a, b).ratio() > ALIKE


def split(artist, releases):
    """(vorhanden, fehlt)"""
    owned, have, lost = Owned(artist), [], []
    for r in releases:
        (have if owned.has(r.title) or r.kind == SINGLE and owned.has_songs(r.title) else lost).append(r)
    return have, lost


def sure_of(artist, releases):
    """Wie sicher ist das derselbe? Vorhandene Alben zählen, ersatzweise mehrere Singles, deren Titel da sind. 0: nicht sicher."""
    owned = Owned(artist)
    albums = sum(owned.has(r.title) for r in releases)
    songs = sum(r.kind == SINGLE and owned.has_songs(r.title) for r in releases)
    return albums * 1000 + songs if albums or songs >= SONGS else 0


# ---------- Abfragen ----------

NET = (OSError, http.client.HTTPException)   # das zweite: Die Verbindung riss mitten in der Antwort ab

class Service:
    """Geduldige Abfrage einer Datenbank."""
    NAME, headers, waits = "", {}, None   # waits: eigene Pausen statt WAITS, wenn jemand vor dem Fenster wartet

    def __init__(self, stopped=lambda: False, sleep=time.sleep):
        self.stopped, self._sleep, self._last = stopped, sleep, 0.0

    def _fetch(self, url):
        for wait in (*(WAITS if self.waits is None else self.waits), None):
            rest = PAUSE - (time.monotonic() - self._last)
            if rest > 0:
                self._sleep(rest)
            try:
                request = urllib.request.Request(url, headers={"User-Agent": AGENT, "Accept": "application/json", **self.headers})
                with urllib.request.urlopen(request, timeout=30) as answer:
                    return json.load(answer)
            except urllib.error.HTTPError as exc:
                if exc.code == 401:
                    raise Refused(f"{self.NAME} nimmt den Schlüssel nicht an") from exc
                if exc.code not in (429, 500, 502, 503, 504):
                    error = Busy(f"{self.NAME} antwortet mit Fehler {exc.code}")
                    error.code = exc.code
                    raise error from exc
            except (*NET, ValueError) as exc:
                raise Offline(f"{self.NAME} ist nicht erreichbar") from exc
            finally:
                self._last = time.monotonic()
            if wait is None or self.stopped():
                raise Busy(f"{self.NAME} ist gerade überlastet")
            self._sleep(wait)


class MusicBrainz(Service):
    NAME = "MusicBrainz"

    def _get(self, what, **params):
        return self._fetch(f"{API}{what}?{urllib.parse.urlencode({'fmt': 'json', **params})}")

    def releases(self, artist_id):
        """Alben, EPs und Singles, von denen es eine offizielle Ausgabe gibt."""
        out, offset = [], 0
        while offset < MOST:
            data = self._get("release-group", artist=artist_id, type="album|ep|single", limit=PAGE, offset=offset,
                             **{"release-group-status": "website-default"})
            groups = data.get("release-groups") or []
            out += [Release(g["id"], g["title"], g.get("primary-type") or "Album", list(g.get("secondary-types") or ()),
                            g.get("first-release-date") or "") for g in groups]
            offset += PAGE
            if len(groups) < PAGE:
                break
        return out

    def editions(self, release_id):
        """Rohe Antwort: alle offiziellen Ausgaben mit ihren Titeln."""
        return self._get("release", inc="recordings media", status="official", limit=PAGE, **{"release-group": release_id})

    def look_up(self, artist, known=None, elsewhere=()):
        """Found. Viele Namen gibt es mehrfach: Es zählt nur, wer etwas gemacht hat, das hier liegt."""
        name = artist.name.replace("\\", " ").replace('"', " ")
        data = self._get("artist", query=f'artist:"{name}" OR alias:"{name}"', limit=25)
        same = [a for a in data.get("artists") or [] if artist.key in {
            norm(a.get("name")), *(norm(x.get("name")) for x in a.get("aliases") or ())}]
        best, most = Found(date.today().isoformat()), 0
        for a in same[:CANDIDATES]:
            if self.stopped():
                raise Busy("angehalten")
            releases = self.releases(a["id"])
            hits = sure_of(artist, releases)
            if hits > most:
                best, most = Found(best.day, a["id"], releases), hits
        return best


# ---------- Merken ----------

class Store:
    """Antworten und Entscheidungen. Jeder Thread öffnet seinen eigenen."""

    def __init__(self):
        self.db = sqlite3.connect(os.path.join(statelib.config_dir(), DB_FILE), timeout=5)
        for table in TABLES.values():
            self.db.execute(f"CREATE TABLE IF NOT EXISTS {table} (key TEXT PRIMARY KEY, day TEXT, id TEXT, releases TEXT)")
        self.db.execute("CREATE TABLE IF NOT EXISTS singles (source TEXT, key TEXT, PRIMARY KEY (source, key))")
        self.db.execute("CREATE TABLE IF NOT EXISTS editions (id TEXT PRIMARY KEY, found TEXT)")
        self.db.execute("CREATE TABLE IF NOT EXISTS choices (id TEXT PRIMARY KEY, what TEXT)")

    def found(self, source="MusicBrainz"):
        return {k: Found(day, i, [Release(*r) for r in json.loads(rs)])
                for k, day, i, rs in self.db.execute(f"SELECT * FROM {TABLES[source]}")}

    def save(self, key, found, source="MusicBrainz"):
        rows = [[r.id, r.title, r.kind, r.extra, r.day] for r in found.releases]
        with self.db:
            self.db.execute(f"INSERT OR REPLACE INTO {TABLES[source]} VALUES (?,?,?,?)",
                            (key, found.day, found.id, json.dumps(rows, ensure_ascii=False)))
            self.db.execute("INSERT OR REPLACE INTO singles VALUES (?,?)", (source, key))

    def with_singles(self):
        """{(Quelle, Künstler)}: Antworten von früher kennen noch keine Singles."""
        return set(self.db.execute("SELECT source, key FROM singles"))

    def editions(self):
        """{ID der Veröffentlichung: [(Jahr, [[Titel, …], …]), …]}"""
        return {i: json.loads(found) for i, found in self.db.execute("SELECT * FROM editions")}

    def save_editions(self, release_id, found):
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO editions VALUES (?,?)", (release_id, json.dumps(found, ensure_ascii=False)))

    def choices(self):
        """{ID der Veröffentlichung oder „artist:“ + Schlüssel: HAVE oder NO}"""
        return dict(self.db.execute("SELECT * FROM choices"))

    def choose(self, which, what):
        with self.db:
            if what:
                self.db.execute("INSERT OR REPLACE INTO choices VALUES (?,?)", (which, what))
            else:
                self.db.execute("DELETE FROM choices WHERE id=?", (which,))

    def close(self):
        self.db.close()


def due(found, today=None):
    return not found or found.day <= ((today or date.today()) - timedelta(days=AGAIN_AFTER)).isoformat()
