"""Ein Album online vergleichen: Welche Ausgabe ist es, was fehlt in den Dateien, was ist dort anders? Fragt MusicBrainz, bei
Alben, die es dort nicht gibt, Discogs. Geschrieben wird hier nichts. Ohne Oberfläche."""
import re
from collections import Counter
from dataclasses import dataclass, field

from . import discogs, missing
from .check import norm
from .compare import _find, _number, _plain, _words, _year
from .missing import _BRACKETS, _KIND

ENOUGH = 0.6      # so viele der Dateien müssen in einer Ausgabe vorkommen
GROUPS = 3        # so viele gleichnamige Veröffentlichungen werden angesehen
ASKED = 3         # nach so vielen Titeln wird gesucht, wenn der Albumname nichts bringt
PRESSINGS = 4     # so viele Ausgaben bei Discogs, jede kostet eine Anfrage
OFF_SECONDS = 7   # ab so viel Unterschied ist ein Titel wohl eine andere Fassung
SAME_SECONDS = 3
OTHER_SHARE = 0.4  # weichen so viele Titel ab, ist es eine andere Fassung des Albums
WAITS = (1, 2, 3, 4, 6, 8)   # oft ist nur jede zweite Anfrage zu viel
_VARIOUS = {"various", "variousartists", "va"}
_COUNTRIES = {"GB": "Großbritannien", "UK": "Großbritannien", "US": "USA", "DE": "Deutschland", "JP": "Japan", "XW": "weltweit",
              "XE": "Europa", "FR": "Frankreich", "NL": "Niederlande", "BE": "Belgien", "AT": "Österreich", "CH": "Schweiz",
              "IT": "Italien", "ES": "Spanien", "AU": "Australien", "CA": "Kanada", "PT": "Portugal", "SE": "Schweden"}
_STRAIGHT = str.maketrans({"’": "'", "‘": "'", "´": "'", "“": '"', "”": '"', "„": '"', "‐": "-", "‑": "-", "…": "..."})


@dataclass
class Track:
    number: int          # auf seiner CD
    title: str
    artist: str = ""
    seconds: float = 0.0
    recording: str = ""  # Kennung bei MusicBrainz


@dataclass
class Edition:
    id: str
    source: str          # „MusicBrainz“ oder „Discogs“
    title: str
    artist: str
    day: str = ""        # Datum dieser Ausgabe
    first: str = ""      # erste Ausgabe überhaupt
    country: str = ""
    form: str = ""
    label: str = ""
    catalog: str = ""
    group: str = ""
    official: bool = True
    discs: int = 1
    tracks: list = field(default_factory=list)

    @property
    def link(self):
        return ("https://musicbrainz.org/release/" if self.source == "MusicBrainz" else "https://www.discogs.com/release/") + self.id

    def describe(self):
        parts = (self.day or "ohne Datum", _COUNTRIES.get(self.country, self.country), self.form,
                 f"{self.label} {self.catalog}".strip(), f"{len(self.tracks)} Titel")
        return "  ·  ".join(p for p in parts if p)


@dataclass
class Change:
    """Eine Zeile zum Anhaken."""
    name: str
    mine: str
    there: str
    writes: dict         # {Datei: {Feld: Wert}}
    missing: bool        # fehlt hier ganz (sonst: steht hier anders)


@dataclass
class Match:
    edition: Edition
    pairs: dict          # {Stelle in den Dateien: Stelle in der Ausgabe}
    rank: tuple
    other: bool = False  # gleiche Titelnamen, aber andere Aufnahmen: neu eingespielt, „Fall version“ …


def _text(value):
    return " ".join(str(value or "").translate(_STRAIGHT).split())


def _credit(credits):
    return _text("".join((c.get("name") or "") + (c.get("joinphrase") or "") for c in credits or []))


def most(files, key):
    return Counter(str(f.get(key) or "").strip() for f in files).most_common(1)[0][0] if files else ""


def album_and_artist(files, folder_name=""):
    """Wonach gesucht wird. Künstler leer: ein Sampler."""
    artist, count = Counter(f["artist"].strip() for f in files).most_common(1)[0]
    together = most(files, "albumartist")
    if norm(together) in _VARIOUS or count < ENOUGH * len(files):
        artist = together if together and norm(together) not in _VARIOUS else ""
    return missing._YEAR.sub("", most(files, "album") or folder_name).strip(), artist


def spellings(album):
    """Der Albumname, dann ohne Klammern und „EP“ am Ende: Online heißt „Name EP“ oft nur „Name“."""
    bare = _BRACKETS.sub("", album).strip()
    return list(dict.fromkeys(n for n in (album, bare, _KIND.sub("", bare).strip()) if norm(n)))


def telling(files):
    """Die längsten Titelnamen des Albums, sie sind am wenigsten verwechselbar."""
    names = dict.fromkeys(_BRACKETS.sub("", f["title"]).strip() for f in files)
    return sorted((n for n in names if len(norm(n)) >= 3), key=len, reverse=True)[:ASKED]


# ---------- Antworten lesen ----------

def from_musicbrainz(r):
    group, labels = r.get("release-group") or {}, r.get("label-info") or []
    media = r.get("media") or []
    label = next((x for x in labels if (x.get("label") or {}).get("name")), {})
    artist = _credit(r.get("artist-credit"))
    tracks = []
    for m in media:
        for n, t in enumerate(m.get("tracks") or [], 1):
            rec = t.get("recording") or {}
            tracks.append(Track(t.get("position") or n, _text(t.get("title")), _credit(t.get("artist-credit")) or artist,
                                (t.get("length") or rec.get("length") or 0) / 1000, rec.get("id") or ""))
    name = _text((label.get("label") or {}).get("name"))
    catalog = _text(label.get("catalog-number") or next((x["catalog-number"] for x in labels if x.get("catalog-number")), ""))
    return Edition(r["id"], "MusicBrainz", _text(r.get("title")), artist, r.get("date") or "", group.get("first-release-date") or "",
                   r.get("country") or "", " + ".join(dict.fromkeys(m.get("format") or "" for m in media)).strip(" +"),
                   "" if name == "[no label]" else name, "" if catalog == "[none]" else catalog, group.get("id") or "",
                   (r.get("status") or "Official") == "Official", len(media) or 1, tracks)


def _seconds(text):
    parts = str(text or "").split(":")
    return sum(int(p) * 60 ** n for n, p in enumerate(reversed(parts))) if all(p.isdigit() for p in parts) else 0


def from_discogs(r):
    def names(artists):
        return _text("".join(discogs._NUMBER.sub("", a.get("name") or "") + (f" {a.get('join')} " if a.get("join") else "")
                             for a in artists or []))
    artist, label = names(r.get("artists")), (r.get("labels") or [{}])[0]
    name = _text(discogs._NUMBER.sub("", label.get("name") or ""))
    rows = [t for t in r.get("tracklist") or [] if t.get("type_", "track") == "track"]
    day = re.sub(r"(-00)+$", "", str(r.get("released") or ""))
    return Edition(str(r["id"]), "Discogs", _text(r.get("title")), artist, day if re.fullmatch(r"\d{4}(-\d\d){0,2}", day) else "", "",
                   r.get("country") or "", " + ".join(dict.fromkeys(f.get("name") or "" for f in r.get("formats") or [])),
                   "" if name.startswith("Not On Label") else name,
                   "" if norm(label.get("catno") or "") == "none" else _text(label.get("catno")),
                   tracks=[Track(n, _text(t.get("title")), names(t.get("artists")) or artist, _seconds(t.get("duration")))
                           for n, t in enumerate(rows, 1)])


# ---------- Fragen ----------

class MusicBrainz(missing.MusicBrainz):
    waits = WAITS

    @staticmethod
    def _any(what, names):
        clean = lambda text: text.replace("\\", " ").replace('"', " ")
        return f"{what}:(" + " OR ".join(f'"{clean(n)}"' for n in names) + ")"

    def by_titles(self, titles, artist):
        """Dasselbe über die Titel, die darauf sind; was die meisten davon hat, zuerst."""
        found = self._get("recording", query=self._any("recording", titles) + " AND " + self._any("artist", [artist]), limit=100)
        hits = {}
        for rec in found.get("recordings") or []:
            for r in rec.get("releases") or []:
                if r.get("release-group"):
                    hits.setdefault(r["release-group"]["id"], set()).add(norm(rec.get("title")))
        return sorted(hits, key=lambda g: -len(hits[g]))[:GROUPS]

    def search(self, album, artist):
        """Kennungen der Veröffentlichungen, die so heißen."""
        query = self._any("release", spellings(album)) + (" AND " + self._any("artist", [artist]) if artist else "")
        found = self._get("release", query=query, limit=50).get("releases") or []
        same = [r for r in found if _plain(r.get("title") or "", artist) == _plain(album, artist)] or \
            [r for r in found if (r.get("score") or 0) >= 90]
        return list(dict.fromkeys(r["release-group"]["id"] for r in same if r.get("release-group")))[:GROUPS]

    def pressings(self, group):
        data = self._get("release", inc="recordings+media+labels+artist-credits+release-groups".replace("+", " "),
                         limit=missing.PAGE, **{"release-group": group})
        return [from_musicbrainz(r) for r in data.get("releases") or [] if r.get("status") != "Pseudo-Release"]


class Discogs(discogs.Discogs):
    waits = WAITS

    def look(self, files, album, artist):
        """[Match]: erst über den Albumnamen, dann über die Titel."""
        seen, second = set(), []
        asks = [{"release_title": name} for name in spellings(album)] + ([{"track": t} for t in telling(files)] if artist else [])
        for ask in asks:
            if self.stopped():
                break
            rows = self._get("database/search", type="release", per_page=25, **ask, **({"artist": artist} if artist else {}))
            new = [r["id"] for r in rows.get("results") or [] if r["id"] not in seen][:PRESSINGS]
            seen.update(new)
            found = matches(files, [from_discogs(self._get(f"releases/{i}")) for i in new])
            if found and not found[0].other:
                return found
            second = second or found
        return second


def look_up(files, folder_name, mb, more=None, tell=lambda who: None):
    """([Match], Problem). Beste Ausgabe zuerst; leer: nichts, das sicher passt. `more`: Discogs oder None."""
    album, artist = album_and_artist(files, folder_name)
    if not album:
        return [], "In den Dateien steht kein Albumname."
    problem, second = "", []     # `second`: nur eine andere Fassung, vielleicht kommt noch die richtige
    try:
        known = most(files, "mb_group")
        titles, seen = telling(files), set()
        for ask in (lambda: [known] if known else [], lambda: mb.search(album, artist),
                    lambda: mb.by_titles(titles, artist) if artist and titles else []):
            groups = [g for g in ask() if g not in seen]
            seen.update(groups)
            found = matches(files, [e for g in groups for e in mb.pressings(g)])
            if found and not found[0].other:
                return found, ""
            second = second or found
            if mb.stopped():
                return [], ""
    except (missing.Busy, missing.Offline) as exc:
        problem = f"{exc}."
    if more and not mb.stopped():
        tell("Discogs")
        try:
            found = more.look(files, album, artist)
            if found and not found[0].other or not second:
                return found, problem
        except (missing.Busy, missing.Offline) as exc:
            problem = f"{problem} {exc}.".strip()
    return second, "" if second else problem


# ---------- Zuordnen ----------

def pair(files, tracks):
    """{Stelle in den Dateien: Stelle in der Ausgabe}: nach Titel, sonst nach Nummer und Länge."""
    titles, free, pairs = [t.title for t in tracks], set(range(len(tracks))), {}

    def off(f, n):
        t = tracks[n]
        return abs(f["duration"] - t.seconds) if t.seconds and f["duration"] else SAME_SECONDS

    for i, f in enumerate(files):
        spots = [n for n in _find(f["title"], titles) if n in free] if norm(f["title"]) else []
        if spots:
            pairs[i] = min(spots, key=lambda n: (tracks[n].number != _number(f["track"]), off(f, n)))
            free.discard(pairs[i])
    for i, f in enumerate(files):
        if i not in pairs:
            spots = [n for n in free if tracks[n].number == _number(f["track"]) and tracks[n].seconds and off(f, n) < SAME_SECONDS]
            if spots:
                pairs[i] = min(spots, key=lambda n: off(f, n))
                free.discard(pairs[i])
    return pairs


def _is_other(files, e, pairs):
    """Heißt alles gleich, ist aber anders aufgenommen? Man sieht es an den Längen."""
    gaps = [abs(files[i]["duration"] - e.tracks[n].seconds) > OFF_SECONDS for i, n in pairs.items()
            if e.tracks[n].seconds and files[i]["duration"]]
    named = _words(most(files, "album")) - _words(e.title)       # „(Fall version)“ steht nur bei dir
    return sum(gaps) >= 2 and sum(gaps) >= OTHER_SHARE * len(gaps) or bool(named) and (any(gaps) or not gaps)


def matches(files, editions):
    """Passende Ausgaben, beste zuerst. Gleicher `rank`: Sie lassen sich an den Dateien nicht unterscheiden."""
    out, mine = [], _year(most(files, "date"))
    for e in editions:
        pairs = pair(files, e.tracks)
        if not pairs or len(pairs) < ENOUGH * len(files):
            continue
        gaps = [abs(files[i]["duration"] - e.tracks[n].seconds) for i, n in pairs.items() if e.tracks[n].seconds and files[i]["duration"]]
        other = _is_other(files, e, pairs)
        rank = (other, (len(files) - len(pairs)) * 3 + len(e.tracks) - len(pairs), round(sum(gaps) / len(gaps) / 2) if gaps else 1,
                bool(mine and _year(e.day) != mine), not e.official, "Vinyl" in e.form or "Cassette" in e.form, not e.label)
        out.append(Match(e, pairs, rank, other))
    return sorted(out, key=lambda m: (m.rank, not m.edition.catalog, m.edition.day or "9"))


def is_sure(found, chosen):
    """Kommt nur diese eine Ausgabe infrage?"""
    rivals = [m for m in found if m.rank == chosen.rank]
    return len(rivals) == 1


# ---------- Unterschiede ----------

def changes(files, match, sure):
    """[Change]. `sure=False`: Katalognummer und Kennung der genauen Ausgabe bleiben weg, sie wären geraten."""
    e, out = match.edition, []
    both = [(files[i], e.tracks[n]) for i, n in sorted(match.pairs.items()) if not files[i]["path"].lower().endswith((".m4a", ".mp4"))]
    if not both:
        return out

    def whole(name, key, want):
        """Angabe, die für das ganze Album gleich ist."""
        todo = [f for f, _t in both if str(f.get(key) or "").strip() != want] if want else []
        if todo:
            old = most(todo, key)
            out.append(Change(name, old or "fehlt", want, {f["path"]: {key: want} for f in todo}, not any(f.get(key) for f in todo)))

    whole("Label", "label", e.label)
    if sure:
        whole("Katalognummer", "catalog", e.catalog)
    mine = most([f for f, _t in both], "date")
    day = next((d for d in (e.first, e.day) if d and (not mine or _year(d) == _year(mine))), "")
    if len(day) > len(mine):
        out.append(Change("Erschienen", mine or "fehlt", day, {f["path"]: {"year": day} for f, _t in both if len(f["date"]) < len(day)}, True))
    elif mine and not day and (e.first or e.day):
        there = e.first or e.day
        out.append(Change("Jahr", mine, there, {f["path"]: {"year": there} for f, _t in both}, False))
    if e.source == "MusicBrainz" and not match.other:
        writes = {}
        for f, t in both:
            new = {"mb_track": t.recording, "mb_group": e.group, **({"mb_album": e.id} if sure else {})}
            new = {k: v for k, v in new.items() if v and f.get(k) != v}
            if new:
                writes[f["path"]] = new
        if writes:
            gone = all(not f.get(k) for f, _t in both for k in writes.get(f["path"], ()))
            out.append(Change("MusicBrainz-Kennung", "fehlt" if gone else "andere", "gefunden", writes, gone))
    whole("Album", "album", e.title)
    if norm(e.artist) not in _VARIOUS:
        whole("Albumkünstler", "albumartist", e.artist)
    grouped = {}
    for f, t in both:
        if t.artist and f["artist"].strip() != t.artist:
            grouped.setdefault((f["artist"].strip(), t.artist), []).append(f)
    for (old, new), those in grouped.items():
        out.append(Change("Interpret" if len(those) == 1 else f"Interpret ({len(those)} Titel)", old or "fehlt", new,
                          {f["path"]: {"artist": new} for f in those}, not old))
    case = [(f, t) for f, t in both if f["title"].strip() != t.title and f["title"].strip().casefold() == t.title.casefold()]
    if case:
        out.append(Change("Groß und klein" + (f" ({len(case)} Titel)" if len(case) > 1 else ""), case[0][0]["title"], case[0][1].title,
                          {f["path"]: {"title": t.title} for f, t in case}, False))
    for f, t in both:
        if f["title"].strip().casefold() != t.title.casefold():
            out.append(Change(f"Titel {t.number:02d}", f["title"] or "fehlt", t.title, {f["path"]: {"title": t.title}}, not f["title"].strip()))
    if e.discs == 1:
        for f, t in both:
            if _number(f["track"]) != t.number:
                out.append(Change("Nummer", f"{f['track'] or 'fehlt'}  {f['title']}", f"{t.number:02d}",
                                  {f["path"]: {"track": f"{t.number:02d}"}}, not f["track"]))
    return out


def _clock(seconds):
    return f"{int(seconds) // 60}:{int(seconds) % 60:02d}"


def notes(files, match, found):
    """Was man sich ansehen sollte, aber nicht mit einem Häkchen lösen kann."""
    e, out = match.edition, []
    lost = [t for n, t in enumerate(e.tracks) if n not in match.pairs.values()]
    out += [f"Fehlt bei dir: {t.number:02d} „{t.title}“" + (f" ({_clock(t.seconds)})" if t.seconds else "") for t in lost]
    out += [f"In dieser Ausgabe nicht dabei: „{f['title']}“" for i, f in enumerate(files) if i not in match.pairs]
    for i, n in sorted(match.pairs.items()):
        f, t = files[i], e.tracks[n]
        if t.seconds and f["duration"] and abs(f["duration"] - t.seconds) > OFF_SECONDS:
            out.append(f"„{f['title']}“ ist bei dir {_clock(f['duration'])} lang, online {_clock(t.seconds)}: "
                       "vielleicht abgeschnitten oder eine andere Fassung")
    if not lost:
        richer = [m for m in found if m.edition.official and len(m.pairs) == len(files) and len(m.edition.tracks) > len(e.tracks)]
        if richer:
            r = min(richer, key=lambda m: len(m.edition.tracks))
            extra = [t.title for n, t in enumerate(r.edition.tracks) if n not in r.pairs.values()]
            out.append(f"Es gibt eine Ausgabe mit {len(r.edition.tracks)} Titeln ({r.edition.describe()}), dort zusätzlich: "
                       + ", ".join(f"„{t}“" for t in extra[:4]) + (" …" if len(extra) > 4 else ""))
    if any(f["path"].lower().endswith((".m4a", ".mp4")) for f in files):
        out.append("M4A-Dateien kann SePlayer nur vergleichen, nicht beschreiben")
    return out
