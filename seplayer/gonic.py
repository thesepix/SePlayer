"""Weiterhören über einen gonic-Server (Subsonic-API) — ohne GUI-Abhängigkeit, nur Standardbibliothek.

Client   Aufrufe mit Salt+Token, klare Fehlerarten
Library  lokale Datei <-> Titel am Server, immer über den Pfad relativ zum Musikordner
Upload   überträgt einmalig alle Sterne aus den Dateien; einzelne neue meldet Sync.rate
Shelf    Lieblingsalben (star) und Playlists des Servers; läuft in demselben Hintergrund-Thread
Sync     Hintergrund-Thread: meldet die Wiedergabe (Play-Queue) und sucht den Stand anderer Geräte

Gehörtes (Sync.listened) meldet SePlayer mit `scrobble`; gonic zählt es und reicht es an ListenBrainz weiter, wenn der
Nutzer dort sein Konto verbunden hat. „Läuft gerade“ (Sync.playing) geht denselben Weg; gonic zählt auch das als gehört.

Regeln: nie raten (kein eindeutiger Treffer = überspringen), Server weg = still weiter.
"""
import hashlib
import json
import os
import re
import secrets
import socket
import threading
import time
import traceback
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

from . import errorlog
from . import state as statelib
from . import tags as taglib
from .follow import Follow

CONFIG_FILE = "gonic.json"
API_VERSION = "1.15.0"
TIMEOUT = 4.0
SHELF_TIMEOUT = 20.0                  # Herzen und Playlists: ein beschäftigter Server braucht dafür länger
QUEUE_BEFORE, QUEUE_AFTER = 50, 149   # + laufender Titel = höchstens 200 gemeldete Titel
MAX_ACCEPT = 500                      # so viele Titel übernimmt „Weiterhören“ höchstens
UPLOAD_TIMEOUT = 30.0                 # Sterne übertragen darf auch warten, wenn der Server gerade einliest
UPLOAD_WAITS = (5, 15, 60, 120)       # Sekunden Pause vor jedem neuen Versuch, wenn der Server hängt
LIST_TIMEOUT, LIST_WAITS = 180.0, (10,)  # große Ordner (fast 900 Titel) braucht gonic auf einem NAS lange
CACHE_SECONDS = 600                   # danach Ordner am Server neu nachsehen
LISTEN_TRIES = 5                      # so oft versucht, wenn der Server Gehörtes ablehnt; Funkstille zählt nicht
LISTEN_WAIT, LISTEN_KEEP = 300, 14 * 86400  # Sekunden bis zum nächsten Versuch / so lange auf unbekannte Titel warten
LISTEN_TIMEOUT, LISTEN_PAUSE_MAX = 90.0, 1800  # so lange darf ListenBrainz brauchen / längste Pause, wenn es klemmt
NOW_KEEP = 60                         # „läuft gerade“ ist danach veraltet
DISMISS_SECONDS = 3600                # so lange wird ein weggeklickter Titel nicht noch einmal angeboten
PHONE_CLIENTS = ("tempus", "tempo", "symfonium", "dsub", "substreamer", "ultrasonic", "subtracks", "amperfy", "play:sub")


class GonicError(Exception):
    """kind: offline | auth | server | address"""

    def __init__(self, kind, message):
        super().__init__(message)
        self.kind = kind


# ---------- Einstellungen ----------

def config_path():
    return os.path.join(statelib.config_dir(), CONFIG_FILE)


def load_config():
    try:
        with open(config_path(), encoding="utf-8") as fh:
            data = json.load(fh)
            return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_config(data):
    """Eigene Datei, nur für den Benutzer lesbar: Salt+Token genügen zum Anmelden."""
    path = config_path()
    try:
        fd = os.open(path + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with open(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=2)
        os.replace(path + ".tmp", path)
        return True
    except OSError:
        return False


def make_token(password):
    """(Salt, Token) — das Passwort selbst wird nirgends gespeichert."""
    salt = secrets.token_hex(8)
    return salt, hashlib.md5((password + salt).encode("utf-8")).hexdigest()


def clean_url(text):
    """Adresse wie eingetippt -> 'http://host:port'; '' wenn unbrauchbar."""
    text = (text or "").strip()
    if "://" not in text:
        text = "http://" + text
    text = text.rstrip("/")
    if text.endswith("/rest"):
        text = text[:-5]
    try:
        parts = urllib.parse.urlsplit(text)
        parts.port  # noqa: B018 — wirft bei ungültigem Port
    except ValueError:
        return ""
    return text if parts.scheme in ("http", "https") and parts.hostname else ""


def client_name():
    host = re.sub(r"[^\w.-]+", "-", socket.gethostname().split(".")[0]).strip("-")
    return f"SePlayer-{host or 'PC'}"


def is_ready(cfg):
    return bool(cfg.get("enabled") and all(cfg.get(k) for k in ("url", "user", "salt", "token", "music_dir")))


# ---------- Server ----------

class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None  # Zugangsdaten nie an eine andere Adresse weitergeben


class Client:
    def __init__(self, url, user, salt, token, name=None, timeout=TIMEOUT):
        self.url, self.user, self.salt, self.token = url, user, salt, token
        self.name = name or client_name()
        self.timeout = timeout
        self.offset = 0.0  # Uhr des Servers minus eigene Uhr
        self._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect)

    def call(self, endpoint, **params):
        """Als POST: Zugangsdaten stehen so nicht in der Adresse, und lange Queues passen immer."""
        fields = {"u": self.user, "t": self.token, "s": self.salt, "v": API_VERSION, "c": self.name, "f": "json",
                  **params}
        body = urllib.parse.urlencode(fields, doseq=True).encode("ascii")
        started = time.time()
        try:
            with self._opener.open(f"{self.url}/rest/{endpoint}.view", body, self.timeout) as resp:
                raw, date = resp.read(), resp.headers.get("Date")
        except urllib.error.HTTPError as exc:
            exc.close()
            raise GonicError("address", f"Unter dieser Adresse antwortet kein Musikserver (HTTP {exc.code}).") from exc
        except (OSError, ValueError) as exc:  # URLError, Timeout, Verbindung abgebrochen
            raise GonicError("offline", "Der Server ist nicht erreichbar.") from exc
        except Exception as exc:  # http.client.HTTPException
            raise GonicError("address", "Unter dieser Adresse antwortet kein Musikserver.") from exc
        try:
            answer = json.loads(raw)["subsonic-response"]
            status = answer["status"]
        except (ValueError, KeyError, TypeError) as exc:
            raise GonicError("address", "Unter dieser Adresse antwortet kein Musikserver.") from exc
        if date:
            try:
                self.offset = parsedate_to_datetime(date).timestamp() + 0.5 - (started + time.time()) / 2
            except ValueError:
                pass
        if status != "ok":
            error = answer.get("error") or {}
            if error.get("code") in (40, 41):
                raise GonicError("auth", "Benutzer oder Passwort stimmen nicht.")
            raise GonicError("server", f"Der Server meldet: {error.get('message') or 'unbekannter Fehler'}")
        return answer

    def now(self):
        """Jetzt nach der Uhr des Servers."""
        return time.time() + self.offset

    def ping(self):
        self.call("ping")

    def top_folders(self):
        indexes = self.call("getIndexes").get("indexes") or {}
        return [(a["name"], a["id"]) for i in indexes.get("index") or [] for a in i.get("artist") or []]

    def with_timeout(self, timeout):
        """Eigene Verbindung mit denselben Zugangsdaten, für einen weiteren Thread."""
        return Client(self.url, self.user, self.salt, self.token, self.name, timeout)

    def _children(self, folder_id):
        return (self.call("getMusicDirectory", id=folder_id).get("directory") or {}).get("child") or []

    def rated_directory(self, folder_id):
        """Wie `directory`, Titel als (Name, (ID, Sterne))."""
        children = self._children(folder_id)
        return ([(c.get("title") or "", c["id"]) for c in children if c.get("isDir")],
                [(split_path(c["path"])[-1], (c["id"], c.get("userRating") or 0))
                 for c in children if not c.get("isDir") and c.get("path")])

    def newest_albums(self, count):
        """Zuletzt dazugekommene Alben: [(ID, Zahl der Titel)]. Auch verschobene Ordner sind für den Server neu."""
        found = (self.call("getAlbumList2", type="newest", size=count).get("albumList2") or {}).get("album") or []
        return [(a["id"], a.get("songCount") or 0) for a in found]

    def recent_albums(self, count):
        """Zuletzt gehörte Alben von allen Geräten: [ID], neueste zuerst."""
        found = (self.call("getAlbumList2", type="recent", size=count).get("albumList2") or {}).get("album") or []
        return [a["id"] for a in found]

    def rated_album(self, album_id):
        """[(Pfad am Server, Sterne)]"""
        return [(s["path"], s.get("userRating") or 0)
                for s in (self.call("getAlbum", id=album_id).get("album") or {}).get("song") or [] if s.get("path")]

    def search_songs(self, query, count=100):
        """Titel per Suche: [(Pfad am Server, (ID, Sterne))]. Für Ordner, deren Liste der Server nicht schafft."""
        found = (self.call("search3", query=query, songCount=count, artistCount=0, albumCount=0)
                 .get("searchResult3") or {}).get("song") or []
        return [(c["path"], (c["id"], c.get("userRating") or 0)) for c in found if c.get("path")]

    def set_rating(self, song_id, stars):
        self.call("setRating", id=song_id, rating=stars)

    def scrobble(self, song_id, at, heard=True):
        """heard=False: läuft gerade."""
        self.call("scrobble", id=song_id, time=int(at * 1000), submission="true" if heard else "false")

    def directory(self, folder_id):
        """(Unterordner, Titel) als Listen von (Name, ID)."""
        children = self._children(folder_id)
        folders = [(c.get("title") or "", c["id"]) for c in children if c.get("isDir")]
        songs = [(split_path(c["path"])[-1], c["id"]) for c in children if not c.get("isDir") and c.get("path")]
        return folders, songs

    def bookmarks(self):
        """{Titel-ID: Kommentar}"""
        found = (self.call("getBookmarks").get("bookmarks") or {}).get("bookmark") or []
        return {b["entry"]["id"]: b.get("comment") or "" for b in found if b.get("entry")}

    def delete_bookmark(self, song_id):
        self.call("deleteBookmark", id=song_id)

    def save_queue(self, song_ids, current, seconds):
        """`current` None: durchgehört, es gibt nichts weiterzuhören."""
        now = {} if current is None else {"current": current, "position": int(seconds * 1000)}
        self.call("savePlayQueue", id=song_ids, **now)

    def play_queue(self):
        return self.call("getPlayQueue").get("playQueue") or {}

    def starred_albums(self):
        return (self.call("getStarred2").get("starred2") or {}).get("album") or []

    def star(self, album_id, on):
        self.call("star" if on else "unstar", albumId=album_id)

    def starred(self):
        return self.call("getStarred2").get("starred2") or {}

    def artists(self):
        """Album-Künstler nach den Tags: [(Name, ID)]"""
        found = self.call("getArtists").get("artists") or {}
        return [(a["name"], a["id"]) for i in found.get("index") or [] for a in i.get("artist") or []]

    def star_artist(self, artist_id, on):
        self.call("star" if on else "unstar", artistId=artist_id)

    def album_path(self, album_id):
        """Ordner eines Albums, wie der Server ihn kennt; '' wenn es keine Titel (mehr) hat."""
        children = self._children(album_id)
        path = next((c["path"] for c in children if not c.get("isDir") and c.get("path")), "")
        return "/".join(split_path(path)[:-1])

    def playlists(self):
        return (self.call("getPlaylists").get("playlists") or {}).get("playlist") or []

    def playlist(self, playlist_id):
        return self.call("getPlaylist", id=playlist_id).get("playlist") or {}

    def create_playlist(self, name, song_ids, playlist_id=None):
        """Mit `playlist_id` wird deren ganzer Inhalt ersetzt, in dieser Reihenfolge."""
        extra = {"playlistId": playlist_id} if playlist_id else {}
        return self.call("createPlaylist", name=name, songId=song_ids, **extra).get("playlist") or {}

    def update_playlist(self, playlist_id, **changes):
        self.call("updatePlaylist", playlistId=playlist_id, **changes)

    def delete_playlist(self, playlist_id):
        self.call("deletePlaylist", id=playlist_id)


# ---------- Pfade ----------

def split_path(path):
    """Pfad vom Server in Teile (gonic unter Windows liefert Backslashes)."""
    return path.split("/") if "/" in path else path.split("\\")


def _nfc(name):
    return unicodedata.normalize("NFC", name)


def _loose(name):
    return _nfc(_nfc(name).casefold())


def pick(entries, name):
    """Eintrag (Name, Wert) zum Namen: erst genau (NFC), dann ohne Groß/Klein. Mehrdeutig = None."""
    for norm in (_nfc, _loose):
        want = norm(name)
        hits = [value for n, value in entries if norm(n) == want]
        if hits:
            return hits[0] if len(hits) == 1 else None
    return None


def _parts(path):
    drive, rest = os.path.splitdrive(os.path.abspath(path))
    return [drive] + [p for p in rest.split(os.sep) if p]


def relative_parts(path, root):
    """Teile des Pfads unterhalb des Musikordners; None, wenn er nicht darin liegt."""
    p, r = _parts(path), _parts(root)
    if len(p) <= len(r) or any(_loose(a) != _loose(b) for a, b in zip(p, r, strict=False)):
        return None
    return p[len(r):]


def local_path(root, server_path, exists=os.path.isfile):
    """Lokale Datei zum Pfad vom Server; None, wenn es sie nicht gibt. Verlässt nie den Musikordner.
    Mit `exists=os.path.isdir` für Ordner."""
    parts = split_path(server_path or "")
    if any(p in ("", ".", "..") or (os.name == "nt" and any(c in p for c in ':\\')) for p in parts):
        return None
    direct = os.path.join(root, *parts)
    if exists(direct):
        return direct
    here = root
    for part in parts:  # andere Schreibweise (NFD, Groß/Klein)?
        try:
            found = pick([(n, n) for n in os.listdir(here)], part)
        except OSError:
            return None
        if not found:
            return None
        here = os.path.join(here, found)
    return here if exists(here) else None


class Library:
    """Titel-IDs zu lokalen Dateien; gelesene Ordner bleiben einige Minuten im Speicher."""

    def __init__(self, client, root):
        self.client, self.root = client, root
        self.cached_only = False  # beim Beenden: nichts mehr nachladen
        self._top = None          # (gelesen um, [(Name, ID)])
        self._dirs = {}           # Ordner-ID -> (gelesen um, Ordner, Titel)

    def _fresh(self, entry):
        return entry and (self.cached_only or time.monotonic() - entry[0] < CACHE_SECONDS)

    def _top_folders(self):
        if not self._fresh(self._top):
            if self.cached_only:
                return []
            self._top = (time.monotonic(), self.client.top_folders())
        return self._top[1]

    def _directory(self, folder_id):
        if not self._fresh(self._dirs.get(folder_id)):
            if self.cached_only:
                return [], []
            try:
                self._dirs[folder_id] = (time.monotonic(), *self.client.directory(folder_id))
            except GonicError as exc:
                if exc.kind != "server":
                    raise
                self._top, self._dirs = None, {}  # Ordner-ID gilt nicht mehr: beim nächsten Mal neu auflösen
                return [], []
        return self._dirs[folder_id][1:]

    def song_id(self, path):
        parts = relative_parts(path, self.root)
        if not parts or len(parts) < 2:  # Dateien direkt im Musikordner führt getIndexes nicht auf
            return None
        folder = self._folder(parts[:-1])
        return pick(self._directory(folder)[1], parts[-1]) if folder is not None else None

    def _folder(self, parts):
        folder = pick(self._top_folders(), parts[0])
        for name in parts[1:]:
            if folder is None:
                return None
            folder = pick(self._directory(folder)[0], name)
        return folder

    def album_id(self, path):
        """ID des Ordners, wenn er selbst Titel enthält: nur dann ist er für den Server ein Album."""
        parts = relative_parts(path, self.root)
        folder = self._folder(parts) if parts else None
        return folder if folder is not None and self._directory(folder)[1] else None

    def forget(self):
        """Nächstes Mal alles neu nachsehen."""
        self._top, self._dirs = None, {}


def check_connection(client, root):
    """Für „Verbindung testen“: Satz zum Anzeigen oder GonicError."""
    client.ping()
    names = [n for n, _ in client.top_folders()]
    if not names:
        return "Verbunden. Der Server hat noch keine Musik eingelesen."
    if not root or not os.path.isdir(root):
        return "Verbunden, aber den Musikordner auf diesem Rechner gibt es nicht."
    try:
        here = [(n, n) for n in os.listdir(root)]
    except OSError:
        return "Verbunden, aber der Musikordner auf diesem Rechner ist nicht lesbar."
    found = sum(1 for n in names if pick(here, n))
    if not found:
        return "Verbunden, aber kein Ordner vom Server liegt in diesem Musikordner. Ist es der richtige?"
    return f"Verbunden. {found} von {len(names)} Ordnern vom Server liegen auch im Musikordner."


# ---------- Sterne ----------

class Upload:
    """Einmal alle Sterne aus den Dateien zum Server bringen (gonic liest sie selbst nicht). Füllt nur Lücken:
    Hat ein Titel am Server schon andere Sterne, etwa vom Handy, bleiben sie. Liest die Dateien nur."""

    class _Stop(Exception):
        pass

    SKIP = object()

    def __init__(self, client, root, on_progress=lambda: None, waits=UPLOAD_WAITS, list_waits=LIST_WAITS):
        self.client, self.root, self.on_progress, self.waits, self.list_waits = client, root, on_progress, waits, list_waits
        self.lister = client.with_timeout(max(client.timeout, LIST_TIMEOUT))
        self.cancelled = False
        self.waiting = False   # Server hat gerade nicht geantwortet, gleich neuer Versuch
        self.checked = self.sent = self.same = self.kept = self.unknown = self.refused = self.failed = 0
        self.skipped = []      # Titel, die auch die Suche nicht geliefert hat
        self.missing = {}      # Datei -> Sterne, die nur der Server hat, etwa vom Handy
        self.searching = False # gerade Titel einzeln suchen

    def run(self):
        try:
            self._folder(self.root, self._ask(self.client.top_folders), [])
        except self._Stop:
            pass

    def _ask(self, call, *args, waits=None):
        """Bei 50.000 Aufrufen hängt der Server sicher einmal, etwa während er einliest:
        dann kurz warten und noch einmal, statt alles abzubrechen."""
        for wait in (*(self.waits if waits is None else waits), None):
            try:
                return call(*args)
            except GonicError as exc:
                if exc.kind != "offline" or wait is None:
                    raise
            self.waiting = True
            self.on_progress()
            end = time.monotonic() + wait
            while time.monotonic() < end:
                if self.cancelled:
                    raise self._Stop
                time.sleep(0.2)
            self.waiting = False

    def _or_skip(self, call, *args, waits=None):
        """Wie `_ask`; scheitert nur dieser eine Aufruf, der Server antwortet aber sonst: SKIP (überspringen)."""
        try:
            return self._ask(call, *args, waits=waits)
        except GonicError as exc:
            if exc.kind != "offline":
                raise
        self._ask(self.client.ping)  # ist der Server ganz weg, endet das Übertragen hier
        return self.SKIP

    def _folder(self, path, folders, songs):
        try:
            with os.scandir(path) as found:
                entries = sorted(found, key=lambda e: e.name)
        except OSError:
            return
        for entry in entries:
            if self.cancelled:
                return
            if entry.is_dir(follow_symlinks=False):
                if not entry.name.startswith("."):  # z. B. .stversions von Syncthing
                    folder = pick(folders, entry.name)
                    if folder is None:
                        self._folder(entry.path, [], [])
                        continue
                    found = self._or_skip(self.lister.rated_directory, folder, waits=self.list_waits)
                    if found is self.SKIP:
                        self._by_search(entry.path)
                    else:
                        self._folder(entry.path, *found)
            elif taglib.is_audio_file(entry.path):
                self._song(entry, songs)
                self.checked += 1
                self.on_progress()

    def _by_search(self, path):
        """Ordner, dessen Liste der Server nicht rechtzeitig liefert (bei fast 900 Titeln passiert das):
        jeden Titel mit Sternen einzeln über die Suche finden, am Pfad erkannt."""
        self.searching = True
        for here, dirs, files in os.walk(path):
            dirs[:] = sorted(d for d in dirs if not d.startswith("."))
            for name in sorted(files):
                full = os.path.join(here, name)
                if self.cancelled:
                    return
                if not taglib.is_audio_file(full):
                    continue
                stars = taglib.read_rating(full)
                if stars:
                    parts = os.path.relpath(full, self.root).split(os.sep)
                    title = taglib.read_metadata(full).get("title") or os.path.splitext(name)[0]
                    found = self._or_skip(self.client.search_songs, title)
                    if found is self.SKIP:
                        self.skipped.append(os.path.relpath(full, self.root))
                    else:
                        self._rate(stars, pick([("/".join(split_path(p)[-len(parts):]), v) for p, v in found],
                                               "/".join(parts)))
                self.checked += 1
                self.on_progress()
        self.searching = False

    def _song(self, entry, songs):
        stars = taglib.read_rating(entry.path)
        found = pick(songs, entry.name)
        if stars:
            self._rate(stars, found)
        elif found and found[1]:
            self.missing[entry.path] = found[1]

    def _rate(self, stars, found):
        song, there = found or (None, 0)
        if song is None:
            self.unknown += 1
        elif there:
            self.same += there == stars
            self.kept += there != stars
        else:
            try:
                if self._or_skip(self.client.set_rating, song, stars) is self.SKIP:
                    self.failed += 1
                else:
                    self.sent += 1
            except GonicError as exc:
                if exc.kind != "server":
                    raise
                self.refused += 1

    def summary(self):
        def titles(n):
            return f"{n:,}".replace(",", ".") + " Titel"
        parts = [f"Sterne von {titles(self.sent)}n übertragen." if self.sent != 1 else "Sterne von 1 Titel übertragen."]
        if self.same:
            parts.append(f"{titles(self.same)}: am Server schon gleich.")
        if self.kept:
            parts.append(f"{titles(self.kept)}: am Server andere Sterne, nicht verändert.")
        if self.unknown:
            parts.append(f"{titles(self.unknown)} mit Sternen kennt der Server nicht.")
        if self.refused:
            parts.append(f"{titles(self.refused)} hat der Server abgelehnt.")
        if self.failed:
            parts.append(f"{titles(self.failed)}: Server hat nicht geantwortet, übersprungen.")
        if self.skipped:
            parts.append(f"{titles(len(self.skipped))}: Server hat nicht geantwortet, übersprungen, "
                         f"etwa {self.skipped[0]}.")
        return " ".join(parts)


# ---------- Lieblingsalben und Playlists ----------

@dataclass
class Album:
    id: str
    name: str
    artist: str
    year: int
    path: str | None       # Ordner auf diesem Rechner; None, wenn es ihn hier nicht gibt


@dataclass
class Artist:
    id: str
    name: str
    path: str | None       # sein Ordner direkt im Musikordner; None, wenn keiner so heißt


@dataclass
class Playlist:
    id: str
    name: str
    count: int
    own: bool              # nur eigene lassen sich ändern
    paths: frozenset = frozenset()  # Dateien auf diesem Rechner (normcase), für Häkchen
    entries: tuple = ()    # ((Titel-ID, Datei oder None), …) in der Reihenfolge der Playlist


@dataclass
class OpenPlaylist:
    id: str
    name: str
    own: bool
    entries: list          # [(Titel-ID, Datei auf diesem Rechner oder None)] in der Reihenfolge der Playlist
    hidden: int            # Einträge, deren Datei der Server selbst nicht mehr findet


class Shelf:
    """Alles hier ruft den Server auf und läuft im Hintergrund (Sync.submit)."""

    def __init__(self, client, library):
        self.client, self.library = client, library
        self._lists = {}   # Playlist-ID -> (Stand, Dateien, Einträge): nur geänderte werden neu gelesen
        self.skip = lambda listed: False  # diese Playlists führt jemand anders (DJ-Tags fürs Handy)
        self.watch = lambda listed: False  # davon beim Umbenennen trotzdem zu retten („Neu bewerten“)
        self._paths = {}   # Album-ID -> Pfad am Server; ändert sich nicht, einmal fragen genügt

    def hearts(self, folders):
        """(Lieblingsalben, Lieblingskünstler) mit einer Anfrage. `folders`: Künstler-ID -> Ordner, für
        Künstler, die in den Tags anders heißen als ihr Ordner."""
        found = self.client.starred()
        return self.albums(found.get("album") or []), self._artists(found.get("artist") or [], folders)

    def _artists(self, found, folders):
        try:
            here = [(n, n) for n in os.listdir(self.library.root)] if found else []
        except OSError:
            here = []
        out = []
        for a in found:
            path = folders.get(a["id"])
            name = pick(here, a.get("name") or "")
            if not (path and os.path.isdir(path)):
                path = os.path.join(self.library.root, name) if name else None
            out.append(Artist(a["id"], a.get("name") or "?", path if path and os.path.isdir(path) else None))
        return out

    def star_artist(self, names, on):
        """`names`: mögliche Namen (Ordner, Tag), der erste bekannte zählt. Gibt die ID zurück."""
        known = self.client.artists()
        found = next((i for i in (pick(known, n) for n in names if n) if i is not None), None)
        if found is None:
            raise GonicError("server", f"Der Server kennt keinen Künstler „{names[0]}“. Er führt Künstler nach dem "
                                       "Album-Interpreten in den Tags.")
        self.client.star_artist(found, on)
        return found

    def star_folders(self, paths, on):
        """Album aus einem oder mehreren Ordnern (CD1, CD2 …)."""
        albums = []
        for path in paths:
            albums = self.star(path, on)
        return albums

    def albums(self, found=None):
        """Lieblingsalben, zuletzt gewähltes zuerst."""
        out = []
        for a in self.client.starred_albums() if found is None else found:
            path = self._paths.get(a["id"])
            if not path:
                try:
                    path = self._paths[a["id"]] = self.client.album_path(a["id"])
                except GonicError as exc:
                    if exc.kind != "server":
                        raise
                    continue
            out.append(Album(a["id"], a.get("name") or path.rsplit("/", 1)[-1],
                             a.get("displayArtist") or a.get("artist") or "", a.get("year") or 0,
                             local_path(self.library.root, path, os.path.isdir) if path else None))
        return out

    def recent(self, count=15):
        """Ordner der zuletzt gehörten Alben, soweit sie auf diesem Rechner liegen."""
        out = []
        for album in self.client.recent_albums(count):
            if not self._paths.get(album):
                try:
                    self._paths[album] = self.client.album_path(album)
                except GonicError as exc:
                    if exc.kind != "server":
                        raise
                    continue
            path = self._paths[album] and local_path(self.library.root, self._paths[album], os.path.isdir)
            if path:
                out.append(path)
        return out

    def star(self, path, on):
        album = self._find(self.library.album_id, path)
        if album is None:
            raise GonicError("server", "Der Server kennt diesen Ordner nicht als Album. Er muss dort liegen, "
                                       "eingelesen sein und selbst Titel enthalten.")
        self.client.star(album, on)
        return self.albums()

    def unstar_id(self, album_id):
        self.client.star(album_id, False)
        return self.albums()

    def _read(self, wanted):
        return [Playlist(p["id"], p.get("name") or "Playlist", p.get("songCount") or 0,
                         (p.get("owner") or self.client.user).casefold() == self.client.user.casefold(),
                         *self._files(p))
                for p in self.client.playlists() if wanted(p)]

    def repair(self, follow, hearts):
        """Umbenannte Dateien wieder in ihre Listen eintragen; `hearts`: die Lieblingsalben. Anzahl (Titel, Alben)."""
        for key, paths in follow.lists.items():
            # liest der Server die Musik neu ein, gilt ihm die Playlist nicht als geändert: selbst neu nachsehen
            if key in self._lists and not all(map(os.path.isfile, paths)):
                del self._lists[key]
        titles = follow.repair(self.client, self.library, self._read(lambda p: self.watch(p) or not self.skip(p)))
        return titles, follow.repair_hearts(self.client, self.library, [a.path for a in hearts if a.path])

    def playlists(self):
        found = self._read(lambda p: not self.skip(p))
        return sorted(found, key=lambda p: (p.name.casefold(), p.id))

    def _files(self, listed):
        key, state = listed["id"], (listed.get("changed"), listed.get("songCount"))
        if key not in self._lists or self._lists[key][0] != state:
            try:
                entries = self.client.playlist(key).get("entry") or []
            except GonicError as exc:
                if exc.kind != "server":
                    raise
                return frozenset(), ()
            entries = tuple((e["id"], local_path(self.library.root, e.get("path"))) for e in entries)
            self._lists[key] = state, frozenset(os.path.normcase(p) for _id, p in entries if p), entries
        return self._lists[key][1:]

    def drop(self, playlist_id, paths):
        """Dateien aus einer Playlist nehmen, egal an welcher Stelle sie stehen."""
        opened, gone = self.open(playlist_id), {os.path.normcase(p) for p in paths}
        rows = [i for i, (_id, path) in enumerate(opened.entries) if path and os.path.normcase(path) in gone]
        if rows:
            self.remove(opened, rows)
        return len(rows)

    def open(self, playlist_id):
        stored = next((p for p in self.playlists() if p.id == playlist_id), None)
        if stored is None:
            raise GonicError("server", "Diese Playlist gibt es am Server nicht mehr.")
        entries = [(e["id"], local_path(self.library.root, e.get("path")))
                   for e in self.client.playlist(playlist_id).get("entry") or []]
        return OpenPlaylist(stored.id, stored.name, stored.own, entries, max(0, stored.count - len(entries)))

    def add(self, playlist_id, paths):
        """Titel hinten anfügen. Ergebnis: (angefügt, schon enthalten, dem Server unbekannt)."""
        there = {e["id"] for e in self.client.playlist(playlist_id).get("entry") or []}

        def send(ids):
            new = [i for i in ids if i not in there]
            if new:
                self.client.update_playlist(playlist_id, songIdToAdd=new)
                self._lists.pop(playlist_id, None)
            return len(new), len(ids) - len(new)
        return self._with_songs(paths, send)

    def create(self, name, paths):
        """Neue Playlist. Ergebnis wie bei `add`."""
        if any(p.name.casefold() == name.casefold() for p in self.playlists()):
            raise GonicError("server", f"Eine Playlist „{name}“ gibt es schon.")

        def send(ids):
            if paths and not ids:
                raise GonicError("server", "Der Server kennt keinen dieser Titel. Die Playlist wurde nicht angelegt.")
            self.client.create_playlist(name, ids)
            return len(ids), 0
        return self._with_songs(paths, send)

    def put(self, playlist_id, name, paths, stored=None):
        """Ganze Playlist in dieser Reihenfolge schreiben (neu, wenn es sie nicht oder nicht mehr gibt).
        Ergebnis: (Playlist-ID, Titel-IDs, dem Server unbekannt), oder None, wenn darin nicht mehr `stored` steht:
        dann hat sie jemand anders geändert, und der Nutzer entscheidet."""
        lists = self.playlists()
        there = next((p for p in lists if p.id == playlist_id and p.own), None)
        if any(p.name.casefold() == name.casefold() and p is not there for p in lists):
            raise GonicError("server", f"Eine Playlist „{name}“ gibt es schon. Gib dem Mix einen anderen Namen.")
        if there and stored is not None:
            opened = self.open(there.id)
            if opened.hidden or [i for i, _path in opened.entries] != list(stored):
                return None

        def send(ids):
            if not ids:
                raise GonicError("server", "Der Server kennt keinen dieser Titel. Die Playlist wurde nicht gespeichert.")
            made = self.client.create_playlist(name, ids, there.id if there else None)
            self._lists.pop(made.get("id"), None)
            return made.get("id") or "", ids
        return self._with_songs(paths, send)

    def remove(self, opened, rows):
        """Einträge (Stellen in `opened.entries`) entfernen. Der Server kennt nur Nummern: hat sich die Playlist
        inzwischen geändert oder zählt er Einträge mit, die er nicht mehr anzeigt, träfe es die falschen Titel."""
        now = self.open(opened.id)
        if now.hidden:
            raise GonicError("server", "In dieser Playlist stehen Titel, die der Server nicht mehr findet. "
                                       "Entfernen würde deshalb die falschen treffen.")
        if [i for i, _ in now.entries] != [i for i, _ in opened.entries]:
            raise GonicError("server", "Die Playlist wurde inzwischen woanders geändert. Sie ist jetzt neu geladen, "
                                       "bitte noch einmal versuchen.")
        self.client.update_playlist(opened.id, songIndexToRemove=sorted(rows))
        self._lists.pop(opened.id, None)

    def _with_songs(self, paths, send):
        """`send(Titel-IDs)`. Fehlt ein Titel oder lehnt der Server ab, einmal mit frisch gelesenen Ordnern:
        Musik kann inzwischen neu eingelesen worden sein."""
        paths = list(dict.fromkeys(paths))
        for last in (False, True):
            found = [self.library.song_id(p) for p in paths]
            if None not in found or last:
                try:
                    return *send(list(dict.fromkeys(i for i in found if i is not None))), found.count(None)
                except GonicError as exc:
                    if last or exc.kind != "server":
                        raise
            self.library.forget()

    def _find(self, lookup, path):
        """Frisch eingelesene Musik steht vielleicht noch nicht im Speicher: einmal neu nachsehen."""
        found = lookup(path)
        if found is None:
            self.library.forget()
            found = lookup(path)
        return found


# ---------- Melden und Angebot ----------

@dataclass
class Report:
    path: str
    position: float
    queue: list            # Pfade rund um den laufenden Titel, er selbst inklusive
    playing: bool
    at: float = field(default_factory=time.time)


@dataclass
class Offer:
    title: str
    artist: str
    position: float        # Sekunden
    client: str
    changed: float         # Uhr des Servers
    key: list              # zum Wiedererkennen nach dem Wegklicken: [Gerät, Titel-ID]
    paths: list
    index: int

    @property
    def device(self):
        if self.client == "SePlayer-Handy":
            return "vom Handy"
        if self.client.startswith("SePlayer-"):
            return "von " + self.client[len("SePlayer-"):]
        if any(p in self.client.casefold() for p in PHONE_CLIENTS):
            return "vom Handy"
        return f"von {self.client}" if self.client else "von einem anderen Gerät"


def _timestamp(text):
    try:
        moment = datetime.fromisoformat(text)
    except (TypeError, ValueError):
        return 0.0
    return (moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)).timestamp()


class Listens:
    """Meldet Gehörtes und „läuft gerade“ in einem eigenen Thread mit eigener Verbindung. gonic antwortet erst, wenn
    ListenBrainz geantwortet hat; ist das langsam, dürfen Weiterhören, Herzen und Sterne nicht darauf warten.

    Klemmt es, wird nur alle paar Minuten EIN Titel versucht: gonic zählt jeden Versuch als gehört, auch wenn
    ListenBrainz ihn nicht annimmt."""

    def __init__(self, client, root, waiting, save, where=lambda path: path):
        self._where = where      # findet umbenannte Dateien wieder
        self.client = client.with_timeout(LISTEN_TIMEOUT)
        self.library = Library(self.client, root)
        self.waiting = waiting   # [Datei, Beginn, abgelehnt, frühestens wieder]
        self.sent, self.problem = 0, ""
        self._gone = set()       # wartende Dateien, die es unter diesem Namen nicht mehr gibt
        self._save = save
        self._now = None         # (Datei, Zeitpunkt) des laufenden Titels
        self._fails, self._pause = 0, 0.0  # Fehlschläge hintereinander; bis dahin Ruhe
        self._stopping = False
        self._cond = threading.Condition()
        self._thread = threading.Thread(target=self._run, name="gehört", daemon=True)

    def start(self):
        """Erst, wenn der Besitzer fertig aufgebaut ist: Der Thread ruft gleich dessen `save` auf."""
        self._thread.start()

    def add(self, path, at):
        with self._cond:
            self.waiting.append([path, at, 0, 0])
            self._cond.notify()

    def playing(self, path):
        with self._cond:
            if time.time() >= self._pause:
                self._now = (path, time.time())
                self._cond.notify()

    def stop(self):
        with self._cond:
            self._stopping = True
            self._cond.notify()

    def status(self):
        lines = [f"Seit dem Start als gehört gemeldet: {self.sent}."] if self.sent else []
        gone = sum((self._where(x[0]) or x[0]) in self._gone for x in list(self.waiting))
        if len(self.waiting) > gone:
            lines.append(f"Gehörte Titel, die noch gemeldet werden: {len(self.waiting) - gone}.")
        if gone:
            lines.append(f"Nicht mehr zu melden, weil die Datei inzwischen anders heißt oder fehlt: {gone}.")
        if self.problem:
            lines.append(f"{self.problem} Nächster Versuch um {time.strftime('%H:%M', time.localtime(self._pause))} Uhr.")
        return "\n".join(lines)

    # --- Hintergrund ---
    def _next(self):
        """(laufender Titel, gehörter Titel, Sekunden bis zum nächsten): was jetzt dran ist."""
        now = time.time()
        if now < self._pause:
            return None, None, self._pause - now
        first = min(self.waiting, key=lambda x: x[3], default=None)
        if first and first[3] > now:
            return self._now, None, first[3] - now
        return self._now, first, None

    def _run(self):
        while True:
            with self._cond:
                while True:
                    if self._stopping:
                        return
                    current, entry, wait = self._next()
                    if current or entry:
                        break
                    self._cond.wait(wait)
                self._now = None
            try:
                if current and time.time() - current[1] < NOW_KEEP:
                    self._call(current[0], current[1], False)
                elif entry:
                    self._send(entry)
            except GonicError as exc:
                self._failed(str(exc))
            except Exception as exc:  # unerwartete Antwort
                self._failed(f"Unerwartete Antwort vom Server ({exc}).")
            with self._cond:
                if self._stopping:
                    return
            try:
                self._save()
            except Exception:  # sonst wäre der Thread zu Ende und bis zum Neustart würde nichts mehr gemeldet
                errorlog.write(traceback.format_exc())

    def moved(self, paths):
        """Dateien wurden umbenannt: {alt: neu}."""
        new = {os.path.normcase(a): b for a, b in paths.items()}
        with self._cond:
            for entry in self.waiting:
                entry[0] = new.get(os.path.normcase(entry[0]), entry[0])

    def _call(self, path, at, heard):
        """False: der Server kennt den Titel nicht. GonicError „refused“: genau dieser Titel wird abgelehnt."""
        path = self._where(path) or path
        there = os.path.isfile(path)
        (self._gone.discard if there else self._gone.add)(path)
        song = self.library.song_id(path) if there else None
        if song is None:
            return False
        started = time.monotonic()
        try:
            self.client.scrobble(song, at, heard)
        except GonicError as exc:
            text = str(exc)
            if exc.kind == "offline" and time.monotonic() - started > 8:
                raise GonicError("offline", "ListenBrainz antwortet gerade nicht.") from exc
            if exc.kind != "server":
                raise
            if "unauthorized" in text:
                raise GonicError("server", "ListenBrainz nimmt den Token nicht an. Trage ihn auf der Webseite von "
                                           "gonic neu ein.") from exc
            if "submitting" in text and not re.search(r"400: 4(?!29)\d\d", text):
                raise GonicError("server", "gonic erreicht ListenBrainz gerade nicht.") from exc
            self.library.forget()  # vielleicht gilt nur die ID nicht mehr
            raise GonicError("refused", text) from exc
        self._fails, self.problem = 0, ""
        return True

    def _send(self, entry):
        try:
            done = self._call(entry[0], entry[1], True)
            self.sent += done
            if not done:  # noch nicht eingelesen
                done = time.time() - entry[1] > LISTEN_KEEP
                entry[3] = time.time() + LISTEN_WAIT
        except GonicError as exc:
            if exc.kind != "refused":
                entry[3] = time.time()  # beim nächsten Mal ist ein anderer Titel dran
                raise
            entry[2] += 1
            entry[3] = time.time() + LISTEN_WAIT * entry[2]
            done = entry[2] >= LISTEN_TRIES
        if done:
            with self._cond:
                self.waiting.remove(entry)

    def _failed(self, problem):
        self._fails += 1
        self.problem = problem
        self._pause = time.time() + min(LISTEN_WAIT * 2 ** (self._fails - 1), LISTEN_PAUSE_MAX)


class Sync:
    """Ein Hintergrund-Thread; gemeldet wird immer nur der neueste Stand. `on_offer(Offer | None)` kommt aus ihm.

    armed: Eigene Meldungen sind erlaubt. Nach dem Start erst, wenn feststeht, dass kein neuerer Stand eines
    anderen Geräts wartet, oder wenn der Nutzer selbst etwas abspielt — sonst ginge dessen Stelle verloren."""

    def __init__(self, cfg, on_offer, client=None):
        self.client = client or Client(cfg["url"], cfg["user"], cfg["salt"], cfg["token"])
        self.library = Library(self.client, cfg["music_dir"])
        self.shelf = Shelf(self.client.with_timeout(max(self.client.timeout, SHELF_TIMEOUT)), self.library)
        self.follow = Follow()
        self.on_offer = on_offer
        self.armed = False
        self.last_error = None
        self.note = ""         # was zuletzt gemeldet oder warum nichts gemeldet wurde
        self._cfg = cfg
        # Lesezeichen früherer Versionen (bis test10): Tempus machte aus jedem eine Karte, die nie mehr verschwand
        self._own = [x for x in cfg.get("own_bookmarks") or [] if isinstance(x, str)]
        self._last_own = float(cfg.get("last_own") or 0)  # zuletzt hier gespielt (Uhr des Servers)
        self._dismissed = cfg.get("dismissed")
        self._cond = threading.Condition()
        self._report = self._finished = None
        self._check = self._stopping = False
        # Datei -> Sterne, die der Server noch nicht hat (nicht erreichbar oder Titel noch nicht eingelesen)
        self._ratings = {p: s for p, s in (cfg.get("ratings") or {}).items() if relative_parts(p, cfg["music_dir"])}
        self._rate = bool(self._ratings)
        # Gehörtes, das der Server noch nicht hat: [Datei, Beginn, Versuche, frühestens wieder]
        self._saving = threading.Lock()
        self.listens = Listens(self.client, cfg["music_dir"], [
            [*x[:3], 0] for x in cfg.get("listens") or [] if isinstance(x, list) and len(x) == 4], self._save,
            self.follow.where)
        self._jobs = deque()   # (Aufgabe, Rückmeldung, ändert etwas?)
        self._in_job = False
        self._actions = 0      # zählt, wann der Nutzer zuletzt selbst etwas abgespielt hat
        self._done = None      # zuletzt erfolgreich gemeldet
        self._sent = []        # Titel-IDs der zuletzt gemeldeten Warteschlange
        self._thread = threading.Thread(target=self._run, name="gonic", daemon=True)
        self._thread.start()
        self.listens.start()

    # --- aus der Oberfläche, kehrt sofort zurück ---
    def user_played(self):
        with self._cond:
            self.armed = True
            self._actions += 1

    def report(self, path, position, queue, playing, just_paused=False):
        with self._cond:
            if not self.armed:
                return
            if playing or just_paused:
                self._last_own = self.client.now()
            self._report, self._finished = Report(path, max(0.0, position), queue, playing), None
            self._cond.notify()

    def finished(self, path):
        """Letzter Titel lief zu Ende: das Handy soll ihn nicht mehr zum Weiterhören anbieten."""
        with self._cond:
            if self.armed:
                self._last_own = self.client.now()
                self._report, self._finished = None, path
                self._cond.notify()

    def rate(self, path, stars):
        """Neue Bewertung (0 = entfernt) melden; klappt es nicht gleich, wird sie gemerkt und nachgeholt."""
        with self._cond:
            if relative_parts(path, self.library.root):
                self._ratings[path], self._rate = stars, True
                self._cond.notify()

    def moved(self, paths):
        """Dateien wurden umbenannt: {alt: neu}. Playlists und Herzen kommen nach, wenn der Server neu eingelesen hat."""
        self.follow.moved(paths)
        self.listens.moved(paths)
        with self._cond:
            for old, new in paths.items():
                if old in self._ratings:
                    self._ratings[new] = self._ratings.pop(old)

    def retry_ratings(self):
        with self._cond:
            if self._ratings:
                self._rate = True
                self._cond.notify()

    def listened(self, path, at):
        """Ein Titel wurde gehört (Beginn als Uhrzeit); ohne Verbindung wird er gemerkt und nachgemeldet."""
        if relative_parts(path, self.library.root):
            self.listens.add(path, at)

    def playing(self, path):
        """„Läuft gerade“ melden; klappt es nicht, ist es gleich veraltet und wird nicht nachgeholt."""
        if relative_parts(path, self.library.root):
            self.listens.playing(path)

    def submit(self, work, done, changes=False):
        """`work()` im Hintergrund ausführen, danach dort `done(Ergebnis, Fehler)`. Was am Server etwas ändert,
        wird auch beim Beenden noch erledigt."""
        with self._cond:
            self._jobs.append((work, done, changes))
            self._cond.notify()

    def check(self):
        with self._cond:
            self._check = True
            self._cond.notify()

    def dismiss(self, offer, playing):
        with self._cond:
            self._dismissed = [*offer.key, offer.changed]
            if playing:
                self.armed = True
        self._save()

    def stop(self, timeout=2.0):
        """Letzten Stand noch melden, aber höchstens `timeout` Sekunden darauf warten."""
        self.listens.stop()
        with self._cond:
            self._stopping = True
            # eine laufende Änderung (Playlist) darf noch nachsehen, sonst fehlten ihr still Titel
            self.library.cached_only = not self._in_job
            self.client.timeout = self.shelf.client.timeout = min(self.client.timeout, timeout * 0.7)
            self._cond.notify()
        self._thread.join(timeout if self.last_error is None else timeout / 2)
        self._save()

    # --- Hintergrund ---
    def _run(self):
        while True:
            with self._cond:
                while not (self._report or self._finished or self._check or self._stopping or self._jobs
                           or self._rate):
                    self._cond.wait()
                jobs = [j for j in self._jobs if j[2] or not self._stopping]
                self._jobs.clear()
                self._in_job = bool(jobs)
                if jobs:
                    self.library.cached_only = False
                report, self._report = self._report, None
                ended, self._finished = self._finished, None
                check, self._check = self._check, False
                rate, self._rate = self._rate, False
            for work, done, _changes in jobs:
                self._do(work, done)
            with self._cond:
                self._in_job = False
                self.library.cached_only = self._stopping
                if self._stopping and not (report or ended or rate or self._jobs):
                    return
            try:
                if ended and self._sent:
                    self.client.save_queue(self._sent, None, 0)
                    self._sent, self._done = [], None
                if check and not self._stopping:
                    self._look_for_offer()
                if report:
                    self._send(report)
                if rate:
                    self._send_ratings()
                if self._own and not self._stopping:
                    self._remove_bookmarks()
                self.last_error = None
            except GonicError as exc:  # beim nächsten Melden wieder
                self.last_error = exc
            except Exception as exc:  # unerwartete Antwort: der Player läuft weiter
                self.last_error = GonicError("server", str(exc))

    def status(self):
        """Ein Satz für die Einstellungen: klappt der Abgleich?"""
        if self.last_error is not None:
            text = f"Letzter Versuch fehlgeschlagen: {self.last_error}"
        else:
            text = self.note or "Eingeschaltet. Gemeldet wird, sobald du hier einen Titel abspielst."
        return f"{text}\n{self.listens.status()}".strip()

    @staticmethod
    def _do(work, done):
        try:
            result, error = work(), None
        except GonicError as exc:
            result, error = None, exc
        except Exception as exc:  # unerwartete Antwort
            result, error = None, GonicError("server", f"Unerwartete Antwort vom Server ({exc}).")
        done(result, error)

    def needs_check(self):
        """Beim Start war der Server weg und der Nutzer hat noch nichts selbst abgespielt."""
        return not self.armed and self.last_error is not None

    def _newer_elsewhere(self, queue):
        return (bool(queue.get("entry")) and queue.get("changedBy") != self.client.name
                and _timestamp(queue.get("changed")) > self._last_own + 1)

    def _look_for_offer(self):
        with self._cond:
            actions = self._actions
        queue = self.client.play_queue()
        offer = self._make_offer(queue) if self._newer_elsewhere(queue) else None
        with self._cond:
            if actions != self._actions:
                return  # inzwischen spielt der Nutzer selbst etwas
            self.armed = offer is None
        self.on_offer(offer)

    def _make_offer(self, queue):
        entries, current = queue["entry"], queue.get("current")
        at = next((i for i, e in enumerate(entries) if e.get("id") == current), None)
        if at is None:
            return None
        entry, key = entries[at], [queue.get("changedBy") or "", current]
        root = self.library.root
        here = local_path(root, entry.get("path"))
        changed = _timestamp(queue.get("changed"))
        old = self._dismissed or ["", "", 0]
        if not here or (old[:2] == key and changed - old[2] < DISMISS_SECONDS):
            return None
        start = max(0, at - QUEUE_BEFORE)
        paths, index = [], 0
        for i, e in enumerate(entries[start:start + MAX_ACCEPT], start):
            path = here if i == at else local_path(root, e.get("path"))
            if path:
                if i == at:
                    index = len(paths)
                paths.append(path)
        return Offer(entry.get("title") or os.path.basename(here), entry.get("artist") or "",
                     (queue.get("position") or 0) / 1000.0, key[0], changed, key, paths, index)

    def _send(self, report):
        state = (report.path, int(report.position))
        if state == self._done:
            return
        if not report.playing:  # pausiert kann inzwischen ein anderes Gerät weitergespielt haben
            queue = self.client.play_queue()
            if self._newer_elsewhere(queue):
                return
        song = self.library.song_id(report.path)
        if song is None:
            self.note = f"Nicht gemeldet, der Server kennt diese Datei nicht: {os.path.basename(report.path)}"
            return
        ids, current_at = [], None
        for path in report.queue:
            found = song if path == report.path else self.library.song_id(path)
            if found:
                ids.append(found)
                current_at = current_at if path != report.path else len(ids) - 1
        ids = ids if current_at is not None else [song]
        self.client.save_queue(ids, song, report.position)
        self._sent, self._done = ids, state
        self.note = f"Zuletzt gemeldet um {time.strftime('%H:%M')} Uhr: {os.path.basename(report.path)}"
        self._save()

    def _send_ratings(self):
        with self._cond:
            waiting = dict(self._ratings)
        self._save()  # übersteht auch einen Absturz
        try:
            for path, stars in waiting.items():
                with self._cond:  # Hunderte Sterne auf einmal: Herzen, Playlists und Gemeldetes gehen vor
                    if (self._jobs or self._report or self._check) and not self._stopping:
                        self._rate = True
                        return
                if os.path.isfile(path):
                    song = self.library.song_id(path)
                    if song is None:
                        continue  # noch nicht eingelesen: später wieder
                    try:
                        self.client.set_rating(song, stars)
                    except GonicError as exc:
                        if exc.kind != "server":
                            raise
                        self.library.forget()  # die ID gilt nicht mehr: beim nächsten Mal neu nachsehen
                        continue
                with self._cond:
                    if self._ratings.get(path) == stars:  # sonst inzwischen neu bewertet
                        del self._ratings[path]
        finally:
            self._save()

    def _remove_bookmarks(self):
        existing = self.client.bookmarks()
        for song in list(self._own):
            if existing.get(song) == self.client.name:  # inzwischen von woanders gesetzt? Dann ist es nicht unseres
                self.client.delete_bookmark(song)
            self._own.remove(song)
        self._save()

    def _save(self):
        with self._saving:  # auch der Thread von Listens speichert
            self._cfg.update(own_bookmarks=list(self._own), last_own=self._last_own, dismissed=self._dismissed,
                             ratings=dict(self._ratings), listens=[list(x) for x in list(self.listens.waiting)])
            save_config(self._cfg)
