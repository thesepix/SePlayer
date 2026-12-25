"""„Neu bewerten“: alte Alben noch einmal hören und unvoreingenommen bewerten. Handy und PC führen die Runde gemeinsam
in Playlists am Musikserver: „Neu bewerten, früher 4“ enthält alle Titel der Runde, die vorher 4 Sterne hatten, und
„Neu bewertet am 2026-12-23“ die an diesem Tag neu bewerteten. Die Sterne selbst werden dabei nie gelöscht.
Gegenstück am Handy: Round.kt. Ohne Oberfläche."""
import json
import os
import re
from typing import NamedTuple

from . import state as statelib
from .gonic import local_path

OLD, DONE = "Neu bewerten, früher ", "Neu bewertet am "
FILE = "round.json"


class Entry(NamedTuple):
    old: int               # Sterne vor der Runde
    done: str = ""         # Tag, an dem neu bewertet wurde
    alone: bool = False    # der Server kennt den Titel nicht


def parse(name):
    name = name or ""
    if name.startswith(OLD) and name[len(OLD):] in tuple("012345"):
        return "old", int(name[len(OLD):])
    if name.startswith(DONE) and re.fullmatch(r"\d{4}-\d\d-\d\d", name[len(DONE):]):
        return "done", name[len(DONE):]
    return None


def owns(listed):
    return parse(listed.get("name")) is not None


def _mine(client):
    return [p for p in client.playlists() if owns(p)
            and (p.get("owner") or client.user).casefold() == client.user.casefold()]


def _ids(client, listed):
    return [e["id"] for e in client.playlist(listed["id"]).get("entry") or []]


def put(client, ids, entry):
    """Titel am Server auf diesen Stand bringen; `entry` None nimmt sie aus der Runde."""
    want = [] if entry is None else [f"{OLD}{entry.old}"] + [DONE + entry.done] * bool(entry.done)
    lists, there = _mine(client), {name: set() for name in want}
    for listed in lists:
        have = _ids(client, listed)
        if listed["name"] in there:
            there[listed["name"]].update(have)
            continue
        rest = [s for s in have if s not in ids]
        if rest and len(rest) < len(have):
            client.create_playlist(listed["name"], rest, listed["id"])
        elif not rest:
            client.delete_playlist(listed["id"])
    for name in want:
        new = [s for s in ids if s not in there[name]]
        same = next((p for p in lists if p["name"] == name), None)
        if new and same:
            client.update_playlist(same["id"], songIdToAdd=new)
        elif new:
            client.create_playlist(name, new)


def _key(path):
    return os.path.normcase(os.path.normpath(path))


class Round:
    """Stand auf diesem Rechner. Änderungen gelten sofort, `waiting` muss der Server noch erfahren."""

    def __init__(self):
        self.tracks, self.waiting = {}, {}  # Schlüssel -> (Pfad, Entry); in waiting auch None: nicht mehr dabei
        self._seen = None
        try:
            with open(self._file(), encoding="utf-8") as fh:
                j = json.load(fh)
            self.tracks = {_key(p): (p, Entry(*e)) for p, e in j["tracks"]}
            self.waiting = {_key(p): (p, Entry(*e) if e else None) for p, e in j["waiting"]}
        except (OSError, ValueError, KeyError, TypeError):
            pass

    @staticmethod
    def _file():
        return os.path.join(statelib.config_dir(), FILE)

    def _save(self):
        tmp = self._file() + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump({"tracks": list(self.tracks.values()), "waiting": list(self.waiting.values())}, fh, ensure_ascii=False)
        os.replace(tmp, self._file())

    def get(self, path):
        return self.tracks.get(_key(path), (path, None))[1]

    def pending(self, path):
        entry = self.get(path)
        return entry is not None and not entry.done

    def set(self, changes):
        """{Pfad: Entry oder None}"""
        for path, entry in changes.items():
            key = _key(path)
            self.waiting[key] = (path, entry)
            if entry:
                self.tracks[key] = (path, entry)
            else:
                self.tracks.pop(key, None)
        self._save()

    def moved(self, paths):
        """Dateien wurden umbenannt: {alt: neu}. Bis der Server sie unter dem neuen Namen kennt, gilt der Stand hier."""
        new, hit = {_key(a): b for a, b in paths.items() if a != b}, False
        for store in (self.tracks, self.waiting):
            for key in [k for k in store if k in new]:
                store[_key(new[key])] = (new[key], store.pop(key)[1])
                hit = True
        if hit:
            for path in new.values():
                entry = self.tracks.get(_key(path))
                if entry:  # noch einmal melden, der Server hat den Titel sonst nicht mehr in der Runde
                    self.waiting.setdefault(_key(path), entry)
            self._save()
        return hit

    # ---------- Abgleich ----------
    def exchange(self, client, library):
        """Läuft im Hintergrund und ändert hier nichts; das Ergebnis geht an `apply`."""
        sent = dict(self.waiting)
        groups, alone = {}, set()
        for key, (path, entry) in sent.items():
            song = library.song_id(path)
            if song is None:
                alone.add(key)
            else:
                groups.setdefault(entry and entry._replace(alone=False), []).append(song)
        for entry, ids in groups.items():
            put(client, ids, entry)
        lists = _mine(client)
        seen = sorted((p["id"], str(p.get("changed")), p.get("songCount") or 0) for p in lists)
        if seen == self._seen and not sent:
            return None
        old, done = {}, {}
        for listed in lists:
            kind, value = parse(listed["name"])
            for e in client.playlist(listed["id"]).get("entry") or []:
                path = local_path(library.root, e.get("path"))
                if path and kind == "old":
                    old[_key(path)] = (path, value)
                elif path:
                    done[_key(path)] = max(value, done.get(_key(path), ""))
        return sent, alone, {k: (p, Entry(stars, done.get(k, ""))) for k, (p, stars) in old.items()}, seen

    def apply(self, result):
        """True, wenn sich etwas geändert hat."""
        if result is None:
            return False
        sent, alone, there, self._seen = result
        for key, item in sent.items():
            if self.waiting.get(key) == item:  # sonst inzwischen neu geändert
                del self.waiting[key]
        new = {k: v for k, v in self.tracks.items() if v[1].alone}
        new.update({k: (p, e._replace(alone=True)) for k, (p, e) in sent.items() if e and k in alone})
        new.update(there)
        for key, (path, entry) in self.waiting.items():
            if entry:
                new[key] = (path, entry)
            else:
                new.pop(key, None)
        changed = new != self.tracks
        self.tracks = new
        if changed or sent:
            self._save()
        return changed
