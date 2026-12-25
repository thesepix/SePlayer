"""Bilder von Künstlern und Stilrichtungen von Alben. Bilder: eine eigene „Artist.jpg“ im Künstlerordner, sonst eines von Discogs. Gemerkt wird bei den
Einstellungen, in den Musikordnern entsteht nichts. Ohne Oberfläche."""
import hashlib
import json
import os
import urllib.parse
import urllib.request
from collections import Counter
from datetime import date, timedelta

from . import state as statelib
from .check import norm
from .discogs import _NUMBER, CANDIDATES, Discogs
from .missing import AGENT, AGAIN_AFTER, NET, Busy, Offline, Owned
from .online import spellings

FOLDER = "artist_pics"
STYLES_FILE = "album_styles.json"
NAMES = {"artist", "künstler"}
TYPES = (".jpg", ".jpeg", ".png", ".webp")
MOST = 15_000_000
NONE, OWN, AUTO, MISSING = "none", "own", "auto", "missing"   # keines gewünscht, selbst gewählt, von Discogs, dort keines
_MANY = {"variousartists", "various", "va", "sampler", "samplers", "compilation", "compilations", "soundtrack", "soundtracks"}


def own_file(folder):
    """Bild, das der Nutzer in den Künstlerordner gelegt hat."""
    try:
        return next((os.path.join(folder, n) for n in sorted(os.listdir(folder))
                     if os.path.splitext(n)[0].casefold() in NAMES and n.lower().endswith(TYPES)), None)
    except OSError:
        return None


def is_artist(name, tracks):
    """Ein Künstler und kein Label oder Sampler? Sein Name steht bei mindestens der Hälfte der Titel."""
    key = norm(name)
    mine = sum(1 for t in tracks if key in norm(t.get("artist")) or key == norm(t.get("albumartist")))
    return bool(key) and key not in _MANY and not name.startswith("#") and mine * 2 >= max(len(tracks), 1)


class Photos(Discogs):
    waits = (5,)

    def find(self, artist):
        """Nummer des Künstlers bei Discogs oder „“. Gleiche Namen unterscheiden die Alben, die hier liegen."""
        data = self._get("database/search", q=artist.name, type="artist", per_page=50)
        same = [a for a in data.get("results") or [] if norm(_NUMBER.sub("", a.get("title") or "")) == artist.key]
        if len(same) < 2:
            return str(same[0]["id"]) if same else ""
        owned, best, most = Owned(artist), "", 0
        for a in same[:CANDIDATES]:
            if self.stopped():
                raise Busy("angehalten")
            rows = self._get(f"artists/{a['id']}/releases", sort="year", sort_order="asc", per_page=100, page=1).get("releases") or []
            hits = len({norm(r["title"]) for r in rows if r.get("role") == "Main" and r.get("title") and owned.has(r["title"])})
            if hits > most:
                best, most = str(a["id"]), hits
        return best

    def pictures(self, artist_id):
        """Adressen seiner Bilder, das Hauptbild zuerst."""
        images = [i for i in self._get(f"artists/{artist_id}").get("images") or [] if i.get("uri")]
        return [i["uri"] for i in sorted(images, key=lambda i: i.get("type") != "primary")]


    def styles(self, artist, album):
        """Stilrichtungen des Albums, sonst die groben Genres; leer, wenn es dort nicht sicher zu finden ist."""
        names = spellings(album) or [album]
        want = {norm(n) for n in names}
        for kind, name in ((k, n) for n in names for k in ("master", "release")):
            rows = self._get("database/search", type=kind, artist=artist, release_title=name, per_page=25).get("results") or []
            same = [r for r in rows if norm((r.get("title") or "").split(" - ", 1)[-1]) in want]
            for key in ("style", "genre"):
                found = next((r[key] for r in same if r.get(key)), None)
                if found:
                    return list(dict.fromkeys(map(str, found)))
        return []


def album_names(tracks, folder_name):
    """(Künstler, Album) aus den Titeln; Künstler leer, wenn es viele sind."""
    def common(key):
        value, count = Counter(str(t.get(key) or "").strip() for t in tracks).most_common(1)[0]
        return value if value and count * 2 > len(tracks) else ""
    if not tracks:
        return "", folder_name
    artist = common("albumartist") or common("artist")
    return "" if norm(artist) in _MANY else artist, common("album") or folder_name


def load(url):
    """Bilddaten; nur von Discogs selbst."""
    parts = urllib.parse.urlsplit(url)
    if parts.scheme != "https" or not (parts.hostname or "").endswith(".discogs.com"):
        raise Busy("Unerwartete Adresse")
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": AGENT}), timeout=30) as answer:
            data = answer.read(MOST + 1)
    except NET as exc:
        raise Offline("Discogs ist nicht erreichbar") from exc
    if len(data) > MOST:
        raise Busy("Das Bild ist zu groß")
    return data


class Shelf:
    """Gemerkte Bilder: eine Datei je Künstler, dazu, woher sie kommt."""

    def __init__(self):
        self.dir = os.path.join(statelib.config_dir(), FOLDER)
        try:
            with open(os.path.join(self.dir, "index.json"), encoding="utf-8") as fh:
                data = json.load(fh)
            self.entries = {k: v for k, v in data.items() if isinstance(v, dict)}
        except (OSError, ValueError, AttributeError):
            self.entries = {}

    def state(self, name):
        return self.entries.get(norm(name), {}).get("state") or ""

    def get(self, name):
        return self.entries.get(norm(name), {})

    def file(self, name):
        return os.path.join(self.dir, hashlib.sha1(norm(name).encode()).hexdigest()[:20] + ".img")

    def data(self, name):
        try:
            with open(self.file(name), "rb") as fh:
                return fh.read()
        except OSError:
            return None

    def wants(self, name):
        """Soll bei Discogs nachgesehen werden?"""
        entry = self.get(name)
        if entry.get("state") == MISSING:
            try:
                return (date.today() - date.fromisoformat(entry.get("day") or "")).days >= AGAIN_AFTER
            except ValueError:
                return True
        return not entry or entry.get("state") == AUTO and not os.path.exists(self.file(name))

    def put(self, name, state, data=None, **more):
        os.makedirs(self.dir, exist_ok=True)
        if data:
            self._write(self.file(name), data)
        self.entries[norm(name)] = {"state": state, "day": date.today().isoformat(), **more}
        self._write(os.path.join(self.dir, "index.json"), json.dumps(self.entries, ensure_ascii=False, indent=0).encode())

    def forget(self, name):
        """Wieder von selbst suchen."""
        if self.entries.pop(norm(name), None) is not None:
            self._write(os.path.join(self.dir, "index.json"), json.dumps(self.entries, ensure_ascii=False, indent=0).encode())

    # Stilrichtungen je Album
    def styles(self, artist, album):
        """Gemerkte Liste; None, wenn (wieder) nachgesehen werden soll."""
        if self._styles is None:
            try:
                with open(self._styles_path(), encoding="utf-8") as fh:
                    self._styles = {k: (str(v[0]), [str(s) for s in v[1]]) for k, v in json.load(fh).items()}
            except (OSError, ValueError, AttributeError, TypeError, IndexError, KeyError):
                self._styles = {}
        day, found = self._styles.get(f"{norm(artist)}|{norm(album)}", ("", None))
        if found == [] and day < (date.today() - timedelta(days=AGAIN_AFTER)).isoformat():
            return None
        return found

    def put_styles(self, artist, album, found):
        self.styles(artist, album)
        self._styles[f"{norm(artist)}|{norm(album)}"] = (date.today().isoformat(), found)
        self._write(self._styles_path(), json.dumps(self._styles, ensure_ascii=False).encode())

    _styles = None

    @staticmethod
    def _styles_path():
        return os.path.join(statelib.config_dir(), STYLES_FILE)

    @staticmethod
    def _write(path, data):
        with open(path + ".tmp", "wb") as fh:
            fh.write(data)
        os.replace(path + ".tmp", path)
