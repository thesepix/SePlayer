"""Traktors eigene Playlists zeigen und bearbeiten, ohne Oberfläche.

Gelesen wird jederzeit. Änderungen aus SePlayer warten hier, bis Traktor zu ist: Beim Beenden schreibt Traktor seine Sammlung
neu, alles vorher Hineingeschriebene wäre weg. Hat sich eine Liste inzwischen auch in Traktor geändert, gilt beides (`merge`).
In der NML ändert sich nur der Text der betroffenen Listen."""
import contextlib
import html
import json
import os
import re
import threading
import uuid
from dataclasses import dataclass
from types import SimpleNamespace
from xml.etree import ElementTree

from . import state as statelib
from . import traktor

FILE = "traktor_listen.json"
ROOT = "$ROOT"
_TOKEN = re.compile(r'<NODE TYPE="([^"]*)" NAME="([^"]*)"[^>]*>|</NODE>|<PLAYLIST ENTRIES="[^"]*"([^>]*)>|</PLAYLIST>|</SUBNODES>')
_KEY = re.compile(r'<PRIMARYKEY\b[^>]*?\bKEY="([^"]*)"')
_PLACE = re.compile(r'<LOCATION DIR="([^"]*)" FILE="([^"]*)" VOLUME="([^"]*)"')


@dataclass
class Playlist:
    id: str
    name: str
    folder: tuple          # Namen der Ordner darüber, ohne „$ROOT“
    paths: list            # Dateien in ihrer Reihenfolge, auch doppelte
    start: int = 0         # <PLAYLIST …> … </PLAYLIST> im Text
    end: int = 0


def norm(path):
    return os.path.normcase(os.path.normpath(path))


def _path(raw):
    """„D:/:Music/:x.mp3“ -> „D:\\Music\\x.mp3“"""
    return html.unescape(raw).replace("/:", os.sep)


def parse(text, at=0):
    """([Playlist], {Ordner: Stelle vor seinem </SUBNODES>}) aus dem Text ab `at`. Schlaue Listen von Traktor fehlen: das sind
    Suchen, keine Titel."""
    lists, ends, stack, now = [], {}, [], None
    for m in _TOKEN.finditer(text, max(at, text.find("<PLAYLISTS", at))):
        if m[1] is not None:
            stack.append((m[1], html.unescape(m[2])))
        elif m[0] == "</NODE>":
            if stack:
                stack.pop()
        elif m[0].startswith("<PLAYLIST"):
            folder = tuple(n for _t, n in stack[:-1] if n != ROOT)
            name = stack[-1][1] if stack else "?"
            found = re.search(r'UUID="([^"]+)"', m[3])
            now = Playlist(found[1] if found else "/".join((*folder, name)), name, folder, [], m.start())
        elif m[0] == "</PLAYLIST>":
            if now:
                now.end = m.end()
                now.paths = [_path(k) for k in _KEY.findall(text, now.start, now.end)]
                lists.append(now)
            now = None
        else:
            ends[tuple(n for _t, n in stack if n != ROOT)] = m.start()
    return lists, ends


def read(nml):
    """Nur der hintere Teil der Datei wird entziffert: Vorne stehen 60 MB Titel."""
    try:
        with open(nml, "rb") as fh:
            data = fh.read()
        at = data.find(b"<PLAYLISTS")
        return parse(data[at:].decode("utf-8"))[0] if at >= 0 else []
    except (OSError, UnicodeDecodeError) as exc:
        raise traktor.TraktorError(f"Die Traktor-Listen sind nicht lesbar: {exc}") from exc


# ---------- Beide Seiten zusammenführen ----------

def _items(paths):
    """Doppelte Titel auseinanderhalten: (Datei, das wievielte Mal)."""
    seen, out = {}, {}
    for p in paths:
        key = norm(p)
        seen[key] = seen.get(key, 0) + 1
        out[key, seen[key]] = p
    return out


def merge(base, mine, theirs):
    """`base`: wie die Liste war, `mine`: wie SePlayer sie will, `theirs`: wie sie jetzt in Traktor steht."""
    base, mine, theirs = _items(base), _items(mine), _items(theirs)
    left = [i for i in base if i in mine]
    sorted_here = left != [i for i in mine if i in base]
    lead, other = (mine, theirs) if sorted_here else (theirs, mine)  # wer umsortiert hat, gibt die Reihenfolge vor
    out = [i for i in lead if i in other or i not in base]           # beide Seiten dürfen wegnehmen
    have, behind, last = set(out), {}, None
    for i in other:  # was die andere Seite dazugetan hat, kommt hinter seinen Vorgänger
        if i in have:
            last = i
        elif i not in base:
            behind.setdefault(last, []).append(i)
    out = behind.get(None, []) + [j for i in out for j in (i, *behind.get(i, ()))]
    return [theirs.get(i) or mine[i] for i in out]


# ---------- Schreiben ----------

def _body(raw):
    return "".join(f'<ENTRY><PRIMARYKEY TYPE="TRACK" KEY="{k}"></PRIMARYKEY>\n</ENTRY>\n' for k in raw)


def render(text, changes, new=()):
    """`changes`: {Kennung: [Dateien]}, `new`: [Playlist] -> (neuer Text, {Kennung: Dateien, die Traktor nicht kennt})"""
    lists, ends = parse(text)
    keys = {}
    for d, f, v in _PLACE.findall(text, text.find("<COLLECTION"), text.find("</COLLECTION>")):
        keys.setdefault(norm(_path(v + d + f)), v + d + f)
    edits, unknown = [], {}

    def raw(p, own):
        return own.get(norm(p)) or keys.get(norm(p))
    for pl in lists:
        if pl.id not in changes:
            continue
        old = text[pl.start:pl.end]
        own = {norm(_path(k)): k for k in _KEY.findall(old)}  # schon enthaltene bleiben Buchstabe für Buchstabe
        found = [k for p in changes[pl.id] if (k := raw(p, own))]
        unknown[pl.id] = [p for p in changes[pl.id] if not raw(p, own)]
        head = re.sub(r'ENTRIES="[^"]*"', f'ENTRIES="{len(found)}"', old[:old.index(">") + 1], count=1)
        edits.append((pl.start, pl.end, head + _body(found) + "</PLAYLIST>"))
    grown = {}
    for pl in new:
        folder = pl.folder if pl.folder in ends else ()
        if folder not in ends:
            raise traktor.TraktorError("In der Traktor-Sammlung fehlt der Ordner für Playlists.")
        found = [k for p in pl.paths if (k := raw(p, {}))]
        unknown[pl.id] = [p for p in pl.paths if not raw(p, {})]
        edits.append((ends[folder], ends[folder],
                      f'<NODE TYPE="PLAYLIST" NAME="{html.escape(pl.name).replace("&#x27;", "'")}"><PLAYLIST ENTRIES="{len(found)}" TYPE="LIST" '
                      f'UUID="{pl.id}">{_body(found)}</PLAYLIST>\n</NODE>\n'))
        grown[folder] = grown.get(folder, 0) + 1
    for folder, more in grown.items():
        m = _subnodes(text, folder)
        edits.append((*m.span(1), str(int(m[1]) + more)))
    out, pos = [], 0
    for start, end, part in sorted(edits, key=lambda e: e[:2]):
        out += (text[pos:start], part)
        pos = end
    return "".join((*out, text[pos:])), unknown


def _subnodes(text, folder):
    """Die Zählung der Einträge in diesem Ordner."""
    stack = []
    for m in re.finditer(r'<NODE TYPE="[^"]*" NAME="([^"]*)"[^>]*>|</NODE>|<SUBNODES COUNT="(\d+)">', text[text.find("<PLAYLISTS"):]):
        if m[1] is not None:
            stack.append(html.unescape(m[1]))
        elif m[2] is not None:
            if tuple(n for n in stack if n != ROOT) == folder:
                at = text.find("<PLAYLISTS")
                return re.compile(r'<SUBNODES COUNT="(\d+)">').match(text, at + m.start())
        else:
            stack.pop()
    raise traktor.TraktorError("In der Traktor-Sammlung fehlt der Ordner für Playlists.")


def _verify(old, new, wanted):
    """Vor dem Schreiben: Ist alles andere unberührt, und steht drin, was drinstehen soll?"""
    at, there = old.find("<PLAYLISTS"), new.find("<PLAYLISTS")
    end, stop = old.rfind("</PLAYLISTS>"), new.rfind("</PLAYLISTS>")
    if old[:at] != new[:there] or old[end:] != new[stop:]:
        raise traktor.TraktorError("Beim Schreiben der Traktor-Listen stimmt etwas nicht, es bleibt alles, wie es war.")
    ElementTree.fromstring(new[there:stop + len("</PLAYLISTS>")])
    before, after = ({p.id: list(map(norm, p.paths)) for p in parse(t)[0]} for t in (old, new))
    if after != {**before, **{i: list(map(norm, paths)) for i, paths in wanted.items()}}:
        raise traktor.TraktorError("Beim Schreiben der Traktor-Listen stimmt etwas nicht, es bleibt alles, wie es war.")


class Lists:
    """Die Listen dieses Rechners samt Änderungen, die noch auf Traktor warten. Lesen und Schreiben laufen im Hintergrund."""

    def __init__(self):
        self._lock = threading.RLock()
        self.nml, self._seen, self._lists = "", None, {}
        self._shown = None  # Ergebnis von `all`, bis sich etwas ändert
        self._edits = {}   # Kennung -> {"base", "mine", "unknown": kennt Traktor noch nicht; bei neuen auch "name" und "folder"}

    def open(self, nml):
        with self._lock:
            self.nml, self._seen, self._lists, self._edits = nml, None, {}, {}
            self._shown = None
            with contextlib.suppress(OSError, ValueError, AttributeError):
                with open(self._file(), encoding="utf-8") as fh:
                    saved = json.load(fh)
                if saved.get("nml") == norm(nml):
                    self._edits = {i: e for i, e in saved["edits"].items() if isinstance(e["base"], list) and isinstance(e["mine"], list)}

    @staticmethod
    def _file():
        return os.path.join(statelib.config_dir(), FILE)

    def _save(self):
        self._shown = None
        tmp = self._file() + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump({"nml": norm(self.nml), "edits": self._edits}, fh, ensure_ascii=False)
        os.replace(tmp, self._file())

    def look(self):
        """Neu lesen, falls sich die Sammlung geändert hat. True: ja, es gibt Neues."""
        nml = self.nml
        now = traktor.signature(nml)
        if now == self._seen:
            return False
        found = {p.id: p for p in read(nml)}
        with self._lock:
            if nml != self.nml:
                return False
            self._lists, self._seen, self._shown = found, now, None
        return True

    def all(self):
        """[Playlist] mit den eigenen Änderungen, nach Ordner und Namen."""
        with self._lock:
            if self._shown is None:
                self._shown = self._merged()
            return list(self._shown)

    def _merged(self):
        with self._lock:
            out = [Playlist(p.id, p.name, p.folder, self._view(p.id)) for p in self._lists.values()]
            out += [Playlist(i, e["name"], tuple(e["folder"]), list(e["mine"])) for i, e in self._edits.items()
                    if "name" in e and i not in self._lists]
        return sorted(out, key=lambda p: (not p.folder, [f.casefold() for f in p.folder], p.name.casefold()))

    def get(self, key):
        return next((p for p in self.all() if p.id == key), None)

    def _view(self, key):
        now, edit = self._lists[key].paths, self._edits.get(key)
        return merge(edit["base"], edit["mine"], now) if edit else list(now)

    def waiting(self, key=None):
        """So viele Listen haben Änderungen, die Traktor noch nicht hat; mit `key`: diese eine?"""
        with self._lock:
            return len(self._edits) if key is None else key in self._edits

    def fresh(self, key):
        """Hier angelegt und noch nicht in Traktor."""
        with self._lock:
            return key in self._edits and key not in self._lists

    def change(self, key, paths):
        with self._lock:
            now, old = self._lists.get(key), self._edits.get(key)
            if now is None and not (old and "name" in old):
                raise traktor.TraktorError("Diese Liste gibt es in Traktor nicht mehr.")
            edit = {**(old or {}), "base": list(now.paths) if now else [], "mine": list(paths)}
            if now and list(map(norm, paths)) == list(map(norm, now.paths)):
                self._edits.pop(key, None)
            else:
                self._edits[key] = edit
            self._save()

    def add(self, key, paths):
        """Hinten dran, was noch nicht drin ist. Rückgabe: so viele kamen dazu."""
        with self._lock:
            now = self.get(key)
            if not now:
                raise traktor.TraktorError("Diese Liste gibt es in Traktor nicht mehr.")
            have = set(map(norm, now.paths))
            new = [p for p in dict.fromkeys(paths) if norm(p) not in have]
            if new:
                self.change(key, now.paths + new)
            return len(new)

    def create(self, name, paths=(), folder=()):
        with self._lock:
            key = uuid.uuid4().hex
            self._edits[key] = {"name": name, "folder": list(folder), "base": [], "mine": list(dict.fromkeys(paths))}
            self._save()
            return key

    def discard(self, key):
        """Die eigenen Änderungen an dieser Liste vergessen; eine neue verschwindet damit."""
        with self._lock:
            if self._edits.pop(key, None):
                self._save()

    def moved(self, paths):
        """Umbenannte Dateien: nur eben erst Hinzugefügtes. Was Traktor schon kennt, kennt es unter dem alten Namen."""
        with self._lock:
            new, changed = {norm(a): b for a, b in paths.items()}, False
            for e in self._edits.values():
                old = set(map(norm, e["base"]))
                mine = [p if norm(p) in old else new.get(norm(p), p) for p in e["mine"]]
                changed, e["mine"] = changed or mine != e["mine"], mine
            if changed:
                self._save()

    def write(self, running=traktor.is_running):
        """Wartende Änderungen in die Sammlung schreiben. Rückgabe: so viele Listen sind geändert."""
        with self._lock:
            nml, edits = self.nml, {i: dict(e) for i, e in self._edits.items()}
        if not nml or not edits:
            return 0
        songs = SimpleNamespace(nml=nml, signature=traktor.signature(nml))
        try:
            with open(nml, "rb") as fh:
                text = fh.read().decode("utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            raise traktor.TraktorError(f"Die Traktor-Sammlung ist nicht lesbar: {exc}") from exc
        there = {p.id: p for p in parse(text, text.find("</COLLECTION>"))[0]}
        want = {i: merge(e["base"], e["mine"], there[i].paths) for i, e in edits.items() if i in there}
        new = [Playlist(i, e["name"], tuple(e["folder"]), e["mine"]) for i, e in edits.items() if i not in there and "name" in e]
        data, unknown = render(text, want, new)
        done = {}
        for i, paths in (*want.items(), *((p.id, p.paths) for p in new)):
            strange = set(map(norm, unknown[i]))
            done[i] = [p for p in paths if norm(p) not in strange]
        changed = [i for i, paths in done.items() if i not in there or list(map(norm, paths)) != list(map(norm, there[i].paths))]
        if changed:
            _verify(text, data, done)
            try:
                traktor._replace(songs, data.encode("utf-8"), running)
            except OSError as exc:
                raise traktor.TraktorError(f"Die Traktor-Sammlung ließ sich nicht schreiben: {exc}") from exc
        with self._lock:
            for i, e in edits.items():
                now = self._edits.get(i)
                if now is None:
                    continue
                full = want.get(i, e["mine"])
                if i not in done:       # in Traktor gelöscht: damit ist auch die Änderung hinfällig
                    del self._edits[i]
                elif now["mine"] != e["mine"] or unknown[i]:   # inzwischen weiter bearbeitet, oder Traktor kennt noch nicht alles
                    mine = now["mine"] if now["mine"] != e["mine"] else full
                    self._edits[i] = {"base": done[i], "mine": mine, "unknown": unknown[i]}
                else:
                    del self._edits[i]
            self._save()
        self.look()
        return len(changed)

    def strangers(self, key):
        """Dateien, die auf Traktor warten, obwohl schon geschrieben wurde: Es kennt sie noch nicht."""
        with self._lock:
            e = self._edits.get(key) or {"mine": []}
            strange = set(map(norm, e.get("unknown", ())))
            return [p for p in e["mine"] if norm(p) in strange]
