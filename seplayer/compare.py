"""Stimmen Jahr und Titelnummern? Vergleicht ein Album der Sammlung mit den Ausgaben, die MusicBrainz kennt. Gemeldet wird nur,
was sich sicher zuordnen lässt; geändert wird nichts. Ohne Oberfläche."""
import os
import re
from collections import Counter
from dataclasses import dataclass, field
from functools import lru_cache

from .check import norm as check_norm
from .missing import _BRACKETS, _KIND, _OTHER, _TOGETHER, _YEAR, alike

SAME_ARTIST = 0.6    # so viele Titel müssen vom selben Künstler sein, sonst ist es ein Sampler
COMPLETE = 0.6       # so viel einer Ausgabe muss da sein, sonst ist sie nicht gemeint
TITLE_CLOSE = 5      # ab so vielen Zeichen gelten auch Tippfehler als derselbe Titel


@dataclass
class Edition:
    year: str
    discs: list          # [[Titel, …], …]


@dataclass
class Fact:
    folder: str
    id: str              # bei MusicBrainz
    artist: str
    album: str
    mine: str = ""       # Jahr in den Tags
    year: str = ""       # Jahr laut MusicBrainz, nur wenn es nicht passt
    numbers: list = field(default_factory=list)  # [(Titel, Nummer hier oder 0, Nummer dort)]


def editions(answer):
    """Antwort von MusicBrainz -> [Edition], gleiche nur einmal."""
    out = {}
    for r in answer.get("releases") or []:
        discs = [[t.get("title") or "" for t in m.get("tracks") or []] for m in r.get("media") or []]
        year = (r.get("date") or "")[:4]
        out[year, str(discs)] = Edition(year, [d for d in discs if d])
    return list(out.values())


norm = lru_cache(20000)(check_norm)   # dieselben Titel kommen beim Vergleichen immer wieder vor


@lru_cache(20000)
def _words(title):
    return {w.casefold() for w in _OTHER.findall(title)}


@lru_cache(20000)
def _plain(title, artist=""):
    """Ohne Jahr davor, Künstler davor, Klammern und „EP“."""
    title = _YEAR.sub("", str(title).strip())
    if artist:
        title = re.sub(r"^\s*" + re.escape(artist) + r"\s*[-–:]\s*", "", title, flags=re.I)
    return norm(_KIND.sub("", _BRACKETS.sub("", title)))


def _year(text):
    m = re.match(r"\s*((?:19|20)\d\d)", str(text or ""))
    return m[1] if m else ""


def _number(text):
    m = re.match(r"\s*(\d+)", str(text or ""))
    return int(m[1]) if m else 0


def album_of(folder, files):
    """(Schlüssel des Künstlers, Albumname) oder None, wenn das kein Album eines Künstlers ist."""
    names = Counter(norm(_TOGETHER.split(f["artist"])[0]) for f in files.values())
    whole = Counter(norm(f["artist"]) for f in files.values())
    key, count = (whole if whole and whole.most_common(1)[0][1] >= SAME_ARTIST * len(files) else names).most_common(1)[0] \
        if files else ("", 0)
    albums = Counter(f["album"].strip() for f in files.values())
    if not key or count < SAME_ARTIST * len(files) or len(albums) > 1 and albums.most_common(1)[0][1] < len(files) * SAME_ARTIST:
        return None
    return key, albums.most_common(1)[0][0] or os.path.basename(folder)


def release_of(album, artist, releases):
    """Die Veröffentlichung mit diesem Namen. Mehrere gleich gute: lieber keine."""
    exact = [r for r in releases if norm(r.title) == norm(album)]
    if not exact and _plain(album, artist):
        exact = [r for r in releases if _plain(r.title, artist) == _plain(album, artist) and _words(r.title) == _words(album)]
    return exact[0] if len(exact) == 1 else None


def _find(title, tracks):
    """Stellen in `tracks`, an denen dieser Titel steht: genau so, sonst ohne Klammern, sonst mit Tippfehler."""
    wanted = norm(title)
    for same in (lambda t: norm(t) == wanted,
                 lambda t: _plain(t) == _plain(title) and _words(t) == _words(title),
                 lambda t: len(wanted) >= TITLE_CLOSE and len(norm(t)) >= TITLE_CLOSE and alike(title, t)):
        out = [n for n, t in enumerate(tracks) if norm(t) and same(t)]
        if out:
            return out
    return []


def _numbers(files, edition):
    """[(Titel, hier, dort)] für diese Ausgabe; None, wenn sie nicht zu den Dateien passt."""
    tracks = [t for d in edition.discs for t in d]
    if len(files) < 2 or not COMPLETE * len(tracks) <= len(files) <= len(tracks):
        return None
    places = [(f, _find(f["title"], tracks)) for f in files if norm(f["title"])]
    if len(places) < len(files) or not all(p for _f, p in places):
        return None
    through = list(range(1, len(tracks) + 1))
    single = [n for d in edition.discs for n in range(1, len(d) + 1)]
    best = None
    for numbers in (single, through):  # je CD neu gezählt oder durchgezählt
        free, wrong, later = set(range(len(tracks))), [], []
        for f, spots in places:
            mine = _number(f["track"])
            at = next((s for s in spots if s in free and numbers[s] == mine), None)
            if at is None:
                later.append((f, spots, mine))
            else:
                free.discard(at)
        for f, spots, mine in later:
            at = next((s for s in spots if s in free), None)
            if at is None:
                return None  # zweimal derselbe Titel: das ist eine andere Ausgabe
            free.discard(at)
            wrong.append((f["title"], mine, numbers[at]))
        if best is None or len(wrong) < len(best):
            best = wrong
    return best


def compare(folder, files, release, known, artist, album):
    """Fact; ohne `year` und `numbers` passt alles oder lässt sich nicht beurteilen."""
    mine = Counter(_year(f["year"]) for f in files.values()).most_common(1)[0][0]
    fact = Fact(folder, release.id, artist, album, mine)
    years = {release.year, *(e.year for e in known)}
    if release.year and mine not in years:  # auch das Jahr einer Neuauflage ist richtig
        fact.year = release.year
    found = [w for w in (_numbers(list(files.values()), e) for e in known) if w is not None]
    if found:
        fact.numbers = min(found, key=len)
    return fact


def describe_numbers(fact, most=3):
    parts = [f"„{t}“ ist bei dir {mine or 'ohne Nummer'}, dort {there}" for t, mine, there in fact.numbers[:most]]
    more = len(fact.numbers) - most
    return "; ".join(parts) + (f"; und {more} weitere" if more > 0 else "")
