"""Was Discogs über einen Künstler weiß (Kurztext, Links, Stilrichtungen) und Cover von Platten, die hier nicht liegen.
Gemerkt in einer eigenen Datei bei den Einstellungen. Ohne Oberfläche; hinaus gehen nur Künstlernamen und Nummern."""
import json
import os
import re
import sqlite3
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from dataclasses import asdict, dataclass, field
from datetime import date, timedelta

from . import state as statelib
from .discogs import _NUMBER, Discogs
from .missing import AGENT, NET, Offline

DB_FILE = "artist_info.sqlite"
KEEP_DAYS = 60            # danach wird ein Künstler wieder nachgesehen
ROWS, PAGES = 100, 2      # so viele Treffer der Suche werden angesehen
MOST = 8_000_000
LINKS = 8
ARCHIVE = "https://coverartarchive.org/release-group/{}/front-250"   # Cover zu Kennungen von MusicBrainz
_HOSTS = (".discogs.com", "coverartarchive.org")
_SITES = {"bandcamp.com": "Bandcamp", "soundcloud.com": "SoundCloud", "facebook.com": "Facebook", "instagram.com": "Instagram",
          "youtube.com": "YouTube", "wikipedia.org": "Wikipedia", "twitter.com": "X", "x.com": "X", "myspace.com": "Myspace",
          "mixcloud.com": "Mixcloud", "last.fm": "Last.fm", "spotify.com": "Spotify", "residentadvisor.net": "Resident Advisor",
          "ra.co": "Resident Advisor", "imdb.com": "IMDb", "beatport.com": "Beatport", "twitch.tv": "Twitch"}


@dataclass
class Info:
    day: str = ""
    id: str = ""                                  # Nummer bei Discogs
    real: str = ""
    text: str = ""
    links: list = field(default_factory=list)     # [[Name, Adresse]]
    groups: list = field(default_factory=list)    # Gruppen, in denen er spielt
    members: list = field(default_factory=list)
    styles: list = field(default_factory=list)    # häufigste zuerst
    covers: dict = field(default_factory=dict)    # {„d:master/1“: Adresse}
    asked: list = field(default_factory=list)     # nach diesen Platten wurde gesucht

    def is_due(self, wanted=(), today=None):
        today = today or date.today()
        return self.day <= (today - timedelta(days=KEEP_DAYS)).isoformat() or \
            self.day < today.isoformat() and not set(wanted) <= set(self.asked)


def plain(text):
    """Kurztext ohne die Auszeichnungen von Discogs: „[a=Name]“, „[url=…]Text[/url]“, „[b]“."""
    text = re.sub(r"\[(?:a|l)=([^\]]+)\]", lambda m: _NUMBER.sub("", m[1]), str(text or ""))
    text = re.sub(r"\[url=[^\]]*\](.*?)\[/url\]", r"\1", text, flags=re.S | re.I)
    text = re.sub(r"\[/?(?:b|i|u|url)\]", "", text, flags=re.I)
    text = re.sub(r"\[(?:a|l|r|m|g|t|p)=?\d+\]", "…", text, flags=re.I)   # nur eine Nummer, der Name fehlt
    return re.sub(r"\n{3,}", "\n\n", re.sub(r"[ \t]+", " ", text.replace("\r", ""))).strip()


def links(urls):
    """[[Name, Adresse]], jede Seite einmal; nur gewöhnliche Internetadressen."""
    out = {}
    for url in urls or ():
        url = str(url).strip()
        parts = urllib.parse.urlsplit(url if "://" in url else "https://" + url)
        host = (parts.hostname or "").removeprefix("www.")
        if parts.scheme in ("http", "https") and "." in host:
            name = next((n for site, n in _SITES.items() if host == site or host.endswith("." + site)), host)
            out.setdefault(name, parts.geturl())
    return [[n, u] for n, u in out.items()][:LINKS]


class Source(Discogs):
    waits = (3, 6, 12)

    def fetch(self, artist_id, wanted):
        """Info. `wanted`: Kennungen wie „d:release/7“, für die ein Cover gesucht wird."""
        data = self._get(f"artists/{artist_id}")
        names = lambda key: [_NUMBER.sub("", x.get("name") or "") for x in data.get(key) or () if x.get("name")]
        wanted, covers, styles = set(wanted), {}, Counter()
        for page in range(1, PAGES + 1):  # eine Suche nennt Stil und Cover von bis zu hundert Platten
            found = self._get("database/search", artist=_NUMBER.sub("", data.get("name") or ""), per_page=ROWS, page=page)
            for r in found.get("results") or []:
                which = f"d:{r.get('type')}/{r.get('id')}"
                if which in wanted:
                    styles.update(map(str, r.get("style") or ()))
                    self._note(covers, which, r.get("cover_image") or r.get("thumb"))
            if page >= ((found.get("pagination") or {}).get("pages") or 1) or wanted <= covers.keys():
                break
        if not wanted <= covers.keys():
            for r in self._get(f"artists/{artist_id}/releases", per_page=ROWS, page=1).get("releases") or []:
                which = f"d:{r.get('type')}/{r.get('id')}"
                if which in wanted and which not in covers:
                    self._note(covers, which, r.get("thumb"))
        return Info(date.today().isoformat(), str(artist_id), str(data.get("realname") or ""), plain(data.get("profile")),
                    links(data.get("urls")), names("groups"), names("members"), [s for s, _n in styles.most_common(8)], covers,
                    sorted(wanted))

    @staticmethod
    def _note(covers, which, url):
        if url and "spacer.gif" not in url:
            covers[which] = url


def load(url):
    """Bilddaten oder None, wenn es dort keines gibt."""
    parts = urllib.parse.urlsplit(url)
    if parts.scheme != "https" or not (parts.hostname or "").endswith(_HOSTS):
        return None
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": AGENT}), timeout=20) as answer:
            data = answer.read(MOST + 1)
    except urllib.error.HTTPError as exc:
        if exc.code in (403, 404, 410):
            return None
        raise Offline("Cover sind gerade nicht zu bekommen") from exc
    except NET as exc:
        raise Offline("Cover sind gerade nicht zu bekommen") from exc
    return data if len(data) <= MOST else None


class Cache:
    """Jeder Thread öffnet seinen eigenen."""

    def __init__(self):
        self.db = sqlite3.connect(os.path.join(statelib.config_dir(), DB_FILE), timeout=5)
        self.db.execute("CREATE TABLE IF NOT EXISTS info (key TEXT PRIMARY KEY, data TEXT)")
        self.db.execute("CREATE TABLE IF NOT EXISTS covers (id TEXT PRIMARY KEY, day TEXT, data BLOB)")

    def info(self, key):
        row = self.db.execute("SELECT data FROM info WHERE key=?", (key,)).fetchone()
        try:
            return Info(**json.loads(row[0])) if row else None
        except (ValueError, TypeError):
            return None

    def save_info(self, key, info):
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO info VALUES (?,?)", (key, json.dumps(asdict(info), ensure_ascii=False)))

    def cover(self, which):
        """Bilddaten; leer: dort gibt es keines; None: noch (oder wieder) nachsehen."""
        row = self.db.execute("SELECT day, data FROM covers WHERE id=?", (which,)).fetchone()
        if not row or not row[1] and row[0] <= (date.today() - timedelta(days=KEEP_DAYS)).isoformat():
            return None
        return row[1] or b""

    def save_cover(self, which, data):
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO covers VALUES (?,?,?)", (which, date.today().isoformat(), data or b""))

    def close(self):
        self.db.close()
