"""Was wann gehört wurde: eigener Verlauf dieses Rechners, dazu auf Wunsch der von ListenBrainz (alle Geräte). Daraus
kommen die Statistik und „lange nicht gehört“. Ohne Oberfläche."""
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
from dataclasses import dataclass
from datetime import date

from . import state as statelib
from .check import norm
from .missing import AGENT, Busy, Offline

API = "https://api.listenbrainz.org/1/user/"
RECENT = "https://listenbrainz.org/recent/"
FRESH = 900         # Sekunden, die nicht als Verspätung gelten
DB_FILE = "plays.sqlite"
PAGE, PAGES = 1000, 500
SAME = 240          # Sekunden: derselbe Titel so knapp daneben ist dieselbe Wiedergabe, einmal hier und einmal dort gezählt
DAY = 86400
PERIODS = {"week": 7, "month": 30, "year": 365, "all": None}


@dataclass
class Play:
    at: float
    artist: str
    title: str
    album: str = ""
    seconds: float = 0.0
    path: str = ""


@dataclass
class Rank:
    key: tuple
    name: str
    sub: str
    count: int
    seconds: float
    path: str = ""      # irgendeine Datei davon auf diesem Rechner, wenn bekannt


def song_key(artist, title):
    return norm(artist), norm(title)


class Store:
    """Jeder Thread öffnet seinen eigenen."""

    def __init__(self):
        self.db = sqlite3.connect(os.path.join(statelib.config_dir(), DB_FILE), timeout=5)
        self.db.execute("CREATE TABLE IF NOT EXISTS plays (at REAL, artist TEXT, title TEXT, album TEXT, seconds REAL, "
                        "path TEXT, song TEXT, source TEXT)")
        self.db.execute("CREATE INDEX IF NOT EXISTS plays_at ON plays (at)")
        self.db.execute("CREATE TABLE IF NOT EXISTS about (name TEXT PRIMARY KEY, value TEXT)")

    def about(self, name):
        row = self.db.execute("SELECT value FROM about WHERE name=?", (name,)).fetchone()
        return row[0] if row else ""

    def note(self, **values):
        with self.db:
            self._note(values)

    def _note(self, values):
        self.db.executemany("INSERT OR REPLACE INTO about VALUES (?,?)", [(k, str(v)) for k, v in values.items()])

    def add(self, plays, source="", **about):
        """Neue Wiedergaben eintragen, schon bekannte überspringen. `about` wird im selben Schritt gemerkt."""
        with self.db:
            for p in plays:
                song = "|".join(song_key(p.artist, p.title))
                if self.db.execute("SELECT 1 FROM plays WHERE at BETWEEN ? AND ? AND song=?",
                                   (p.at - SAME, p.at + SAME, song)).fetchone():
                    continue
                self.db.execute("INSERT INTO plays VALUES (?,?,?,?,?,?,?,?)",
                                (p.at, p.artist, p.title, p.album, p.seconds, p.path, song, source))
            self._note(about)

    def moved(self, paths):
        """Dateien wurden umbenannt: {alt: neu}."""
        with self.db:
            self.db.executemany("UPDATE plays SET path=? WHERE path=?", [(b, a) for a, b in paths.items() if a != b])

    def drop(self, source):
        with self.db:
            self.db.execute("DELETE FROM plays WHERE source=?", (source,))
            self.db.execute("DELETE FROM about WHERE name LIKE 'lb_%'")

    def plays(self, since=0.0):
        return [Play(*row) for row in self.db.execute(
            "SELECT at, artist, title, album, seconds, path FROM plays WHERE at>=? ORDER BY at", (since,))]

    def newer_here(self, at):
        """So viele hier gezählte Wiedergaben sind neuer."""
        return self.db.execute("SELECT COUNT(*) FROM plays WHERE source='' AND at>?", (at + SAME,)).fetchone()[0]

    def heard(self):
        """{Lied: (zuletzt, wie oft)}"""
        return {tuple(song.split("|", 1)): (last, count) for song, last, count in self.db.execute(
            "SELECT song, MAX(at), COUNT(*) FROM plays GROUP BY song")}

    def close(self):
        self.db.close()


def about_album(tracks, heard, stars=True, today=None):
    """„Titel daraus 57-mal gehört, zuletzt gestern  ·  Ø 4,4 Sterne“; leer, wenn es nichts zu sagen gibt."""
    hits = [heard[k] for k in {song_key(t.get("artist"), t.get("title")) for t in tracks} if k in heard]
    rated = [t["rating"] for t in tracks if t.get("rating")] if stars else []
    parts = []
    if hits:
        day, today = date.fromtimestamp(max(last for last, _n in hits)), today or date.today()
        when = {0: "heute", 1: "gestern"}.get((today - day).days, f"am {day:%d.%m.%Y}")
        parts.append(f"Titel daraus {sum(n for _last, n in hits)}-mal gehört, zuletzt {when}")
    if rated:
        parts.append(f"Ø {sum(rated) / len(rated):.1f} Sterne".replace(".", ","))
    return "  ·  ".join(parts)


def since(period, now=None):
    days = PERIODS[period]
    return (now or time.time()) - days * DAY if days else 0.0


def ranking(plays, what):
    """[Rank], das Meistgehörte zuerst. `what`: artists | albums | songs"""
    groups = {}
    for p in plays:
        if what == "artists":
            key, name, sub = (norm(p.artist),), p.artist, ""
        elif what == "albums":
            key, name, sub = (norm(p.artist), norm(p.album)), p.album, p.artist
        else:
            key, name, sub = song_key(p.artist, p.title), p.title, p.artist
        if not norm(name):
            continue
        g = groups.setdefault(key, [Counter(), 0, 0.0, "", sub])
        g[0][name] += 1
        g[1] += 1
        g[2] += p.seconds
        g[3] = p.path or g[3]
    out = [Rank(k, names.most_common(1)[0][0], sub, n, sec, path) for k, (names, n, sec, path, sub) in groups.items()]
    return sorted(out, key=lambda r: (-r.count, -r.seconds, r.name.casefold()))


# ---------- ListenBrainz ----------

class Unknown(Exception):
    """Diesen Namen gibt es dort nicht."""


def delay(tries=3, pause=2.0):
    """Um wie viele Sekunden ListenBrainz gerade für alle hinterherhinkt, None: unbekannt. Gefragt wird nach dem Neuesten von allen
    Nutzern, ohne Namen. Mancher Ausschnitt ist voll alter, gerade nachgetragener Titel, darum mehrere Versuche."""
    newest = 0
    for n in range(tries):
        if n:
            time.sleep(pause)
        try:
            request = urllib.request.Request(RECENT, data=b"", headers={"User-Agent": AGENT})
            with urllib.request.urlopen(request, timeout=15) as answer:
                found = [int(x) for x in re.findall(rb'"listened_at":\s*(\d{9,11})\b', answer.read())]
        except (OSError, http.client.HTTPException):
            continue
        newest = max([newest, *(at for at in found if at <= time.time())])
        if time.time() - newest < FRESH:
            break
    late = time.time() - newest
    return late if late < 7 * DAY else None


def behind_text(late, newest, waiting, now=None):
    """Was die Statistik dazu sagt. `newest`: dein neuestes Lied dort, `waiting`: wie viele von hier neuer sind."""
    parts = []
    if late is not None and late >= FRESH:
        hours = late / 3600
        parts.append("ListenBrainz hinkt gerade für alle Nutzer etwa " +
                     (f"{round(late / 60)} Minuten" if hours < 1 else "1 Stunde" if hours < 1.5 else f"{hours:.0f} Stunden") + " hinterher.")
    if newest and waiting:
        day, today = date.fromtimestamp(newest), date.fromtimestamp(now or time.time())
        when = {0: "heute", 1: "gestern"}.get((today - day).days, f"am {day:%d.%m.%Y}")
        parts.append(f"Dein neuestes Lied dort lief {when} um {time.strftime('%H:%M', time.localtime(newest))} Uhr, "
                     + ("ein neueres von diesem Rechner fehlt" if waiting == 1 else f"{waiting} neuere von diesem Rechner fehlen") + " dort noch.")
    elif late is not None and late < FRESH:
        parts.append("ListenBrainz ist auf dem neuesten Stand.")
    return " ".join(parts)


class ListenBrainz:
    """Der Verlauf ist dort öffentlich, darum genügt der Name."""

    def __init__(self, user, stopped=lambda: False):
        self.user, self.stopped = user, stopped

    def _page(self, before=None):
        params = {"count": PAGE, **({"max_ts": before} if before else {})}
        url = f"{API}{urllib.parse.quote(self.user, safe='')}/listens?{urllib.parse.urlencode(params)}"
        for wait in (3, 10, None):
            try:
                request = urllib.request.Request(url, headers={"User-Agent": AGENT, "Accept": "application/json"})
                with urllib.request.urlopen(request, timeout=30) as answer:
                    return (json.load(answer).get("payload") or {}).get("listens") or []
            except urllib.error.HTTPError as exc:
                exc.close()
                if exc.code == 404:
                    raise Unknown(f"Bei ListenBrainz gibt es niemanden mit dem Namen „{self.user}“") from exc
                if wait is None or self.stopped():
                    raise Busy("ListenBrainz ist gerade überlastet") from exc
            except (OSError, ValueError) as exc:
                raise Offline("ListenBrainz ist nicht erreichbar") from exc
            time.sleep(wait)

    def check(self):
        self._page()

    @staticmethod
    def _play(listen):
        about = listen.get("track_metadata") or {}
        more = about.get("additional_info") or {}
        try:
            seconds = float(more.get("duration_ms") or 0) / 1000 or float(more.get("duration") or 0)
        except (TypeError, ValueError):
            seconds = 0.0
        return Play(float(listen["listened_at"]), about.get("artist_name") or "", about.get("track_name") or "",
                    about.get("release_name") or "", seconds)

    def sync(self, store, progress=lambda: None):
        """Neues holen, dann den alten Verlauf weiter zurück, wo zuletzt aufgehört wurde."""
        if store.about("lb_user") != self.user:
            store.drop("lb")
        newest, fresh, before = float(store.about("lb_newest") or 0), [], None
        for _ in range(PAGES):
            page = self._page(before)
            fresh += [self._play(x) for x in page if x["listened_at"] > newest]
            if not newest or len(page) < PAGE or page[-1]["listened_at"] <= newest:
                break
            before = page[-1]["listened_at"]
        about = {"lb_user": self.user}
        if fresh:
            about["lb_newest"] = max(p.at for p in fresh)
        if not newest:
            about.update({"lb_oldest": int(min(p.at for p in fresh))} if len(fresh) >= PAGE else {"lb_done": 1})
        store.add(fresh, "lb", **about)
        progress()
        while store.about("lb_oldest") and not store.about("lb_done") and not self.stopped():
            page = self._page(int(store.about("lb_oldest")))
            old = [self._play(x) for x in page]
            store.add(old, "lb", **({"lb_oldest": int(min(p.at for p in old))} if old else {}),
                      **({"lb_done": 1} if len(page) < PAGE else {}))
            progress()
