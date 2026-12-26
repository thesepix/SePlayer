"""Bilder zu einem Album im Netz suchen: erst MusicBrainz mit seinem Cover-Archiv, dann Discogs. Ausgesucht wird mit den Augen,
deshalb genügt hier der gleiche Name. Ohne Oberfläche; hinaus gehen nur Albumname und Künstler."""
from .artistinfo import ARCHIVE
from .compare import _plain
from .missing import Busy, Offline
from .online import album_and_artist, most, spellings, telling

SIZES = ("front-1200", "front-500")
MOST = 5       # so viele Platten je Quelle


def _archive(group):
    return [ARCHIVE.format(group).replace("front-250", size) for size in SIZES]


def _discogs(more, album, artist):
    wanted = {_plain(name, artist) for name in spellings(album)}
    for name in spellings(album):
        rows = more._get("database/search", release_title=name, per_page=50, **({"artist": artist} if artist else {})).get("results") or []
        out, seen = [], set()
        for r in rows:
            url, record = r.get("cover_image") or "", r.get("master_id") or f"{r.get('type')}/{r.get('id')}"
            title = str(r.get("title") or "")
            if r.get("type") not in ("master", "release") or record in seen or not url or "spacer.gif" in url or \
                    _plain(title.split(" - ", 1)[-1], artist) not in wanted:
                continue
            seen.add(record)
            out.append((" · ".join(str(x) for x in ("Discogs", r.get("year"), next(iter(r.get("format") or ()), "")) if x), [url]))
        if out:
            return out[:MOST]
    return []


def look_up(files, folder_name, mb, more=None):
    """Liefert nach und nach (Beschriftung, [Adressen, die größte zuerst]); zuletzt vielleicht (None, Problem)."""
    if not files:
        return
    album, artist = album_and_artist(files, folder_name)
    if not album:
        yield None, "In den Dateien steht kein Albumname."
        return
    problems = []
    try:
        known, titles = most(files, "mb_group"), telling(files)
        groups = list(dict.fromkeys(([known] if known else []) + mb.search(album, artist)))
        for group in groups or (mb.by_titles(titles, artist) if artist and titles else ()):
            yield "MusicBrainz", _archive(group)
    except (Busy, Offline) as exc:
        problems.append(str(exc))
    if more and not mb.stopped():
        try:
            yield from _discogs(more, album, artist)
        except (Busy, Offline) as exc:
            problems.append(str(exc))
    if problems:
        yield None, ", ".join(problems) + "."
