"""Was fehlt von einem Label? Alle seine Veröffentlichungen laut MusicBrainz und Discogs, verglichen über Katalognummer und Titel.
Ohne Oberfläche; hinaus gehen nur Labelnamen."""
import json
import os
import re
import sqlite3
from collections import Counter
from dataclasses import asdict, dataclass, field
from datetime import date

from . import state as statelib
from .check import norm
from .discogs import _NUMBER, OTHER, Discogs, kind_of
from .missing import _TOGETHER, Artist, Busy, MusicBrainz, Owned, Release, spellings

DB_FILE = "labels.sqlite"
FOLDERS = {"label", "labels"}     # „#Label“: darin liegt je Label ein Ordner
CANDIDATES = 4                    # gleichnamige Labels, die angesehen werden
MOST = 6000                       # so viele Ausgaben höchstens, große Labels haben Tausende
_WORDS = re.compile(r"\b(records?|recordings?|rekords?|rec|label|netlabel|netaudio|music|musik)\b", re.I)
_FORMATS = {"", "lp", "cd", "ep", "digital", "digi", "d", "dl", "da", "dd", "p", "t", "s", "r", "cdp", "cds", "cdr", "mc", "cass",
            "vinyl", "v", "mp", "web", "file", "k", "box", "dlp"}
_PARTS = re.compile(r"[^\W_]+")
_NUMBERED = re.compile(r"(.*?)(\d+)([^\W\d_]{0,8})")
_VARIOUS = {"various", "variousartists", "va", "verschiedene", "diverse"}


@dataclass
class Record:
    """Eine Platte des Labels mit den Katalognummern aller ihrer Ausgaben."""
    id: str
    title: str
    artist: str
    kind: str
    extra: list
    day: str
    codes: list = field(default_factory=list)
    twin: str = ""      # dieselbe bei Discogs
    image: str = ""     # Adresse eines kleinen Covers, falls bekannt

    def release(self):
        return Release(self.id, self.title, self.kind, self.extra, self.day)


@dataclass
class Label:
    """Was die Datenbanken über das Label wissen. `ids` leer: nicht gefunden oder nicht sicher dasselbe."""
    day: str
    ids: dict = field(default_factory=dict)      # {Quelle: Nummer}
    records: list = field(default_factory=list)
    asked: list = field(default_factory=list)    # Quellen, die geantwortet haben


def label_folder(path, root):
    """Der Ordner des Labels, in dem `path` liegt (oder der es selbst ist), sonst None."""
    if not path or not root:
        return None
    path, root = os.path.normpath(path), os.path.normpath(root)
    try:
        parts = os.path.relpath(path, root).split(os.sep)
    except ValueError:      # anderes Laufwerk
        return None
    return os.path.join(root, *parts[:2]) if len(parts) > 1 and norm(parts[0]) in FOLDERS else None


def label_name(folder):
    """Name zum Suchen: ohne Klammern, „µ“ schreibt sich dort „Mu“."""
    name = re.sub(r"[\[(][^\])]*[\])]", " ", os.path.basename(folder)).replace("`", "'")
    name = re.sub(r"[µμ]", "Mu", name).strip(" !")
    return " ".join(name.split()) or os.path.basename(folder)


def core(name):
    """Zum Vergleichen: „Klein Records“ ist „Klein“."""
    return norm(_WORDS.sub(" ", _NUMBER.sub("", re.sub(r"[µμ]", "Mu", name)))) or norm(name)


# ---------- Katalognummern ----------

def _codes(text, whole):
    """{(Kürzel, Nummer, Zusatz)}. `whole`: der Text ist eine Katalognummer, sonst wird in einem Ordnernamen danach gesucht."""
    parts, out = [p.casefold() for p in _PARTS.findall(re.sub("[¹²³]", "", text).replace("µ", "u"))], set()
    for i, part in enumerate(parts):
        m = _NUMBERED.fullmatch(part)
        if not m:
            continue
        end = m[3] or (parts[i + 1] if i + 1 < len(parts) and parts[i + 1].isalpha() and parts[i + 1] in _FORMATS else "")
        end = "" if end in _FORMATS else end
        for back in ((i,) if whole else range(0, min(i, 3) + 1)):
            letters = "".join(parts[i - back:i]) + m[1]
            if any(c.isalpha() for c in letters):
                out.add((letters, int(m[2]), end))
    return out


def codes_of(catalog):
    return _codes(catalog, True)


def codes_in(folder):
    return _codes(folder, False)


def shown_code(record, series=()):
    """Katalognummer zum Zeigen: am liebsten die aus einer gesammelten Reihe."""
    return next((c for c in record.codes if any(k[0] in series for k in codes_of(c))), record.codes[0] if record.codes else "")


def _order(record, series):
    """Zum Sortieren: Reihe, dann Nummer; ohne Nummer zuletzt."""
    return (*min(codes_of(shown_code(record, series)), default=("~", 0, "")), record.title.casefold())


# ---------- Abfragen ----------

def _gather(rows):
    """Ausgaben zu Platten zusammenfassen. `rows`: [(Gruppe, Record)]"""
    out = {}
    for group, r in rows:
        old = out.get(group)
        if not old:
            out[group] = r
            continue
        old.codes += [c for c in r.codes if c not in old.codes]
        old.day = min((d for d in (old.day, r.day) if d), default="")
        old.image = old.image or r.image
        if old.kind == "Single" and r.kind in ("Album", "EP"):
            old.kind = r.kind
    return list(out.values())


class LabelMB(MusicBrainz):
    def candidates(self, name):
        text = name.replace("\\", " ").replace('"', " ")
        bare = " ".join(_WORDS.sub(" ", text).split()) or text
        data = self._get("label", query=" OR ".join(f'label:"{t}" OR alias:"{t}"' for t in dict.fromkeys((text, bare))), limit=25)
        return [x["id"] for x in data.get("labels") or [] if core(name) in {
            core(x.get("name") or ""), *(core(a.get("name") or "") for a in x.get("aliases") or ())}][:CANDIDATES]

    def records(self, label):
        rows, offset = [], 0
        while offset < MOST:
            data = self._get("release", label=label, inc="labels release-groups artist-credits", limit=100, offset=offset)
            for r in data.get("releases") or []:
                group = r.get("release-group") or {}
                if r.get("status") in ("Bootleg", "Pseudo-Release") or not group.get("id"):
                    continue
                codes = [x["catalog-number"] for x in r.get("label-info") or ()
                         if x.get("catalog-number") and (x.get("label") or {}).get("id") == label and x["catalog-number"] != "[none]"]
                artist = "".join((c.get("name") or "") + (c.get("joinphrase") or "") for c in r.get("artist-credit") or ())
                rows.append((group["id"], Record(group["id"], group.get("title") or r["title"], artist, group.get("primary-type") or "",
                                                 list(group.get("secondary-types") or ()), r.get("date") or "", codes)))
            offset += 100
            if offset >= (data.get("release-count") or 0):
                break
            if self.stopped():
                raise Busy("angehalten")
        return _gather(rows)


class LabelDiscogs(Discogs):
    waits = (3, 6, 12, 20)

    def candidates(self, name):
        data = self._get("database/search", q=name, type="label", per_page=50)
        return [str(x["id"]) for x in data.get("results") or [] if core(x.get("title") or "") == core(name)][:CANDIDATES]

    def records(self, label):
        rows = []
        for page in range(1, MOST // 100 + 1):
            data = self._get(f"labels/{label}/releases", per_page=100, page=page)
            for r in data.get("releases") or []:
                form = r.get("format") or ""
                kind, extra = kind_of(form.split(","), r.get("title") or "")
                if not r.get("title") or re.search(r"\b(Unofficial|Promo|TP)\b", form) or kind == OTHER and not re.search(r"\bComp\b", form):
                    continue
                artist = ", ".join(_NUMBER.sub("", a).strip() for a in (r.get("artist") or "").split(", "))
                code = r.get("catno") or ""
                codes = [] if code.lower() in ("none", "") else [c.strip() for c in code.split(",") if c.strip()]
                thumb = r.get("thumb") or ""
                rows.append((norm(artist) + "|" + norm(r["title"]), Record(
                    f"d:release/{r['id']}", r["title"], artist, "Compilation" if kind == OTHER else kind, extra, str(r.get("year") or "").strip("0"),
                    codes, image=thumb if "spacer.gif" not in thumb else "")))
            if page >= ((data.get("pagination") or {}).get("pages") or 1):
                break
            if self.stopped():
                raise Busy("angehalten")
        return _gather(rows)


def look_up(service, name, mine, trusted=False):
    """(Nummer, Platten) des Labels, von dem hier am meisten liegt. `mine`: Mine; („“, []): keines sicher.
    `trusted`: Der Nutzer hat den Namen selbst angegeben, dann zählt notfalls das größte."""
    best, most = ("", []), 0
    for label in service.candidates(name):
        records = service.records(label)
        hits = sum(mine.has(r) for r in records) or (len(records) / MOST / 10 if trusted else 0)
        if hits > most:
            best, most = (label, records), hits
        if hits and hits * 2 >= len(mine.names):
            break      # das ist es, die anderen kosten nur Zeit
    return best


def merge(first, second):
    """Was MusicBrainz kennt, kommt von dort; von Discogs das Übrige."""
    out, by_code, by_name = list(first), {}, {}
    for r in first:
        for code in r.codes:
            for c in codes_of(code):
                by_code.setdefault(c, r)
        by_name.setdefault(norm(r.title), []).append(r)
    for r in second:
        who = norm(r.artist)
        same = next((x for x in by_name.get(norm(r.title), ()) if _same_artist(norm(x.artist), who)), None) or \
            next((by_code[c] for code in r.codes for c in codes_of(code) if c in by_code), None)
        if same:
            same.twin, same.image = same.twin or r.id, same.image or r.image
            same.codes += [c for c in r.codes if c not in same.codes]
        else:
            out.append(r)
    return out


def _same_artist(a, b):
    return a == b or a in b or b in a or a in _VARIOUS and b in _VARIOUS


# ---------- Vergleichen ----------

class Mine:
    """Was hier liegt: die Ordner des Labels, dazu die ganze übrige Sammlung."""

    def __init__(self, folders, artists=None, everywhere=()):
        """`folders`: Namen der Alben im Ordner des Labels, `artists`: {Schlüssel: missing.Artist}, `everywhere`: Namen aller Alben."""
        self.names, self.artists = [norm(f) for f in folders], artists or {}
        self.found = [codes_in(f) for f in folders]
        self.codes = set().union(*self.found)
        self.spelled = [Owned(Artist("", "", 0, {re.split(r"\s+-\s*|\s*-\s+", f)[-1]})) for f in folders]
        self.everywhere = {norm(f) for f in everywhere}
        self._owned = {}

    def series(self, records):
        """Kürzel, die der Nutzer sammelt: „labcd“, wenn dort „LAB CD 104“ und weitere liegen. Ein Einzelstück ist keine Reihe."""
        known = {c for r in records for code in r.codes for c in codes_of(code)}
        count = Counter(letters for found in self.found for letters in {c[0] for c in found & known})
        return {letters for letters, n in count.items() if n > 1 and n * 20 >= len(self.names)} or set(count)

    def has(self, record):
        """Liegt sie im Ordner des Labels?"""
        if any(c in self.codes for code in record.codes for c in codes_of(code)):
            return True
        title, artist = norm(record.title), norm(record.artist)
        if artist in _VARIOUS:
            return len(title) >= 6 and any(title in n for n in self.names)
        if not artist or not title:
            return False
        near = [i for i, n in enumerate(self.names) if artist in n]
        if any(title in self.names[i].replace(artist, "", 1) for i in near):
            return True
        forms = spellings(record.title, record.artist) if near else ()
        return any(self.spelled[i].like(forms) for i in near)

    def elsewhere(self, record):
        """Liegt sie woanders in der Sammlung, etwa beim Künstler?"""
        artist = norm(record.artist)
        if artist in _VARIOUS:
            title = norm(record.title)
            return len(title) >= 8 and any(title in n for n in self.everywhere)
        for key in {artist, *(norm(p) for p in _TOGETHER.split(record.artist))} & self.artists.keys():
            if key not in self._owned:
                self._owned[key] = Owned(self.artists[key])
            owned = self._owned[key]
            if owned.has(record.title) or record.kind == "Single" and owned.has_songs(record.title):
                return True
        return False


def split(label, mine):
    """(im Ordner, woanders, fehlt in den gesammelten Reihen, übrige), jeweils nach Katalognummer."""
    series = mine.series(label.records)
    records = sorted(label.records, key=lambda r: _order(r, series))
    here, there, lost, rest = [], [], [], []
    for r in records:
        if mine.has(r):
            here.append(r)
        elif mine.elsewhere(r):
            there.append(r)
        else:
            inside = not series or any(c[0] in series for code in r.codes for c in codes_of(code))
            (lost if inside else rest).append(r)
    return here, there, lost, rest


# ---------- Merken ----------

class Store:
    """Jeder Thread öffnet seinen eigenen."""

    def __init__(self):
        self.db = sqlite3.connect(os.path.join(statelib.config_dir(), DB_FILE), timeout=5)
        self.db.execute("CREATE TABLE IF NOT EXISTS labels (key TEXT PRIMARY KEY, data TEXT)")
        self.db.execute("CREATE TABLE IF NOT EXISTS names (key TEXT PRIMARY KEY, name TEXT)")

    def load(self, key):
        row = self.db.execute("SELECT data FROM labels WHERE key=?", (key,)).fetchone()
        try:
            data = json.loads(row[0])
            return Label(data["day"], data["ids"], [Record(**r) for r in data["records"]], data["asked"])
        except (TypeError, ValueError, KeyError):
            return None

    def save(self, key, label):
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO labels VALUES (?,?)", (key, json.dumps(asdict(label), ensure_ascii=False)))

    def name(self, key):
        """Vom Nutzer angegebener Name zum Suchen oder „“."""
        row = self.db.execute("SELECT name FROM names WHERE key=?", (key,)).fetchone()
        return row[0] if row else ""

    def set_name(self, key, name):
        with self.db:
            self.db.execute("DELETE FROM labels WHERE key=?", (key,))
            if name:
                self.db.execute("INSERT OR REPLACE INTO names VALUES (?,?)", (key, name))
            else:
                self.db.execute("DELETE FROM names WHERE key=?", (key,))

    def close(self):
        self.db.close()


def today():
    return date.today().isoformat()
