"""Einzelne Titel nachschlagen: Auf welcher Platte ist das eigentlich erschienen? Fragt MusicBrainz und, mit Schlüssel,
Discogs. Geschrieben wird hier nichts. Ohne Oberfläche."""
import re
from dataclasses import dataclass

from . import discogs, missing, online
from .check import norm

MOST = 6          # so viele Veröffentlichungen je Titel
LOOKS = 2         # so viele davon werden bei Discogs genau angesehen, jede kostet eine Anfrage
WAITS = (1, 2, 3, 4, 6, 8)
_REMIX = re.compile(r"[(\[]([^)\]]+?)(?:'s|’s)?\s+(?:remix|rmx|refix|rework|bootleg|edit|flip|mix|version|dub|vip)\b[^)\]]*[)\]]", re.I)
_NOBODY = {"album", "radio", "original", "extended", "club", "single", "short", "long", "full", "instrumental", "live", "video", "dub", "new",
           "main", "7", "12", "7inch", "12inch", "clean", "explicit", "alternative", "alternate", "acoustic", "demo", "vocal", "remastered", "the"}
_BRACKETS = re.compile(r"\s*[(\[][^)\]]*[)\]]")
_KINDS = {"Album": "Album", "EP": "EP", "Single": "Single", "Compilation": "Sampler", "DJ-mix": "DJ-Mix", "Remix": "Remixe",
          "Mixtape/Street": "Mixtape", "Soundtrack": "Soundtrack", "Live": "Live"}


@dataclass
class Hit:
    source: str
    album: str
    artist: str
    link: str
    year: str = ""
    kind: str = ""
    label: str = ""
    catalog: str = ""
    song: str = ""        # wie der Titel dort heißt
    seconds: float = 0.0
    exact: bool = True    # genau diese Fassung (Remix und Länge passen)
    by: str = ""          # von wem der Titel dort ist (auf Samplern nicht der Künstler der Platte)
    original: bool = False    # nur das Lied eines anderen, der gesuchte Künstler oder Remixer kommt nicht vor

    @property
    def writes(self):
        return {k: v for k, v in (("album", self.album), ("year", self.year), ("label", self.label), ("catalog", self.catalog)) if v}


def spellings(track):
    """[(Künstler, Titel)], der wahrscheinlichste zuerst. „Erfinder - Stück (Bastler Remix)“ liegt beim Remixer,
    ist aber ein Titel von Erfinder."""
    artist, title = str(track.get("artist") or "").strip(), str(track.get("title") or "").strip()
    out = [(artist, title)]
    if " - " in title:
        left, right = title.split(" - ", 1)
        out.insert(0, (left.strip(), right.strip()))
    return [(a, t) for a, t in out if a and t]


def remixer(title):
    """Wer in „Stück (Bastler Remix)“ gebastelt hat; „“ bei „Radio Edit“ und Ähnlichem."""
    m = _REMIX.search(title)
    return m[1].strip() if m and not all(norm(w) in _NOBODY for w in m[1].split()) else ""


def _original(track, owner, asked, hit):
    """Ist das nur das Lied, das er sich geliehen hat? `owner`: wem der Ordner gehört, `asked`: nach wem gefragt wurde."""
    there = norm(hit.by + hit.song + hit.artist)
    who = remixer(str(track.get("title") or ""))
    if who:
        return norm(who) not in there
    me = norm(owner)
    return bool(me) and me not in norm(asked) and me not in there


def _bare(title):
    """Ohne „(Remix)“; bleibt sonst nichts übrig, der ganze Name."""
    return _BRACKETS.sub("", title).strip() or title


def _same(want, there):
    return norm(_bare(want)) == norm(_bare(there))


def _exact(want, seconds, there, length):
    extra = lambda text: {norm(x) for x in re.findall(r"[(\[]([^)\]]*)[)\]]", text)}
    return extra(want) == extra(there) and (not seconds or not length or abs(seconds - length) <= online.OFF_SECONDS)


class MusicBrainz(missing.MusicBrainz):
    waits = WAITS

    def songs(self, artist, title, seconds):
        clean = lambda text: re.sub(r'[\\"]', " ", text)
        found = self._get("recording", query=f'recording:"{clean(_bare(title))}" AND artist:"{clean(artist)}"', limit=25)
        out = []
        for rec in found.get("recordings") or []:
            name, length = rec.get("title") or "", (rec.get("length") or 0) / 1000
            if not _same(title, name):
                continue
            exact = _exact(title, seconds, name + (f" ({rec['disambiguation']})" if rec.get("disambiguation") else ""), length) \
                or _exact(title, seconds, name, length)
            for r in rec.get("releases") or []:
                group = r.get("release-group") or {}
                kinds = group.get("secondary-types") or [group.get("primary-type") or ""]
                out.append(Hit("MusicBrainz", r.get("title") or "", online._credit(r.get("artist-credit") or rec.get("artist-credit")),
                               f"https://musicbrainz.org/release/{r['id']}", (r.get("date") or "")[:4],
                               ", ".join(_KINDS.get(k, k) for k in kinds if k), song=name, seconds=length, exact=exact,
                               by=online._credit(rec.get("artist-credit"))))
        return out


class Discogs(discogs.Discogs):
    waits = WAITS

    def songs(self, artist, title, seconds):
        found = self._get("database/search", type="release", track=_bare(title), artist=artist, per_page=MOST).get("results") or []
        out = []
        for r in found[:LOOKS]:
            e = online.from_discogs(self._get(f"releases/{r['id']}"))
            t = next((t for t in sorted(e.tracks, key=lambda t: not _exact(title, seconds, t.title, t.seconds)) if _same(title, t.title)), None)
            if t:
                out.append(Hit("Discogs", e.title, e.artist, e.link, e.day[:4], e.form, e.label, e.catalog, t.title, t.seconds,
                               _exact(title, seconds, t.title, t.seconds), t.artist))
        return out


def look_up(track, services, owner=""):
    """([Hit], Problem) für einen Titel: genau diese Fassung zuerst, Sampler zuletzt, sonst nach Jahr; je Platte nur einmal.
    Mit `owner` (Künstler des Ordners) wird zuerst unter seinem Namen gesucht. Platten, auf denen nur das geliehene Original
    ist, kommen nur, wenn es sonst nichts gibt (`Hit.original`)."""
    hits, problems, names = [], [], spellings(track)
    if owner and names and not any(norm(owner) in norm(a) for a, _t in names):
        names.insert(0, (owner, names[0][1]))
    for service in services:
        try:
            for artist, title in names:
                got = service.songs(artist, title, track.get("duration") or 0)
                for h in got:
                    h.original = _original(track, owner, artist, h)
                hits += got
                if any(not h.original for h in got) or service.stopped():
                    break
        except (missing.Busy, missing.Offline) as exc:
            if str(exc) not in problems:
                problems.append(str(exc))
    if any(not h.original for h in hits):
        hits = [h for h in hits if not h.original]
    out, seen = [], {}
    for h in sorted(hits, key=lambda h: (not h.exact, "Sampler" in h.kind or norm(h.artist) in ("various", "variousartists"), h.year or "9999", h.source != "MusicBrainz")):
        key = norm(h.album), norm(h.artist)
        old = seen.get(key)
        if old is None:
            seen[key] = h
            out.append(h)
        else:  # dieselbe Platte aus der anderen Quelle: Lücken füllen
            old.year, old.label, old.catalog = old.year or h.year, old.label or h.label, old.catalog or h.catalog
    return out[:MOST], ", ".join(problems)
