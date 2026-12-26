"""Regeln für einen ordentlichen Albumordner (Nutzerwunsch): durchnummeriert, Dateien heißen „01 - Interpret - Titel“,
alles bewertet, Tags stimmen, Cover.jpg mit 500×500 liegt dabei und steckt in jeder Datei, sonst liegt nichts herum.

Rechnet nur mit dem, was `read` und `list_folder` gelesen haben; geschrieben wird hier nichts."""
import hashlib
import os
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, timedelta

from . import djtags, spelling
from . import tags as taglib

COVER_NAME = "Cover.jpg"
DEFAULT_COVER = "cover_default"   # Standardbild des Nutzers, wo es kein Cover gibt; liegt im Musikordner
COVER_SIDE = 500
COVER_MAX_KB = 100

KINDS = {"cover": "Cover", "nummer": "Nummern", "name": "Dateinamen", "tags": "Tags", "genre": "Genre", "kommentar": "Werbung",
         "sterne": "Sterne", "alt": "Alte Sterne", "dateien": "Andere Dateien", "dj": "Ohne DJ-Tag",
         "bild": "Ohne Bild", "klein": "Klein geschrieben", "online": "Online-Vergleich"}
# nur Hinweise, keine Fehler: nicht jede Musik ist fürs Auflegen; wann alte Sterne vergeben wurden, weiß niemand mehr
HINTS = {"dj", "alt", "datum", "bild", "klein"}  # alte Sterne kosten nichts: Der Nutzer will nur manche auffrischen
STEPS = {"online"}   # kein Fehler, gehört aber zu einem fertigen Album und zählt deshalb
STALE_YEARS = 2
# So viel zählt jeder Bereich, zusammen 100. Betrifft ein Fehler nur einen Teil der Titel, kostet er nur diesen Teil.
POINTS = {"cover": 15, "sterne": 20, "tags": 15, "online": 10, "nummer": 10, "name": 10, "genre": 10, "kommentar": 5, "dateien": 5}
# Einzeltitel: Ordner, der kein Album ist. Cover, Nummern, Dateinamen, Album und Jahr sind dort egal.
LOOSE_POINTS = {"sterne": 40, "tags": 30, "genre": 20, "kommentar": 10}
_LOOSE_NAMES = {"intros"}

_JUNK_GENRE = re.compile(r"^(\(?\d+\)?|other|genre|unknown|misc|none|null|-+|\?+|default|<.*>)$", re.I)
_ADVERT = re.compile(r"https?://|www\.|\bvisit\b.*\.(com|net|org)|bandcamp\.com|exact audio copy|\bripped\b", re.I)
_NUMBERED = re.compile(r"^\s*(\d{1,3})(?=\s*[-._\s])")
_BANDCAMP = re.compile(r" - (\d{2,3}) (?!- )\S")   # „Interpret - Album - 01 Titel“
_IGNORED = {"desktop.ini", "thumbs.db", ".ds_store"}  # legt das System selbst an


@dataclass
class Finding:
    kind: str
    text: str
    paths: list = field(default_factory=list)
    fix: str = ""   # „pad“: SePlayer kann es ohne Rückfrage richten


def is_loose(folder, above, chosen=None):
    """Einzeltitel statt Album? `above`: unter dem Ordner liegen noch Alben; `chosen`: (hier selbst?, Einzeltitel?),
    was der Nutzer hier oder weiter oben festgelegt hat. „[1996] Name“ ist immer ein Album, auch mit Unterordnern."""
    if chosen and (chosen[1] or chosen[0]):
        return chosen[1]
    if not chosen and any(norm(part) in _LOOSE_NAMES for part in folder.split(os.sep)):
        return True
    return above and not re.match(r"^\[\d{4}\]", os.path.basename(folder))


def looks_loose(folder, files):
    """Einzeltitel am Inhalt erkannt: kaum Nummern und kein gemeinsames Album, oder ein einziger Titel ohne Nummer.
    `files` wie bei `findings`. Alben, in denen nur die Nummern fehlen, bleiben Alben."""
    if not files or re.match(r"^\[\d{4}\]", os.path.basename(folder)):
        return False
    numbered = sum(str(f["track"]).split("/")[0].strip().isdecimal() or number_in_name(os.path.basename(p)) is not None
                   for p, f in files.items())
    albums = Counter(norm(f["album"]) for f in files.values() if f["album"].strip())
    together = albums.most_common(1)[0][1] if albums else 0
    return not numbered if len(files) == 1 else numbered * 2 < len(files) and together * 2 <= len(files)


def default_cover(names):
    """Das Standardbild des Nutzers („Cover_Default.jpg“) unter diesen Dateinamen; sonst None."""
    return next((n for n in names if os.path.splitext(n)[0].casefold() == DEFAULT_COVER
                 and os.path.splitext(n)[1].casefold() in (".jpg", ".jpeg", ".png")), None)


def folder_picture(folder):
    """Bild aus dem Ordner, wenn in den Dateien keines steckt: Cover.jpg, sonst das Standardbild. None: keines da."""
    try:
        names = os.listdir(folder)
        name = next((n for n in names if n.casefold() == COVER_NAME.casefold()), None) or default_cover(names)
        if name:
            with open(os.path.join(folder, name), "rb") as fh:
                return fh.read()
    except OSError:
        pass
    return None


_NOT_PLAIN = re.compile("[^a-z0-9]+")


def norm(text):
    text = str(text or "")
    if text.isascii():  # der häufige Fall, ein Vielfaches schneller
        return _NOT_PLAIN.sub("", text.lower())
    text = unicodedata.normalize("NFKD", text).casefold()
    return "".join(c for c in text if c.isalnum())


def number_in_name(filename):
    """Titelnummer am Anfang des Dateinamens oder wie bei Bandcamp vor dem Titel, sonst None. Jahreszahlen und „00“
    zählen nicht."""
    m = _NUMBERED.match(filename) or _BANDCAMP.search(filename)
    return int(m[1]) or None if m else None


def read(path):
    """Alles, was die Regeln über eine Datei wissen müssen."""
    facts = taglib.read_metadata(path)
    data = taglib.read_cover(path)
    keep = ("track", "disc", "title", "artist", "album", "year", "genre", "comment", "rating", "rated", "duration",
            "djtags", "old_comment")
    out = {k: facts[k] for k in keep}
    if facts["title"] == os.path.splitext(facts["filename"])[0] and not taglib.has_title(path):
        out["title"] = ""  # war nur der Ersatz aus dem Dateinamen
    out["cover"] = hashlib.md5(data).hexdigest() if data else ""
    out["mb_group"] = bool(facts["mb_group"] or facts["mb_album"])
    return out


def list_folder(path):
    """(Audiodateien als {Pfad: (Zeit, Größe)}, andere Dateien)"""
    audio, others = {}, []
    with os.scandir(path) as it:
        for e in it:
            if e.is_file():
                if taglib.is_audio_file(e.name):
                    st = e.stat()
                    audio[e.path] = (st.st_mtime_ns, st.st_size)
                elif e.name.casefold() not in _IGNORED:
                    others.append(e.name)
    return audio, others


def jpeg_size(data):
    """(Breite, Höhe) aus dem Kopf eines JPEG, None bei allem anderen."""
    if data[:2] != b"\xff\xd8":
        return None
    at = 2
    while at + 9 < len(data):
        if data[at] != 0xFF:
            return None
        mark = data[at + 1]
        if mark == 0xFF:
            at += 1
        elif 0xC0 <= mark <= 0xCF and mark not in (0xC4, 0xC8, 0xCC):
            return int.from_bytes(data[at + 7:at + 9], "big"), int.from_bytes(data[at + 5:at + 7], "big")
        else:
            at += 2 + int.from_bytes(data[at + 2:at + 4], "big")
    return None


def read_cover_file(folder):
    """Cover.jpg des Ordners: {name, side, kb, md5}; None, wenn keines da ist."""
    try:
        name = next((n for n in os.listdir(folder) if n.casefold() == COVER_NAME.casefold()), None)
        if name is None:
            return None
        with open(os.path.join(folder, name), "rb") as fh:
            data = fh.read()
    except OSError:
        return None
    return {"name": name, "side": jpeg_size(data), "kb": -(-len(data) // 1024), "md5": hashlib.md5(data).hexdigest()}


def cover_problem(cover):
    """Was an der Cover.jpg nicht passt, sonst "". Querformate (Klappcover) dürfen flacher sein als 500."""
    if cover is None:
        return f"{COVER_NAME} fehlt"
    if not cover["side"]:
        return f"{COVER_NAME} ist kein JPEG"
    if max(cover["side"]) != COVER_SIDE:
        return f"{COVER_NAME} hat {cover['side'][0]}×{cover['side'][1]} statt {COVER_SIDE}×{COVER_SIDE}"
    if cover["kb"] > COVER_MAX_KB:
        return f"{COVER_NAME} ist mit {cover['kb']} KB zu groß"
    return ""


def image_problem(data):
    """Dasselbe für ein eingebettetes Bild."""
    side, kb = jpeg_size(data), -(-len(data) // 1024)
    if side and max(side) != COVER_SIDE:
        return f"{side[0]}×{side[1]} statt {COVER_SIDE}×{COVER_SIDE}"
    return "kein JPEG" if not side else f"mit {kb} KB zu groß" if kb > COVER_MAX_KB else ""


def _several(n, one, many):
    return one if n == 1 else many.format(n)


def is_short_number(path, f):
    """Einstellige Titelnummer? M4A speichert nur die Zahl selbst, dort gibt es keine führende Null."""
    text = str(f["track"])
    return not path.lower().endswith((".m4a", ".mp4")) and taglib.tidy_track(text) != text


def _numbers(files):
    out, missing, odd, groups = [], [], [], {}
    for path, f in files.items():
        text = str(f["track"]).split("/")[0].strip()
        if not text:
            missing.append(path)
        elif not text.isdecimal() or not int(text):
            odd.append(path)
        else:
            groups.setdefault((os.path.dirname(path), str(f["disc"])), []).append((int(text), path))
    if missing and len(files) > 1:  # ein einzelner Titel braucht keine
        out.append(Finding("nummer", _several(len(missing), "1 Titel ohne Nummer", "{} Titel ohne Nummer"), missing))
    if odd:
        out.append(Finding("nummer", _several(len(odd), "1 Nummer ist keine Zahl", "{} Nummern sind keine Zahl"), odd))
    double, gaps = [], []
    for entries in groups.values():
        count = Counter(n for n, _p in entries)
        double += [p for n, p in entries if count[n] > 1]
        if not missing and not odd and len(files) > 1:
            gaps += sorted(set(range(1, max(count) + 1)) - set(count))
    if double:
        out.append(Finding("nummer", "Nummern doppelt vergeben", double))
    short = [p for p, f in files.items() if is_short_number(p, f)]
    if short:
        out.append(Finding("nummer", _several(len(short), "1 Nummer einstellig", "{} Nummern einstellig"), short, "pad"))
    if gaps:
        shown = ", ".join(map(str, gaps[:6])) + (" …" if len(gaps) > 6 else "")
        out.append(Finding("nummer", f"Nummer {shown} fehlt in der Reihe" if len(gaps) == 1
                           else f"Nummern {shown} fehlen in der Reihe"))
    return out


def name_fits(path, f, alone=False):
    """„01 - Interpret - Titel“, und es steht dasselbe drin wie in den Tags. Zeichen, die in Dateinamen nicht
    gehen, zählen nicht."""
    name = os.path.splitext(os.path.basename(path))[0]
    m = re.match(r"^(\d{2,3}) - (.+)$", name)
    if not m and not str(f["track"]).strip() and alone:  # ein einzelner Titel ohne Nummer: „Interpret - Titel“
        return norm(f["artist"]) in norm(name) and norm(f["title"]) in norm(name) and " - " in name
    if not m:
        return False
    text = str(f["track"]).split("/")[0].strip()
    if text.isdecimal() and int(text) != int(m[1]):
        return False
    rest = norm(m[2])
    return norm(f["artist"]) in rest and norm(f["title"]) in rest and " - " in m[2]


def _tags(folder, files, loose=False):
    out = []
    for key, what in (("title", "Titelnamen"), ("artist", "Interpret"), ("album", "Album"), ("year", "Jahr"))[:2 if loose else 4]:
        bad = [p for p, f in files.items() if not str(f[key]).strip()]
        if bad:
            out.append(Finding("tags", f"{len(bad)} ohne {what}", bad))
    names = Counter(f["album"].strip() for f in files.values() if f["album"].strip())
    if len({norm(n) or n for n in names}) > 1 and not loose:
        usual = norm(names.most_common(1)[0][0])
        out.append(Finding("tags", f"{len(names)} verschiedene Albumnamen",
                           [p for p, f in files.items() if f["album"].strip() and norm(f["album"]) != usual]))
    m = re.match(r"^\[(\d{4})\]", os.path.basename(folder))
    if m and m[1] != "0000" and not loose:  # [0000] = Jahr unbekannt
        bad = [p for p, f in files.items() if f["year"] and f["year"] != m[1]]
        if bad:
            out.append(Finding("tags", f"Jahr: Ordner {m[1]}, Titel {files[bad[0]]['year']}", bad, "year"))
    junk = [p for p, f in files.items() if _JUNK_GENRE.match(f["genre"].strip())]
    if junk:
        out.append(Finding("genre", f"Genre „{files[junk[0]]['genre'].strip()}“ sagt nichts", junk))
    none = [p for p, f in files.items() if not f["genre"].strip()]
    if none:
        out.append(Finding("genre", f"{len(none)} ohne Genre", none))
    space = [p for p, f in files.items() if any(f[k] != f[k].strip() or "  " in f[k] for k in ("title", "artist", "album"))]
    if space:
        out.append(Finding("tags", "überflüssige Leerzeichen", space))
    return out


def is_advert(comment):
    return bool(_ADVERT.search(comment or ""))


def lost_letters(path, f):
    """{Feld: richtiger Text}, wenn im Tag Umlaute durch Leerzeichen oder „?“ ersetzt sind und der Dateiname sie noch hat."""
    name, out = unicodedata.normalize("NFC", os.path.basename(path)), {}
    for key in ("artist", "title"):
        text = f[key].strip()
        if not text or text in name:
            continue
        m = re.search("".join(f"(?:{re.escape(c)}|[^\\x00-\\x7f])" if c in " ?_\ufffd" else re.escape(c) for c in text), name)
        better = "".join(n if n != c and ord(n) > 127 and n.isalpha() else c for c, n in zip(text, m[0])) if m else text
        if better != text:
            out[key] = better
    return out


def _album(folder, files, covers):
    """Was nur ein Album braucht: Cover, Nummern und Dateinamen."""
    out = []
    parts = sorted({os.path.dirname(p) for p in files})
    whole = covers.get(folder)
    problems = list(dict.fromkeys(filter(None, (cover_problem(covers.get(p) or whole) for p in parts))))
    out += [Finding("cover", text) for text in problems]
    good = {p: c for p in parts for c in [covers.get(p) or whole] if c}
    empty = [p for p, f in files.items() if not f["cover"]]
    other = [p for p, f in files.items() if f["cover"] and os.path.dirname(p) in good
             and f["cover"] != good[os.path.dirname(p)]["md5"]]
    if empty:
        out.append(Finding("cover", _several(len(empty), "1 Datei ohne Cover", "{} Dateien ohne Cover"), empty))
    if other and not problems:
        out.append(Finding("cover", _several(len(other), "1 Datei mit anderem Cover", "{} Dateien mit anderem Cover"), other))
    out += _numbers(files)
    wrong = [p for p, f in files.items() if not name_fits(p, {**f, **lost_letters(p, f)}, len(files) == 1)]
    if wrong:
        out.append(Finding("name", _several(len(wrong), "1 Dateiname passt nicht", "{} Dateinamen passen nicht"), wrong))
    return out


def _small(files):
    """Titel, die durchgehend klein geschrieben sind, während andere im selben Ordner es nicht sind."""
    small = [p for p, f in files.items() if spelling.is_small(f["title"]) or spelling.is_small(f["artist"])]
    return small if len(small) < len(files) else []


def findings(folder, files, others, covers, confirmed="", loose=False, single=False, compared=True):
    """`files`: {Pfad: read(Pfad)} des ganzen Albums, `others`: {Ordner: [Namen]}, `covers`: {Ordner: Cover.jpg};
    bei CD1/CD2 genügt eine Cover.jpg im Albumordner. `confirmed`: Tag, an dem der Nutzer das Album grün markiert hat.
    `compared`: schon einmal online verglichen? `loose`: Einzeltitel, kein Album; `single`: das wurde am Inhalt erkannt (looks_loose)."""
    out = []
    default = {d for d, names in others.items() if default_cover(names) and not covers.get(d) and not covers.get(folder)}
    if any(f["cover"] for f in files.values()) and not loose:
        default = set()  # in den Dateien steckt ein richtiges Cover, das Standardbild ist überholt
    if not files:
        return out
    if not loose:
        found = _album(folder, files, covers)
        out += [f for f in found if f.kind != "cover"] if default else found  # es gibt kein Cover, sagt der Nutzer
    elif single and not default and not covers.get(folder):
        bare = [p for p, f in files.items() if not f["cover"]]
        if bare:
            out.append(Finding("bild", _several(len(bare), "1 Titel ohne Bild", "{} Titel ohne Bild"), bare))
    if not loose and not compared:
        out.append(Finding("online", "noch nicht online verglichen"))
    small = _small(files)
    if small:
        out.append(Finding("klein", _several(len(small), "1 Titel klein geschrieben", "{} Titel klein geschrieben"), small))
    broken = [p for p, f in files.items() if lost_letters(p, f)]
    if broken:
        out.append(Finding("tags", _several(len(broken), "1 Umlaut im Tag kaputt", "{} Umlaute in Tags kaputt"), broken, "letters"))
    out += _tags(folder, files, loose)
    advert = [p for p, f in files.items() if is_advert(f["comment"])]
    if advert:
        out.append(Finding("kommentar", _several(len(advert), "Werbung in 1 Kommentar", "Werbung in {} Kommentaren"), advert))
    unrated = [p for p, f in files.items() if not f["rating"]]
    if unrated:
        out.append(Finding("sterne", f"{len(unrated)} ohne Sterne", unrated))
    today = date.today()
    limit = (today - timedelta(days=round(365.25 * STALE_YEARS))).isoformat()
    since = {p: max(f.get("rated") or "", confirmed) for p, f in files.items() if f["rating"]}
    stale = [p for p, day in since.items() if day and day < limit]
    if stale:
        out.append(Finding("alt", f"{len(stale)} Bewertungen älter als {STALE_YEARS} Jahre" if len(stale) > 1 else
                           f"1 Bewertung älter als {STALE_YEARS} Jahre", stale))
    undated = [p for p, day in since.items() if not day]
    extra = sorted((os.path.join(d, n) for d in {folder, *map(os.path.dirname, files)} for n in others.get(d, ())
                    if n.casefold() != COVER_NAME.casefold() and not (d in default and n == default_cover([n]))), key=str.casefold)
    if extra and not loose:
        shown = ", ".join(os.path.basename(p) for p in extra[:3]) + (f" und {len(extra) - 3} weitere" if len(extra) > 3 else "")
        out.append(Finding("dateien", f"liegt noch herum: {shown}", extra))
    old = [p for p, f in files.items() if not f["djtags"] and djtags.effective("", f["old_comment"])]
    if old:
        out.append(Finding("dj", _several(len(old), "1 DJ-Tag steht nur im alten Kommentar",
                                          "{} DJ-Tags stehen nur im alten Kommentar"), old))
    plain = [p for p, f in files.items() if not djtags.effective(f["djtags"], f["old_comment"])]
    if plain:
        out.append(Finding("dj", f"{len(plain)} ohne DJ-Tag", plain))
    if undated:
        out.append(Finding("datum", f"Sterne ohne Datum: {len(undated)}", undated))
    return out


def score(found, count, loose=False):
    """(Punkte von 100, [(Bereich, erreicht, möglich)]). 100 gibt es nur ganz ohne Fehler."""
    parts = []
    for kind, most in (LOOSE_POINTS if loose else POINTS).items():
        mine = [f for f in found if f.kind == kind]
        share = len({p for f in mine for p in f.paths}) / max(count, 1)
        if kind == "cover":  # die Cover.jpg selbst zählt halb, das Einbetten die andere Hälfte
            share = share / 2 + (0.5 if any(not f.paths for f in mine) else 0)
        elif kind == "tags":  # mehrere Felder: fehlt nur das Jahr, sind die übrigen Tags noch etwas wert
            share = sum(len(f.paths) for f in mine) / max(count, 1) * 0.4
        elif kind in ("dateien", "online"):
            share = bool(mine)
        elif any(not f.paths for f in mine):  # Lücke in der Nummerierung
            share = max(share, 0.5)
        lost = max(1, round(most * min(share, 1))) if mine else 0
        parts.append((KINDS[kind], most - lost, most))
    return sum(got for _k, got, _m in parts), parts


def sign(files):
    """Woran ein Album nach Umbenennen, Verschieben und Taggen wiederzuerkennen ist: an den Längen seiner Titel."""
    lengths = sorted(f"{f['duration']:.1f}" for f in files.values() if f["duration"])
    return hashlib.md5(" ".join(lengths).encode()).hexdigest() if lengths else ""
