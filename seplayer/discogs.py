"""Discogs als zweite Quelle für fehlende Alben: kennt viele kleine Labels, verlangt aber einen persönlichen Schlüssel."""
import json
import os
import re
import urllib.parse
from datetime import date

from . import state as statelib
from .check import norm
from .missing import PAGE, SINGLE, Artist, Busy, Found, Owned, Release, Service, spellings, split, sure_of

API = "https://api.discogs.com/"
KEY_PAGE = "https://www.discogs.com/settings/developers"
CONFIG_FILE = "discogs.json"
CANDIDATES = 8            # Namen wie „FFF (2)“ gibt es dort oft
PAGES = 10
OPEN, OTHER = "?", "-"    # Art noch nicht nachgesehen, nichts davon; leer ist es in Antworten von früher

_NUMBER = re.compile(r"\s*\(\d+\)\s*$|\*\s*$")
_REFUSED = {"unofficial", "unofficialrelease", "promo", "tp", "testpressing"}
_EXTRA = {"comp": "Compilation", "compilation": "Compilation", "smplr": "Compilation", "sampler": "Compilation",
          "mixed": "DJ-mix", "pmixed": "DJ-mix", "mixtape": "Mixtape/Street"}
_FILMS = {"dvd", "dvdv", "vhs", "bluray"}
_TITLE = ((re.compile(r"\b(remix\w*|rmx\w*)\b", re.I), "Remix"), (re.compile(r"\blive\b", re.I), "Live"))


# ---------- Schlüssel ----------

def _path():
    return os.path.join(statelib.config_dir(), CONFIG_FILE)


def load_token():
    try:
        with open(_path(), encoding="utf-8") as fh:
            return str(json.load(fh).get("token") or "")
    except (OSError, ValueError, AttributeError):
        return ""


def save_token(token):
    """Eigene Datei, nur für den Benutzer lesbar."""
    path = _path()
    try:
        fd = os.open(path + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with open(fd, "w", encoding="utf-8") as fh:
            json.dump({"token": token}, fh)
        os.replace(path + ".tmp", path)
        return True
    except OSError:
        return False


# ---------- Abfrage ----------

def kind_of(words, title=""):
    """(Art, Zusätze) aus Angaben wie „2xLP, Album, Comp“."""
    words = {norm(re.sub(r"^\s*\d+\s*x\s*", "", w)) for w in words}
    if words & _REFUSED:
        return OTHER, []
    kind = "Album" if words & {"album", "lp"} else "EP" if words & {"ep", "minialbum"} else \
        OTHER if words & (_EXTRA.keys() | _FILMS) or not any(words) else SINGLE   # kleine Labels schreiben oft gar nichts dazu
    extra = {_EXTRA[w] for w in words if w in _EXTRA} | {name for pattern, name in _TITLE if pattern.search(title)}
    return kind, sorted(extra) if kind != OTHER else []


def link(release_id):
    """Adresse der Seite bei Discogs zu einer ID wie „d:master/123“."""
    return "https://www.discogs.com/" + release_id[2:]


class Discogs(Service):
    NAME = "Discogs"

    def __init__(self, token, *args, **kw):
        super().__init__(*args, **kw)
        self.headers = {"Authorization": f"Discogs token={token}"}

    def _get(self, what, **params):
        return self._fetch(f"{API}{what}?{urllib.parse.urlencode(params)}" if params else API + what)

    def check(self):
        """Benutzername zum Schlüssel."""
        return self._get("oauth/identity").get("username") or ""

    def releases(self, artist_id):
        """Alles, was unter seinem Namen erschien; die Art fehlt dort noch bei mehrfach aufgelegten Platten."""
        out = []
        for page in range(1, PAGES + 1):
            data = self._get(f"artists/{artist_id}/releases", sort="year", sort_order="desc", per_page=PAGE, page=page)
            for r in data.get("releases") or []:
                if r.get("role") != "Main" or not r.get("title"):
                    continue
                day = str(r.get("year") or "")
                if r.get("type") == "master":
                    out.append(Release(f"d:master/{r['id']}", r["title"], OPEN, [], day))
                else:
                    kind, extra = kind_of((r.get("format") or "").split(","), r["title"])
                    out.append(Release(f"d:release/{r['id']}", r["title"], kind, extra, day))
                self.main[out[-1].id] = r.get("main_release") or r["id"]
            if page >= ((data.get("pagination") or {}).get("pages") or 1):
                break
        return out

    def _details(self, r):
        """Art und genaues Datum aus der einzelnen Ausgabe."""
        try:
            data = self._get(f"releases/{self.main[r.id]}")
        except Busy as exc:
            if getattr(exc, "code", 0) != 404:
                raise
            return Release(r.id, r.title, OTHER, [], r.day)
        words = [w for f in data.get("formats") or () for w in (f.get("name") or "", *(f.get("descriptions") or ()))]
        day = re.sub(r"(-00)+$", "", str(data.get("released") or ""))
        exact = re.fullmatch(r"\d{4}(-\d\d){0,2}", day) and (not r.day or day.startswith(r.day))
        return Release(r.id, r.title, *kind_of(words, r.title), day if exact else r.day)

    def look_up(self, artist, known=None, elsewhere=()):
        """Found. `known`: letzte Antwort, `elsewhere`: was MusicBrainz von ihm kennt; beides spart Anfragen."""
        self.main = {}
        wider = Artist(artist.key, artist.name, artist.good, artist.albums | {r.title for r in elsewhere}, artist.songs)
        data = self._get("database/search", q=artist.name, type="artist", per_page=50)
        same = [a for a in data.get("results") or [] if norm(_NUMBER.sub("", a.get("title") or "")) == artist.key]
        best, most = Found(date.today().isoformat()), 0
        for a in same[:CANDIDATES]:
            if self.stopped():
                raise Busy("angehalten")
            releases = self.releases(a["id"])
            hits = sure_of(wider, releases)
            if hits > most:
                best, most = Found(best.day, str(a["id"]), releases), hits
        lost = {r.id for r in split(wider, best.releases)[1]}
        before = {r.id: r for r in known.releases if r.kind not in (OPEN, "")} if known else {}
        recent = str(date.today().year - 1)
        for n, r in enumerate(best.releases):
            if r.id not in lost:
                continue
            if r.id in before:
                best.releases[n] = before[r.id]
            elif r.kind == OPEN or (r.kind in ("Album", "EP") and r.day >= recent):
                if self.stopped():
                    raise Busy("angehalten")
                best.releases[n] = self._details(r)
        return best


def merge(first, second):
    """(alle Veröffentlichungen, {ID: ID derselben bei Discogs}). Was MusicBrainz kennt, kommt von dort."""
    out, twin, seen = list(first), {}, {}
    known = [(r, Owned(Artist("", "", 0, {r.title}))) for r in first]
    for r in sorted(second, key=lambda r: r.kind == SINGLE):  # heißt eine Single wie das Album, zählt das Album
        mine = spellings(r.title)
        same = next((k for k, owned in known if owned.like(mine)), None)
        key = norm(re.sub(r"\s+(e\.?p\.?|l\.?p\.?)\s*$", "", r.title, flags=re.I))
        if same:
            twin.setdefault(same.id, r.id)
        elif r.kind not in (OPEN, OTHER, "") and key not in seen:
            seen[key] = r
            out.append(r)
    return out, twin
