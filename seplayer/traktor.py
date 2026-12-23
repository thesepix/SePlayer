"""Sterne mit Traktors collection.nml abgleichen, ohne Oberfläche. Übernommen aus dem Werkzeug SeNMLsync.

Drei Schritte: `plan` vergleicht nur und ändert nichts. Die Sterne für die Musikdateien schreibt danach der Aufrufer auf
seinem normalen Weg. `finish` schreibt zuletzt die NML und merkt sich erst dann den gemeinsamen Stand: Ginge etwas
schief, hielte der nächste Lauf sonst die alten Werte der NML für neue aus Traktor."""
import contextlib
import glob
import gzip
import html
import os
import re
import shutil
import sqlite3
import tempfile
import time
from collections import Counter
from dataclasses import dataclass, field
from datetime import date

from . import state as statelib
from . import tags as taglib

DB_FILE = "traktor.sqlite"
BACKUP_DIR = "traktor_sicherung"
BACKUPS = 8          # so viele der neuesten Sicherungen bleiben, dazu die allererste
MANY_REMOVED = 20    # so viele Sterne nimmt der Hintergrundlauf nicht ohne Rückfrage weg
NO_RATING = (".m4a", ".m4b", ".mp4", ".aac", ".wma")  # dafür kann SePlayer keine Sterne schreiben

SAME, TO_NML, TO_FILE, SCALE, CONFLICT = "gleich", "nach Traktor", "in die Datei", "Skala", "Konflikt"
MISSING, UNREADABLE, UNSUPPORTED = "fehlt", "nicht lesbar", "Format"


class TraktorError(Exception):
    """Satz für den Nutzer."""


# ---------- NML ----------

_ENTRY = re.compile(r"<ENTRY\b.*?</ENTRY>", re.S)
# in Attributwerten darf ein „>“ stehen: Anführungszeichen beachten
_LOCATION = re.compile(r'<LOCATION\b((?:[^>"]|"[^"]*")*)>')
_INFO = re.compile(r'<INFO\b((?:[^>"/]|"[^"]*"|/(?!>))*)(/?)>')
_ATTR = re.compile(r'([A-Za-z_][\w\-]*)="([^"]*)"')
_RANKING = re.compile(r'(\sRANKING=")([^"]*)(")')


@dataclass
class Entry:
    path: str
    ranking: int | None
    info: tuple | None  # Anfang und Ende von <INFO …> im Text
    end: int
    imported: tuple = ()  # (Jahr, Monat, Tag)


def _day(text):
    """„2026/1/9“ oder „2026-01-09“ -> (2026, 1, 9); () bei Unfug."""
    try:
        year, month, day = map(int, re.split("[-/]", text[:10]))
        return year, month, day
    except ValueError:
        return ()


def _attrs(text):
    return {k: html.unescape(v) for k, v in _ATTR.findall(text)}


class Collection:
    """Geändert werden nur die RANKING-Werte, alles andere bleibt Byte für Byte, wie Traktor es geschrieben hat."""

    def __init__(self, path):
        self.path = path
        try:
            self.signature = signature(path)
            with open(path, "rb") as fh:
                self.text = fh.read().decode("utf-8")
        except OSError as exc:
            raise TraktorError(f"Die Traktor-Sammlung ist nicht lesbar: {exc}") from exc
        except UnicodeDecodeError as exc:
            raise TraktorError("Die Traktor-Sammlung hat ein unbekanntes Format.") from exc
        self.entries = []
        start = self.text.find("<COLLECTION")
        end = self.text.find("</COLLECTION>", start)
        if start < 0 or end < 0:
            raise TraktorError("Das ist keine Traktor-Sammlung (collection.nml).")
        for m in _ENTRY.finditer(self.text, start, end):
            place = _LOCATION.search(m[0])
            a = _attrs(place[1]) if place else {}
            if "FILE" not in a:
                continue  # etwa Streaming-Titel
            info, ranking, about = _INFO.search(m[0]), None, {}
            if info:
                about = _attrs(info[1])
                try:
                    ranking = int(float(about["RANKING"]))
                except (KeyError, ValueError):
                    pass
            self.entries.append(Entry(a.get("VOLUME", "") + a.get("DIR", "").replace("/:", os.sep) + a["FILE"], ranking,
                                      (m.start() + info.start(), m.start() + info.end()) if info else None, m.end(),
                                      _day(about.get("IMPORT_DATE", ""))))

    def by_path(self):
        """Eine Datei kann mehrmals in der Sammlung stehen."""
        out = {}
        for e in self.entries:
            out.setdefault(e.path, []).append(e)
        return out

    def render(self, changes):
        """`changes`: [(Eintrag, neuer RANKING-Wert)] -> die ganze Datei als Bytes."""
        edits = []
        for e, value in changes:
            if e.info is None:
                at = e.end - len("</ENTRY>")
                edits.append((at, at, f'<INFO RANKING="{value}"></INFO>\n'))
                continue
            tag = self.text[slice(*e.info)]
            if _RANKING.search(tag):
                new = _RANKING.sub(lambda m, value=value: f"{m[1]}{value}{m[3]}", tag, count=1)
            else:
                at = _INFO.match(tag).end(1)
                new = f'{tag[:at]} RANKING="{value}"{tag[at:]}'
            edits.append((*e.info, new))
        out, pos = [], 0
        for start, end, new in sorted(edits):
            out += (self.text[pos:start], new)
            pos = end
        return "".join((*out, self.text[pos:])).encode("utf-8")


def signature(path):
    st = os.stat(path)
    return st.st_mtime_ns, st.st_size


# ---------- Traktor selbst ----------

def _documents():
    home = os.path.expanduser("~")
    found = [os.path.join(home, *parts, name) for parts in ((), ("OneDrive",), ("OneDrive - Personal",))
             for name in ("Documents", "Dokumente")]
    if os.name == "nt":
        import ctypes
        buf = ctypes.create_unicode_buffer(260)
        if ctypes.windll.shell32.SHGetFolderPathW(None, 5, None, 0, buf) == 0 and buf.value:
            found.insert(0, buf.value)
    return found


def find_collection():
    """Die neueste Sammlung; jede Traktor-Version legt einen eigenen Ordner an."""
    found = {os.path.normcase(p): p for d in _documents()
             for p in glob.glob(os.path.join(glob.escape(d), "Native Instruments", "Traktor*", "collection.nml"))}
    return max(found.values(), key=os.path.getmtime, default="")


def _processes():
    if os.name == "nt":  # ohne „tasklist“: das ließe jedes Mal kurz ein schwarzes Fenster aufgehen
        import ctypes
        from ctypes import wintypes

        class Process(ctypes.Structure):
            _fields_ = [("size", wintypes.DWORD), ("usage", wintypes.DWORD), ("pid", wintypes.DWORD),
                        ("heap", ctypes.c_size_t), ("module", wintypes.DWORD), ("threads", wintypes.DWORD),
                        ("parent", wintypes.DWORD), ("priority", wintypes.LONG), ("flags", wintypes.DWORD),
                        ("name", wintypes.WCHAR * 260)]
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
        kernel.CreateToolhelp32Snapshot.argtypes = wintypes.DWORD, wintypes.DWORD
        for call in (kernel.Process32FirstW, kernel.Process32NextW):
            call.argtypes = wintypes.HANDLE, ctypes.POINTER(Process)
        kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
        snap = kernel.CreateToolhelp32Snapshot(2, 0)
        if snap is None or snap == wintypes.HANDLE(-1).value:
            raise OSError(ctypes.get_last_error())
        try:
            entry, names = Process(size=ctypes.sizeof(Process)), []
            more = kernel.Process32FirstW(snap, ctypes.byref(entry))
            while more:
                names.append(entry.name)
                more = kernel.Process32NextW(snap, ctypes.byref(entry))
            if not names:
                raise OSError("keine Prozesse")
            return names
        finally:
            kernel.CloseHandle(snap)
    import subprocess
    done = subprocess.run(["ps", "-axo", "comm="], capture_output=True, text=True, errors="replace", check=True)
    return [os.path.basename(line.strip()) for line in done.stdout.splitlines()]


# „Traktor.exe“, „Traktor Pro 4.exe“, aber nicht die Treiber der Controller („Traktor Kontrol …“)
_PROGRAM = re.compile(r"traktor( pro| dj)?( ?\d+)?(\.exe)?$", re.I)


def is_running():
    """Lässt es sich nicht feststellen, gilt Traktor als offen: lieber nichts schreiben."""
    try:
        return any(_PROGRAM.match(name) for name in _processes())
    except Exception:
        return True


# ---------- Gemerkter Stand ----------

class Memory:
    """Sterne, auf die sich Datei und Traktor zuletzt geeinigt haben (`base`), und was zuletzt in der Datei stand."""

    def __init__(self):
        self.db = sqlite3.connect(os.path.join(statelib.config_dir(), DB_FILE), timeout=5)
        self.db.execute("CREATE TABLE IF NOT EXISTS tracks (key TEXT PRIMARY KEY, base INTEGER, mtime INTEGER, "
                        "size INTEGER, stars INTEGER)")
        self.db.execute("CREATE TABLE IF NOT EXISTS info (key TEXT PRIMARY KEY, value TEXT)")

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        self.db.close()  # was nicht festgeschrieben ist, verfällt

    def info(self, key):
        return next((v for (v,) in self.db.execute("SELECT value FROM info WHERE key=?", (key,))), "")

    def all(self):
        return {k: rest for k, *rest in self.db.execute("SELECT key, base, mtime, size, stars FROM tracks")}


def _key(path):
    return os.path.normcase(os.path.normpath(path))


def last_run(nml):
    """Wann diese Sammlung zuletzt abgeglichen wurde („2026-12-23 18:05“), sonst leer: dann ist es der erste Lauf."""
    try:
        with Memory() as memory:
            return memory.info("last") if memory.info("nml") == _key(nml) else ""
    except sqlite3.Error:
        return ""


# ---------- Vergleichen ----------

def resolve(here, there, base):
    """Sterne in der Datei, in Traktor und beim letzten Abgleich (None: noch keiner) -> (was tun, Sterne)."""
    if here == there:
        return SAME, here
    if base is None:
        return (TO_FILE, there) if not here else (TO_NML, here)  # beide verschieden: die Datei gilt (Nutzerwunsch)
    if here == base:
        return TO_FILE, there
    if there == base:
        return TO_NML, here
    return CONFLICT, None


@dataclass
class Plan:
    nml: str
    signature: tuple
    first: bool                                   # diese Sammlung wurde noch nie abgeglichen
    counts: Counter = field(default_factory=Counter)
    to_nml: dict = field(default_factory=dict)    # Datei -> Sterne
    scale: dict = field(default_factory=dict)     # Datei -> Sterne: nur der Zahlenwert in Traktor ist falsch
    to_file: dict = field(default_factory=dict)   # Datei -> (Sterne, erst seit dem letzten Abgleich vergeben?)
    seen: dict = field(default_factory=dict)      # Datei -> (mtime, Größe) beim Vergleich
    agreed: dict = field(default_factory=dict)    # Datei -> Sterne, die danach auf beiden Seiten stehen
    conflicts: list = field(default_factory=list)  # (Datei, Sterne dort, Sterne in Traktor)
    both: int = 0                                 # erster Lauf: verschieden bewertet, die Datei hat gewonnen
    echo: int = 0                                 # davon in `to_file`: Traktor hat die Sterne schon selbst hineingeschrieben
    last: tuple = ()                              # Tag des letzten Abgleichs
    newer: list = field(default_factory=list)     # siehe `newer_in_traktor`
    removed: int = 0                              # so oft verschwinden Sterne ganz

    @property
    def changes(self):
        return len(self.to_nml) + len(self.scale) + len(self.to_file)

    def summary(self):
        c = self.counts
        out = [f"{number(sum(c.values()))} Titel in Traktor, {number(c[SAME])} schon gleich."]
        for n, text in ((len(self.to_nml), "× Sterne aus der Datei nach Traktor"
                         + (f" (davon {number(self.both)} verschieden bewertet, die Datei gilt)" if self.both else "")),
                        (len(self.to_file) - self.echo, "× Sterne aus Traktor in die Datei"),
                        (self.echo, "× hat Traktor die Sterne schon in die Datei geschrieben, Datum und Musikserver folgen"),
                        (len(self.scale), "× nur den Zahlenwert in Traktor richtigstellen, die Sterne bleiben"),
                        (self.removed, "× verschwinden dabei Sterne ganz, weil du sie auf einer Seite weggenommen hast"),
                        (len(self.conflicts), "× auf beiden Seiten verschieden geändert: bleibt, wie es ist"),
                        (c[MISSING], "× Datei nicht gefunden, etwa umbenannt oder verschoben: wird übersprungen"),
                        (c[UNREADABLE], "× Datei nicht lesbar: wird übersprungen"),
                        (c[UNSUPPORTED], "× Format ohne Sterne (etwa M4A): wird übersprungen")):
            if n:
                out.append(number(n) + text)
        return "\n".join(out)


def number(n):
    return f"{n:,}".replace(",", ".")


def plan(nml, cancelled=lambda: False, progress=lambda done, total: None):
    """Vergleicht alle Titel, ändert nichts. None, wenn abgebrochen; was schon gelesen ist, muss nicht noch einmal sein."""
    songs, fresh = Collection(nml), {}
    with Memory() as memory:
        known = memory.all()
        mine = memory.info("nml") == _key(nml)  # sonst gehören die gemerkten Sterne zu einer anderen Sammlung
        out = Plan(nml, songs.signature, not mine)
        out.last = _day(memory.info("last")) if mine else ()
        tracks = songs.by_path()
        try:
            for n, (path, entries) in enumerate(tracks.items()):
                if cancelled():
                    return None
                if n % 500 == 0:
                    progress(n, len(tracks))
                out.counts[_compare(out, path, entries, known.get(_key(path)), mine, fresh)] += 1
        finally:
            memory.db.executemany(
                "INSERT INTO tracks (key, mtime, size, stars) VALUES (?,?,?,?) ON CONFLICT(key) DO UPDATE SET "
                "mtime=excluded.mtime, size=excluded.size, stars=excluded.stars", fresh.values())
            memory.db.commit()
    return out


def _compare(out, path, entries, known, mine, fresh):
    if path.lower().endswith(NO_RATING) or not taglib.is_audio_file(path):
        return UNSUPPORTED
    try:
        now = signature(path)
    except OSError:
        return MISSING
    base, *then, here = known or (None, None, None, None)
    if tuple(then) != now or here is None:
        here = taglib.read_rating_or_none(path)
        if here is None:  # nie als „0 Sterne“ behandeln, sonst gingen die aus Traktor verloren
            return UNREADABLE
        fresh[path] = _key(path), *now, here
    base = base if mine else None
    there = taglib.stars_from_255(next((e.ranking for e in entries if e.ranking), 0))
    what, stars = resolve(here, there, base)
    out.seen[path] = now
    if what == CONFLICT:
        out.conflicts.append((path, here, there))
        return what
    out.agreed[path] = stars
    # neu in der Sammlung und gerade erst bearbeitet (sonst etwa ein wiedergefundener Titel mit alten Sternen)
    fresh_here = base is None and out.last and max(entries[0].imported, time.localtime(now[0] / 1e9)[:3]) >= out.last
    if what == SAME and stars != (base or 0) and (base is not None or fresh_here) and _day(taglib.read_marks(path)[0]) <= out.last:
        out.to_file[path] = stars, True
        out.echo += 1
    if what == TO_NML:
        out.to_nml[path] = stars
        out.both += base is None and there > 0
    elif what == TO_FILE:
        out.to_file[path] = stars, base is not None or bool(fresh_here)
    elif stars and any(e.ranking != taglib.STARS_TO_TRAKTOR[stars] for e in entries):
        what, out.scale[path] = SCALE, stars
    out.removed += what in (TO_NML, TO_FILE) and not stars
    return what


def settle(plan, files_win):
    """Der Nutzer hat entschieden, welche Seite bei verschiedenen Änderungen gilt."""
    for path, here, there in plan.conflicts:
        stars = here if files_win else there
        if files_win:
            plan.to_nml[path] = stars
        else:
            plan.to_file[path] = stars, True
        plan.agreed[path] = stars
        plan.counts[CONFLICT] -= 1
        plan.counts[TO_NML if files_win else TO_FILE] += 1
        plan.removed += not stars
    plan.conflicts = []


def newer_in_traktor(plan):
    """Beim allerersten Abgleich galt die Datei. Oft hatte aber der Nutzer später in Traktor bewertet, und ein älteres
    Sternfeld in der Datei hat gewonnen. Aus der Sicherung von damals: [(Datei, Sterne jetzt, in Traktor, ziemlich sicher?)].
    Titel, deren Datei nach dem Eintrag in Traktor geändert wurde, bleiben draußen. Leer, wenn schon entschieden."""
    saved = sorted(glob.glob(os.path.join(glob.escape(os.path.join(statelib.config_dir(), BACKUP_DIR)), "collection-*.nml.gz")))
    with Memory() as memory:
        if plan.first or not saved or memory.info("newer"):
            return []
    with tempfile.TemporaryDirectory(prefix="seplayer_nml_") as tmp:
        copy = os.path.join(tmp, "collection.nml")
        with gzip.open(saved[0], "rb") as src, open(copy, "wb") as dst:
            shutil.copyfileobj(src, dst, 1 << 20)
        old = Collection(copy)
    out, then = [], os.path.getmtime(saved[0])
    for path, entries in old.by_path().items():
        here, raw = plan.agreed.get(path), next((e.ranking for e in entries if e.ranking), 0)
        there = taglib.stars_from_255(raw)
        if not here or not there or here == there or path in plan.to_file or path in plan.to_nml:
            continue
        if plan.seen[path][0] / 1e9 > then:  # seitdem schon neu bewertet
            continue
        start = old.text.rfind("<ENTRY", 0, entries[0].end)
        edited = _day(_attrs(old.text[start:old.text.find(">", start)]).get("MODIFIED_DATE", ""))
        written = time.localtime(plan.seen[path][0] / 1e9)[:3]
        if not edited:
            continue
        days = (date(*edited) - date(*written)).days
        if days >= -1:  # am selben Tag: dann schreibt Traktor selbst in die Datei
            sure = days > 1 or taglib.read_marks(path)[1] == there or raw in (51, 102, 153, 204)
            out.append((path, here, there, sure))
    return out


def use_newer(plan, paths):
    """Für diese Dateien die Sterne aus Traktor nehmen."""
    for path, _here, there, _sure in plan.newer:
        if path in paths:
            plan.to_file[path], plan.to_nml[path], plan.agreed[path] = (there, False), there, there
            plan.scale.pop(path, None)


def newer_decided():
    with Memory() as memory:
        memory.db.execute("INSERT OR REPLACE INTO info VALUES ('newer', 'ja')")
        memory.db.commit()


# ---------- Schreiben ----------

def unchanged(plan, path):
    """Steht in der Datei noch, was verglichen wurde? Inzwischen kann der Nutzer sie bewertet haben."""
    try:
        return signature(path) == plan.seen[path]
    except OSError:
        return False


def finish(plan, written, running=is_running):
    """NML schreiben und den Stand merken. `written`: Dateien aus `to_file`, die ihre Sterne bekommen haben."""
    changes = {**plan.to_nml, **plan.scale}
    if changes:
        songs = Collection(plan.nml)
        if songs.signature != plan.signature:
            raise TraktorError("Die Traktor-Sammlung wurde gerade geändert.")
        tracks = songs.by_path()
        data = songs.render([(e, taglib.STARS_TO_TRAKTOR.get(stars, 0)) for path, stars in changes.items()
                             for e in tracks[path]])
        try:
            _replace(plan, data, running)
        except OSError as exc:
            raise TraktorError(f"Die Traktor-Sammlung ließ sich nicht schreiben: {exc}") from exc
    with Memory() as memory:
        if memory.info("nml") != _key(plan.nml):
            memory.db.execute("UPDATE tracks SET base=NULL")
        done = [(_key(p), stars) for p, stars in plan.agreed.items() if p not in plan.to_file or p in written]
        memory.db.executemany("INSERT INTO tracks (key, base) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET "
                              "base=excluded.base", done)
        memory.db.executemany("INSERT OR REPLACE INTO info VALUES (?,?)",
                              (("nml", _key(plan.nml)), ("last", time.strftime("%Y-%m-%d %H:%M"))))
        memory.db.commit()


def _replace(plan, data, running):
    if running():
        raise TraktorError("Traktor ist offen, seine Sammlung ist unverändert.")
    tmp, saved = "", backup(plan.nml)
    try:
        fd, tmp = tempfile.mkstemp(prefix=".seplayer-", suffix=".tmp", dir=os.path.dirname(os.path.abspath(plan.nml)))
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        if running():  # während des Sicherns gestartet
            raise TraktorError("Traktor wurde gerade geöffnet, seine Sammlung ist unverändert.")
        if signature(plan.nml) != plan.signature:
            raise TraktorError("Die Traktor-Sammlung wurde gerade geändert.")
        os.replace(tmp, plan.nml)
    except BaseException:
        for path in (tmp, saved):  # an der Sammlung ist nichts geändert: diese Sicherung ist überflüssig
            with contextlib.suppress(OSError):
                os.remove(path)
        raise
    prune()


def backup(nml):
    """Gepackt neben die Einstellungen, denn eine große Sammlung hat 70 MB."""
    folder = os.path.join(statelib.config_dir(), BACKUP_DIR)
    os.makedirs(folder, exist_ok=True)
    target = os.path.join(folder, time.strftime("collection-%Y%m%d-%H%M%S.nml.gz"))
    try:
        with open(nml, "rb") as src, gzip.open(target + ".tmp", "wb", compresslevel=3) as dst:
            shutil.copyfileobj(src, dst, 1 << 20)
        os.replace(target + ".tmp", target)
    except BaseException:  # etwa Platte voll: keine halbe Sicherung liegen lassen
        with contextlib.suppress(OSError):
            os.remove(target + ".tmp")
        raise
    return target


def prune():
    """Erst nach geglücktem Schreiben: Fehlversuche sollen keine Sicherung verdrängen."""
    folder = os.path.join(statelib.config_dir(), BACKUP_DIR)
    for old in sorted(glob.glob(os.path.join(glob.escape(folder), "collection-*.nml.gz")))[1:-BACKUPS]:
        with contextlib.suppress(OSError):
            os.remove(old)
