"""DJ-Tags: eigene Einteilung neben Genre und Sternen, z. B. „Breakcore“, „Breakcore/New“,
„Braindance/Mixed/Roundup 03“. In der Datei stehen sie lesbar in einem eigenen Feld („DJTAGS“, getrennt
durch „; “). Reine Funktionen ohne Oberfläche."""
import re
from functools import lru_cache

GROUPS = ("Braindance", "Breakcore")
SUBS = ("New", "Classic", "Mixed", "B-Sides")
DOUBLE, REJECTED = "Doppelt", "Aussortiert"
NONE = ";"  # Feld in der Datei: bewusst ohne Tag, der alte Kommentar zählt nicht mehr
ASIDE = (DOUBLE, REJECTED)  # solche Titel kommen in keine Auswahl außer ihrer eigenen


def clean(name):
    return " ".join(re.sub(r"[;/\\\x00-\x1f]+", " ", name).split())


def tidy(tag):
    """Einheitliche Schreibweise; „Roundup 1“ wird „Roundup 01“, auch wenn es in der Datei noch anders steht."""
    tag = "/".join(filter(None, (clean(p) for p in tag.split("/"))))
    return re.sub(r"(/(?:roundup|rundown)) (\d)$", r"\1 0\2", tag, flags=re.I)


def split(text):
    out = []
    for tag in (text or "").split(";"):
        tag = tidy(tag)
        if tag and tag.casefold() not in (t.casefold() for t in out):
            out.append(tag)
    return out


def join(tags):
    return "; ".join(tags)


def has(tags, tag):
    """Trägt der Titel den Tag oder einen darunter?"""
    tag = tidy(tag).casefold()
    return any(t.casefold() == tag or t.casefold().startswith(tag + "/") for t in tags)


def add(tags, tag):
    """Mit dem Untertag kommt auch die Gruppe dazu."""
    tag = tidy(tag)
    parts = tag.split("/")
    for one in dict.fromkeys((parts[0], tag)):
        if one.casefold() not in (t.casefold() for t in tags):
            tags = [*tags, one]
    return tags


def remove(tags, tag):
    """Entfernt den Tag samt allem darunter."""
    tag = tidy(tag).casefold()
    return [t for t in tags if t.casefold() != tag and not t.casefold().startswith(tag + "/")]


def parse_genre(text):
    """Eingabe „Braindance Techno“ -> „Braindance/Techno“; ohne bekannte Gruppe eine eigene Gruppe."""
    text = clean(text)
    for group in GROUPS:
        if text.casefold() == group.casefold():
            return group
        if text.casefold().startswith(group.casefold() + " "):
            rest = text[len(group) + 1:].strip()
            return f"{group}/{next((s for s in SUBS if s.casefold() == rest.casefold()), rest)}"
    return text


def short(text):
    """„Breakcore New, Rundown 05 · Doppelt“; bei bloßen Mixen genügt „Rundown 05“, der Name sagt schon die Gruppe."""
    groups, mixes = {}, set()
    for tag in split(text):
        group, _sep, sub = tag.partition("/")
        subs = groups.setdefault(group, [])
        if sub:
            subs.append(sub.split("/")[-1])
            if "/" in sub:
                mixes.add(subs[-1])
    return " · ".join(", ".join(s) if s and mixes.issuperset(s) else f"{g} {', '.join(s)}".strip() for g, s in groups.items())


def chosen(tags, want):
    """Gehört der Titel in die Auswahl `want`? Eine ganze Gruppe zeigt keine B-Sides, und Doppelte oder
    Aussortierte gibt es nur unter ihrem eigenen Namen."""
    if not has(tags, want):
        return False
    if want not in ASIDE and any(has(tags, a) for a in ASIDE):
        return False
    return "/" in want or not has(tags, want + "/B-Sides")


# ---------- Alte Kommentare ----------
_NUMBERS = {w: i for i, w in enumerate(
    "one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen "
    "eighteen nineteen twenty".split(), 1)}
_SERIES = re.compile(r"\b(?:(breakcore)\s+(rundown)|(braindance)\s+(roundup))\s+(\w+)", re.I)
_OWN = {"harshnoise": "Harshnoise", "harsh noise": "Harshnoise", "hiphop": "HipHop", "jungle": "Jungle",
        "micromusic": "Micromusic", "noise": "Noise", "speedcore": "Speedcore", "hardcore": "Hardcore",
        "liquid dnb": "Liquid DNB"}
# Nur diese Zusätze werden Genres; Notizen wie „mag ich nicht“ sollen keine Tags werden
_GENRES = {w.casefold(): w for w in (
    "Acid", "Ambient", "Bloody Fist", "Chiptune", "Dancecore", "Dub", "Glitch", "Hardcore", "Harshnoise", "IDM", "Jungle",
    "Mashcore", "Nasenbluten", "Noise", "Oldschool", "Speedcore", "Techno")}
_GENRES.update({"intro": "Intros", "intros": "Intros", "intermission": "Intros", "intermissions": "Intros", "aphex": "AFX",
                "afx": "AFX", "drumandbass": "Drum and Bass", "trap": "Trap", "trap party": "Trap"})
_FILLER = {"all", "2", "20", "202"}  # „Braindance 202“: vom alten ID3v1-Feld abgeschnitten


def from_comment(text):
    """Was aus einem alten Kommentar würde: (Tags, sicher?). Ohne Tags bleibt es ein gewöhnlicher Kommentar."""
    text = " ".join((text or "").replace("\0", " ").split())
    low = text.casefold()
    if not low or "http" in low or "www." in low:
        return [], True
    if re.search(r"\b(kein|not|nicht)\s+(braindance|breakcore)\b", low):
        return [], False
    if low == "breakcore rundown 23 oder 22 oder so":  # laut Traktor-Playlist war es 21
        return add([], "Breakcore/Mixed/Rundown 21"), False
    low = " ".join(re.sub(r"\b20\d\d\b", " ", low).split())  # die Jahreszahl bedeutet nichts mehr
    if not low:
        return [], True
    series = list(_SERIES.finditer(text))
    if series:
        tags = []
        for m in series:
            group, name, number = (m[1] or m[3]).capitalize(), (m[2] or m[4]).capitalize(), m[5].casefold()
            number = _NUMBERS.get(number) or (int(number) if number.isdecimal() else None)
            if number is None:
                return [], False
            tags = add(tags, f"{group}/Mixed/{name} {number}")
        rest = _SERIES.sub("", low).strip(" +,")
        if "doppelt" in rest or "double" in rest:
            tags = add(tags, DOUBLE)
        return tags, not rest
    if m := re.search(r"\ba loveletter to (harshnoise|micromusic)\b", low):
        name = m[1].capitalize()
        return add([], f"{name}/Mixed/A Loveletter to {name}"), False
    if re.search(r"\b(double|quadrup+le?)\b", low):
        # „double?“ und „vermutlich double“ sind Fragen, kein Urteil
        return [DOUBLE], bool(re.fullmatch(r"(removed,? *)?double(,? *removed)?", low))
    if re.match(r"removed\b", low) or low == "not good enough":
        return [REJECTED], False
    groups = [g for g in GROUPS if re.search(rf"\b{g.casefold()}\b", low)]
    if not groups:
        words = [w.strip() for w in low.split(",")]
        rest = [w for w in words if w not in _OWN and w != "b-sides"]
        first = re.sub(r"\s+(all|b-sides)\b", "", low).strip()
        if first in _OWN:
            tag = _OWN[first]
            tags = add([], tag + "/B-Sides" if "b-sides" in low else tag)
            return tags, True
        if rest:
            return [], True
        tags = []
        for w in words:
            if w in _OWN:
                tags = add(tags, _OWN[w] + ("/B-Sides" if "b-sides" in words else ""))
        return tags, False
    tags, sure = [], True
    left = low
    for g in groups:
        tags = add(tags, g)
        left = re.sub(rf"\b{g.casefold()}\b", ",", left)
    if " oder " in low or "?" in low:
        sure = False
        left = left.replace(" oder ", " , ").replace("?", " ")
    if "b-sides" in left or "b-side" in left:
        left = re.sub(r"b-sides?", ",", left)
        for g in groups:
            tags = add(tags, g + "/B-Sides")
    for word in left.split(","):
        word = word.strip(" -.")
        if not word or word in _FILLER:
            continue
        sure = False
        if len(groups) == 1 and word in _GENRES:
            tags = add(tags, f"{groups[0]}/{_GENRES[word]}")
    return tags, sure


@lru_cache(maxsize=4096)
def _from_old(comment):
    return join(from_comment(comment)[0])


def effective(text, comment):
    """Was gilt: das eigene Feld der Datei, sonst das, was der alte Kommentar bedeutet."""
    return text or _from_old(comment or "")


def of(track):
    return effective(track.get("djtags"), track.get("old_comment"))


def to_write(track, tags):
    """Text für die Datei. „Alles entfernt“ muss stehen bleiben, sonst käme der alte Kommentar zurück."""
    return join(tags) or (NONE if _from_old(track.get("old_comment") or "") else "")
