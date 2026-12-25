"""Umbenannte Dateien wiederfinden, damit sie in ihren Playlists, bei den Herzen und beim „Neu bewerten“ bleiben. Der
Musikserver merkt sich nur Pfade: Für ihn ist eine umbenannte Datei ein neuer Titel, die alte verschwindet aus allen
Listen. SePlayer merkt sich deshalb, was in den Listen stand, und trägt es unter dem neuen Namen an derselben Stelle
wieder ein, sobald der Server neu eingelesen hat. Ohne Oberfläche, läuft im Hintergrund."""
import json
import os
import re
import threading

from . import state as statelib
from . import tags as taglib

FILE = "follow.json"
MAX_MOVES = 20000


def _key(path):
    return os.path.normcase(os.path.normpath(path))


def _letters(text):
    return "".join(c for c in text.casefold() if c.isalnum())


def _title(path):
    """„01 - Band - Lied (7AM Mix).flac“ und „Band - Album - 01 Lied (7AM Mix).flac“ sind dasselbe Lied."""
    last = os.path.splitext(os.path.basename(path))[0].split(" - ")[-1]
    return _letters(re.sub(r"^\s*\d{1,3}(?=[\s._-])", "", last))


def _plain(folder):
    """Ordnername ohne „[1998]“ davor."""
    return _letters(re.sub(r"^\s*[\[(]\d{4}[\])]\s*", "", os.path.basename(folder)))


def _listing(folder):
    try:
        return os.listdir(folder)
    except OSError:
        return []


def find_folder(old, names):
    """Der umbenannte Ordner: im selben Ordner darüber, mit denselben Dateien. None, wenn nicht eindeutig."""
    parent = os.path.dirname(old)
    names, found = {n.casefold() for n in names}, []
    if not names:
        return None
    for name in _listing(parent):
        folder = os.path.join(parent, name)
        there = {n.casefold() for n in _listing(folder)} if os.path.isdir(folder) else set()
        if len(names & there) * 2 > len(names):
            found.append(folder)
    same = [f for f in found if _plain(f) == _plain(old)]
    return found[0] if len(found) == 1 else same[0] if len(same) == 1 else None


def find_file(old):
    """Eine außerhalb von SePlayer umbenannte Datei. None, wenn nicht eindeutig."""
    folder = os.path.dirname(old)
    if not os.path.isdir(folder):
        folder = find_folder(folder, [os.path.basename(old)])
        return os.path.join(folder, os.path.basename(old)) if folder else None
    want, ext = _title(old), os.path.splitext(old)[1].casefold()
    hits = [n for n in _listing(folder) if taglib.is_audio_file(n) and os.path.splitext(n)[1].casefold() == ext
            and _title(n) == want] if want else []
    return os.path.join(folder, hits[0]) if len(hits) == 1 else None


class Follow:
    """Aus mehreren Threads benutzt."""

    def __init__(self):
        self._lock = threading.RLock()
        self.moves, self.lists, self.hearts = {}, {}, {}
        try:
            with open(self._file(), encoding="utf-8") as fh:
                data = json.load(fh)
            self.moves = {str(a): str(b) for a, b in data["moves"].items()}
            self.lists = {str(k): [str(p) for p in v] for k, v in data["lists"].items()}
            self.hearts = {str(k): [str(n) for n in v] for k, v in data["hearts"].items()}
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            pass

    @staticmethod
    def _file():
        return os.path.join(statelib.config_dir(), FILE)

    def _save(self):
        with self._lock:
            data = {"moves": self.moves, "lists": self.lists, "hearts": self.hearts}
            try:
                with open(self._file() + ".tmp", "w", encoding="utf-8") as fh:
                    json.dump(data, fh, ensure_ascii=False)
                os.replace(self._file() + ".tmp", self._file())
            except OSError:
                pass  # dann gilt es nur bis zum Beenden

    def moved(self, paths):
        """In SePlayer umbenannt: {alt: neu}."""
        with self._lock:
            for old, new in paths.items():
                if old != new:
                    self.moves.pop(_key(new), None)  # zurückbenannt
                    self.moves.pop(_key(old), None)
                    self.moves[_key(old)] = new
            while len(self.moves) > MAX_MOVES:
                self.moves.pop(next(iter(self.moves)))
        self._save()

    def where(self, path):
        """Wo die Datei jetzt liegt; None, wenn sie weg ist und sich nichts Eindeutiges findet."""
        if os.path.isfile(path):
            return path
        now = path
        with self._lock:
            for _ in range(50):  # mehrmals umbenannt
                if _key(now) not in self.moves:
                    break
                now = self.moves[_key(now)]
        return now if os.path.isfile(now) else find_file(now)

    # ---------- Playlists ----------
    def repair(self, client, library, playlists):
        """Verschwundene Titel eigener Playlists wieder eintragen. Anzahl der geretteten Titel."""
        if not os.path.isdir(library.root):
            return 0  # Laufwerk nicht da: nichts daraus schließen
        done, new = 0, {}
        for p in playlists:
            if p.own:
                saved, new[p.id] = self._repair_list(client, library, p, self.lists.get(p.id) or [])
                done += saved
        with self._lock:
            changed, self.lists = new != self.lists, new
        if changed:
            self._save()
        return done

    def _repair_list(self, client, library, playlist, before):
        now = [path for _id, path in playlist.entries]
        if not now and any(os.path.isfile(p) for p in before):
            return 0, before  # der Server hat sie gerade nicht geliefert
        there = {_key(p) for p in now if p}
        gone = [p for p in before if _key(p) not in there and not os.path.isfile(p)]
        found = {p: self.where(p) for p in gone}
        # steht schon unter dem neuen Namen da, etwa weil der andere Rechner schneller war
        gone = [p for p in gone if not (found[p] and _key(found[p]) in there)]
        songs = {p: library.song_id(found[p]) for p in gone if found[p]}
        ready = {p: i for p, i in songs.items() if i is not None}
        waiting = len(ready) < len(songs)  # der Server hat noch nicht neu eingelesen
        ids, paths, hidden = [i for i, _p in playlist.entries], list(now), playlist.count - len(now)
        if ready and not waiting:
            if hidden <= len(gone) and len(ready) == len(set(gone)):  # nichts Fremdes geht verloren: an derselben Stelle
                for path in before:
                    if path in ready:
                        at = self._place(before, path, paths)
                        ids.insert(at, ready[path])
                        paths.insert(at, found[path])
                client.create_playlist(playlist.name, ids, playlist.id)
            else:  # es stehen Titel darin, die auch der Server nicht findet: die behalten, die geretteten ans Ende
                client.update_playlist(playlist.id, songIdToAdd=list(ready.values()))
                paths += [found[p] for p in ready]
            return len(ready), self._remember(before, paths, [p for p in gone if p not in ready])
        return 0, self._remember(before, paths, gone)

    @staticmethod
    def _place(before, path, paths):
        """Hinter dem, was früher davor stand."""
        keys = [_key(p) if p else "" for p in paths]
        for earlier in reversed(before[:before.index(path)]):
            if _key(earlier) in keys:
                return keys.index(_key(earlier)) + 1
        return 0 if before.index(path) == 0 else len(paths)

    def _remember(self, before, paths, gone):
        """Der heutige Stand, mit den verschwundenen an ihrer alten Stelle."""
        out = [p for p in paths if p]
        for path in gone:
            out.insert(self._place(before, path, out), path)
        return out

    # ---------- Lieblingsalben ----------
    def repair_hearts(self, client, library, folders):
        """`folders`: Ordner der Lieblingsalben, die der Server gerade kennt. Anzahl der geretteten Herzen."""
        if not os.path.isdir(library.root):
            return 0
        there, done = {_key(f) for f in folders}, 0
        new = {f: self.hearts.get(f) or sorted(n for n in _listing(f) if taglib.is_audio_file(n)) for f in folders}
        for folder, names in self.hearts.items():
            if _key(folder) in there or os.path.isdir(folder):
                continue
            home = {os.path.dirname(p) for p in (self.where(os.path.join(folder, n)) for n in names) if p}
            now = home.pop() if len(home) == 1 else find_folder(folder, names) if not home else None
            if now and _key(now) in there:
                continue
            album = library.album_id(now) if now else None
            if album is None:
                new[folder] = names  # noch nicht eingelesen oder nicht gefunden
                continue
            client.star(album, True)
            new[now], done = names, done + 1
        with self._lock:
            changed, self.hearts = new != self.hearts, new
        if changed:
            self._save()
        return done
