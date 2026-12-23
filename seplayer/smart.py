"""Schlaue Listen: Regeln statt fester Titel, dazu „Mein Radio“. Ohne Oberfläche."""
import json
import os
import random
import time
from dataclasses import asdict, dataclass, fields

from . import djtags
from . import state as statelib
from .plays import DAY, song_key

FILE = "smart_lists.json"
HEARD = {"": "egal", "month": "seit einem Monat nicht", "half": "seit einem halben Jahr nicht",
         "year": "seit einem Jahr nicht", "never": "noch nie"}
AGO = {"month": 30, "half": 182, "year": 365}
ORDERS = {"random": "bunt gemischt", "top": "das Meistgehörte zuerst", "rated": "zuletzt Bewertetes zuerst"}
RADIO, REST = 60, 14           # Titel je Start; Tage, die ein Titel danach Pause hat
SHORT, LONG = 60, 15 * 60      # Sekunden: Intros und ganze Mixe spielt das Radio nicht


@dataclass
class Rule:
    name: str
    low: int = 4               # Sterne von
    high: int = 5              # bis; 0 bis 0 heißt unbewertet
    words: str = ""            # Genres oder DJ-Tags, mit Komma: eines genügt
    first: int = 0             # Jahr von
    last: int = 0              # bis
    heard: str = ""            # HEARD
    order: str = "random"      # ORDERS
    limit: int = 100
    key: str = ""


PRESETS = (Rule("Lange nicht gehört", heard="half", key="p:long"), Rule("Fünf Sterne", low=5, key="p:best"),
           Rule("Meistgehört", low=0, order="top", key="p:top"), Rule("Zuletzt gut bewertet", order="rated", key="p:rated"),
           Rule("Noch zu bewerten", low=0, high=0, key="p:open"))


def _path():
    return os.path.join(statelib.config_dir(), FILE)


def load():
    try:
        with open(_path(), encoding="utf-8") as fh:
            known = {f.name: type(f.default) for f in fields(Rule) if f.name != "name"} | {"name": str}
            return [Rule(**{k: v for k, v in r.items() if type(v) is known.get(k)}) for r in json.load(fh)["lists"]]
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return []


def save(rules):
    path = _path()
    try:
        with open(path + ".tmp", "w", encoding="utf-8") as fh:
            json.dump({"lists": [asdict(r) for r in rules]}, fh, ensure_ascii=False, indent=1)
        os.replace(path + ".tmp", path)
        return True
    except OSError:
        return False


def describe(rule):
    stars = "unbewertet" if rule.high == 0 else f"{rule.low} Sterne" if rule.low == rule.high else \
        f"ab {rule.low} Sternen" if rule.low and rule.high == 5 else f"{rule.low} bis {rule.high} Sterne" if rule.low else ""
    years = f"{rule.first} bis {rule.last}" if rule.first and rule.last else f"ab {rule.first}" if rule.first else \
        f"bis {rule.last}" if rule.last else ""
    heard = {"never": "noch nie gehört", "": ""}.get(rule.heard, HEARD[rule.heard] + " gehört")
    return ", ".join(filter(None, (stars, rule.words, years, heard, ORDERS[rule.order], f"höchstens {rule.limit} Titel")))


def _year(text):
    text = str(text or "")[:4]
    return int(text) if text.isdecimal() else 0


def _usable(facts):
    tags = djtags.split(djtags.of(facts))
    return tags if not any(djtags.has(tags, a) for a in djtags.ASIDE) else None


def pick(rule, files, heard, now=None, rng=random):
    """[Pfad]. `files`: {Pfad: Angaben aus check.read}, `heard`: plays.Store.heard()"""
    now, out = now or time.time(), []
    words = [w.strip().casefold() for w in rule.words.split(",") if w.strip()]
    for path, f in files.items():
        if not rule.low <= (f["rating"] or 0) <= rule.high:
            continue
        year = _year(f["year"])
        if (rule.first and year < rule.first) or (rule.last and not 0 < year <= rule.last):
            continue
        tags = _usable(f)
        if tags is None:
            continue
        if words:
            text = f"{f['genre'] or ''}; {djtags.join(tags)} ".casefold().replace("/", " ")
            if not any(w in text for w in words):
                continue
        last, count = heard.get(song_key(f["artist"], f["title"]), (0, 0))
        if (rule.heard == "never" and count) or (rule.heard in AGO and last > now - AGO[rule.heard] * DAY):
            continue
        if (rule.order == "top" and not count) or (rule.order == "rated" and not f["rated"]):
            continue
        out.append((path, count, f["rated"] or ""))
    rng.shuffle(out)
    if rule.order == "top":
        out.sort(key=lambda x: -x[1])
    elif rule.order == "rated":
        out.sort(key=lambda x: x[2], reverse=True)
    return [p for p, _count, _rated in out[:rule.limit]]


def radio(files, heard, now=None, rng=random, count=RADIO):
    """Gute Titel, die länger nicht liefen; fünf Sterne öfter als vier, nie zweimal hintereinander derselbe Künstler."""
    now = now or time.time()
    good = [(p, f) for p, f in files.items() if (f["rating"] or 0) >= 4 and SHORT <= (f["duration"] or 0) <= LONG
            and _usable(f) is not None]
    rested = [x for x in good if heard.get(song_key(x[1]["artist"], x[1]["title"]), (0, 0))[0] < now - REST * DAY]
    pool = sorted(rested or good, key=lambda x: rng.random() ** (1 / (3 if x[1]["rating"] == 5 else 1)), reverse=True)
    out, wait, before = [], [], None
    for path, f in pool:
        artist = f["artist"].casefold()
        later = next((w for w in wait if w[1] != before), None)
        if later:
            wait.remove(later)
            out.append(later[0])
            before = later[1]
        if artist == before:
            wait.append((path, artist))
        else:
            out.append(path)
            before = artist
        if len(out) >= count:
            break
    return (out or [p for p, _f in pool])[:count]
