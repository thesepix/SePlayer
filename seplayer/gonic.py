"""Weiterhören über einen gonic-Server (Subsonic-API) — ohne GUI-Abhängigkeit, nur Standardbibliothek.

Client   Aufrufe mit Salt+Token, klare Fehlerarten
Library  lokale Datei <-> Titel am Server, immer über den Pfad relativ zum Musikordner
Sync     Hintergrund-Thread: meldet die Wiedergabe (Lesezeichen + Play-Queue) und sucht den Stand anderer Geräte

Regeln: nie raten (kein eindeutiger Treffer = überspringen), fremde Lesezeichen nie löschen, Server weg = still weiter.
"""
import hashlib
import json
import os
import re
import secrets
import socket
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

from . import state as statelib

CONFIG_FILE = "gonic.json"
API_VERSION = "1.15.0"
TIMEOUT = 4.0
QUEUE_BEFORE, QUEUE_AFTER = 50, 149   # + laufender Titel = höchstens 200 gemeldete Titel
MAX_ACCEPT = 500                      # so viele Titel übernimmt „Weiterhören“ höchstens
CACHE_SECONDS = 600                   # danach Ordner am Server neu nachsehen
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

    def directory(self, folder_id):
        """(Unterordner, Titel) als Listen von (Name, ID)."""
        children = (self.call("getMusicDirectory", id=folder_id).get("directory") or {}).get("child") or []
        folders = [(c.get("title") or "", c["id"]) for c in children if c.get("isDir")]
        songs = [(split_path(c["path"])[-1], c["id"]) for c in children if not c.get("isDir") and c.get("path")]
        return folders, songs

    def bookmarks(self):
        """{Titel-ID: Kommentar}"""
        found = (self.call("getBookmarks").get("bookmarks") or {}).get("bookmark") or []
        return {b["entry"]["id"]: b.get("comment") or "" for b in found if b.get("entry")}

    def create_bookmark(self, song_id, seconds, comment):
        self.call("createBookmark", id=song_id, position=int(seconds * 1000), comment=comment)

    def delete_bookmark(self, song_id):
        self.call("deleteBookmark", id=song_id)

    def save_queue(self, song_ids, current, seconds):
        self.call("savePlayQueue", id=song_ids, current=current, position=int(seconds * 1000))

    def play_queue(self):
        return self.call("getPlayQueue").get("playQueue") or {}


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


def local_path(root, server_path):
    """Lokale Datei zum Pfad vom Server; None, wenn es sie nicht gibt. Verlässt nie den Musikordner."""
    parts = split_path(server_path or "")
    if any(p in ("", ".", "..") or (os.name == "nt" and any(c in p for c in ':\\')) for p in parts):
        return None
    direct = os.path.join(root, *parts)
    if os.path.isfile(direct):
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
    return here if os.path.isfile(here) else None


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
        folder = pick(self._top_folders(), parts[0])
        for name in parts[1:-1]:
            if folder is None:
                return None
            folder = pick(self._directory(folder)[0], name)
        return pick(self._directory(folder)[1], parts[-1]) if folder is not None else None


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


class Sync:
    """Ein Hintergrund-Thread; gemeldet wird immer nur der neueste Stand. `on_offer(Offer | None)` kommt aus ihm.

    armed: Eigene Meldungen sind erlaubt. Nach dem Start erst, wenn feststeht, dass kein neuerer Stand eines
    anderen Geräts wartet, oder wenn der Nutzer selbst etwas abspielt — sonst ginge dessen Stelle verloren."""

    def __init__(self, cfg, on_offer, client=None):
        self.client = client or Client(cfg["url"], cfg["user"], cfg["salt"], cfg["token"])
        self.library = Library(self.client, cfg["music_dir"])
        self.on_offer = on_offer
        self.armed = False
        self.last_error = None
        self.note = ""         # was zuletzt gemeldet oder warum nichts gemeldet wurde
        self._cfg = cfg
        self._own = [x for x in cfg.get("own_bookmarks") or [] if isinstance(x, str)]
        self._last_own = float(cfg.get("last_own") or 0)  # zuletzt hier gespielt (Uhr des Servers)
        self._dismissed = cfg.get("dismissed")
        self._cond = threading.Condition()
        self._report = self._finished = None
        self._check = self._stopping = False
        self._actions = 0      # zählt, wann der Nutzer zuletzt selbst etwas abgespielt hat
        self._done = None      # zuletzt erfolgreich gemeldet
        self._current = None   # (Pfad, Titel-ID, Kommentar) des laufenden Titels
        self._thread = threading.Thread(target=self._run, name="gonic", daemon=True)
        self._thread.start()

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
        """Letzter Titel lief zu Ende: sein Lesezeichen wird nicht mehr gebraucht."""
        with self._cond:
            if self.armed:
                self._last_own = self.client.now()
                self._report, self._finished = None, path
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
        with self._cond:
            self._stopping = self.library.cached_only = True
            self.client.timeout = min(self.client.timeout, timeout * 0.7)
            self._cond.notify()
        self._thread.join(timeout if self.last_error is None else timeout / 2)
        self._save()

    # --- Hintergrund ---
    def _run(self):
        while True:
            with self._cond:
                while not (self._report or self._finished or self._check or self._stopping):
                    self._cond.wait()
                report, self._report = self._report, None
                ended, self._finished = self._finished, None
                check, self._check = self._check, False
                if self._stopping and not (report or ended):
                    return
            try:
                if ended:
                    self._remove_bookmarks(keep=None)
                if check and not self._stopping:
                    self._look_for_offer()
                if report:
                    self._send(report)
                self.last_error = None
            except GonicError as exc:  # beim nächsten Melden wieder
                self.last_error = exc
            except Exception as exc:  # unerwartete Antwort: der Player läuft weiter
                self.last_error = GonicError("server", str(exc))

    def status(self):
        """Ein Satz für die Einstellungen: klappt der Abgleich?"""
        if self.last_error is not None:
            return f"Letzter Versuch fehlgeschlagen: {self.last_error}"
        return self.note or "Eingeschaltet. Gemeldet wird, sobald du hier einen Titel abspielst."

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
        if not self._current or self._current[0] != report.path:
            song = self.library.song_id(report.path)
            if song is None:
                self.note = f"Nicht gemeldet, der Server kennt diese Datei nicht: {os.path.basename(report.path)}"
                return
            existing = self.client.bookmarks()
            mine = existing.get(song, self.client.name) == self.client.name
            # ein fremdes Lesezeichen am selben Titel rückt mit, behält seinen Kommentar und wird nie gelöscht
            self._current = (report.path, song, self.client.name if mine else existing[song])
            if mine and song not in self._own:
                self._own.append(song)
                self._save()
        _path, song, comment = self._current
        self.client.create_bookmark(song, report.position, comment)
        ids, current_at = [], None
        for path in report.queue:
            found = song if path == report.path else self.library.song_id(path)
            if found:
                ids.append(found)
                current_at = current_at if path != report.path else len(ids) - 1
        self.client.save_queue(ids if current_at is not None else [song], song, report.position)
        self._done = state
        self.note = f"Zuletzt gemeldet um {time.strftime('%H:%M')} Uhr: {os.path.basename(report.path)}"
        if any(x != song for x in self._own):
            self._remove_bookmarks(keep=song)
        self._save()

    def _remove_bookmarks(self, keep):
        existing = self.client.bookmarks()
        for song in [x for x in self._own if x != keep]:
            if existing.get(song) == self.client.name:  # inzwischen von woanders gesetzt? Dann ist es nicht unseres
                self.client.delete_bookmark(song)
            self._own.remove(song)
        if keep is None:
            self._current = self._done = None
        self._save()

    def _save(self):
        self._cfg.update(own_bookmarks=list(self._own), last_own=self._last_own, dismissed=self._dismissed)
        save_config(self._cfg)
