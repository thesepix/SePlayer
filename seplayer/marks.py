"""Grün/Rot je Albumordner, vom Nutzer gesetzt. Liegt neben den Einstellungen, damit in den Musikordnern nichts
Fremdes entsteht. Wird ein Ordner umbenannt oder verschoben, findet `adopt` ihn an den Titellängen wieder."""
import json
import os
import time

from . import check
from . import state as statelib

FILE = "folder_marks.json"
OK, TODO = "ok", "todo"


def _key(path):
    return os.path.normcase(os.path.normpath(path))


class Marks:
    def __init__(self):
        self._marks, self._below, self._albums, self._loose = {}, {}, {}, {}
        try:
            with open(self._file(), encoding="utf-8") as fh:
                data = json.load(fh)
                self._loose = {_key(p): bool(on) for p, on in (data.get("loose") or {}).items()}
                for m in data["marks"]:
                    if m["mark"] in (OK, TODO) or m.get("fine"):
                        self._marks[_key(m["path"])] = {"path": m["path"], "mark": m["mark"], "sign": m.get("sign") or "",
                                                    "at": m.get("at") or "", "fine": list(m.get("fine") or ())}
        except FileNotFoundError:
            pass
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            try:  # nicht lesbar: beiseitelegen, statt es beim nächsten Speichern zu überschreiben
                os.replace(self._file(), self._file() + ".defekt")
            except OSError:
                pass

    @staticmethod
    def _file():
        return os.path.join(statelib.config_dir(), FILE)

    def _save(self):
        tmp = self._file() + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump({"marks": list(self._marks.values()), "loose": self._loose}, fh, ensure_ascii=False, indent=1)
        os.replace(tmp, self._file())

    def get(self, path):
        entry = self._marks.get(_key(path))
        return entry["mark"] if entry else None

    def confirmed(self, path):
        """Tag, an dem der Ordner grün wurde: Damit sind auch seine Sterne bestätigt. Sonst ""."""
        entry = self._marks.get(_key(path))
        return entry["at"] if entry and entry["mark"] == OK else ""

    def fine(self, path):
        """Bereiche (check.KINDS), bei denen der Nutzer hier „Passt so“ gesagt hat."""
        return tuple(self._marks.get(_key(path), {}).get("fine", ()))

    def set_fine(self, path, kind, on, sign=""):
        fine = [k for k in self.fine(path) if k != kind] + [kind] * bool(on)
        old = self._marks.get(_key(path)) or {"mark": None, "at": "", "sign": ""}
        self._put(path, old["mark"], sign or old["sign"], old["at"], fine)

    def chosen_loose(self, path):
        """(Hier selbst festgelegt?, Einzeltitel?) vom nächsten Ordner aufwärts, sonst None."""
        at = start = _key(path)
        while at not in self._loose:
            at, last = os.path.dirname(at), at
            if at == last:
                return None
        return at == start, self._loose[at]

    def is_loose(self, path, above=None):
        """Einzeltitel statt Album (check.is_loose); `above`: liegen darunter noch Alben?"""
        return bool(check.is_loose(path, self.below(path)[0] > 0 if above is None else above, self.chosen_loose(path)))

    def set_loose(self, path, on):
        """Gilt auch für alles darunter; was dort einzeln festgelegt war, ist damit überholt. None: wieder von selbst erkennen."""
        key = _key(path)
        self._loose = {k: v for k, v in self._loose.items() if not k.startswith(key.rstrip(os.sep) + os.sep)}
        self._loose[key] = on
        if on is None:
            del self._loose[key]
        self._save()

    def verdict(self, path):
        """Was der Nutzer zu diesem Ordner gesagt hat, für die Prüfung."""
        return self.confirmed(path), self.fine(path)

    def set(self, path, mark, sign=""):
        self._put(path, mark, sign, time.strftime("%Y-%m-%d"), list(self.fine(path)))

    def _put(self, path, mark, sign, at, fine):
        if mark or fine:
            self._marks[_key(path)] = {"path": os.path.normpath(path), "mark": mark, "sign": sign, "at": at, "fine": fine}
        else:
            self._marks.pop(_key(path), None)
        self._count()
        self._save()

    def adopt(self, found):
        """`found`: {Albumordner: Kennzeichen}. Nimmt Markierungen von Ordnern mit, die es unter dem alten Namen nicht
        mehr gibt, und merkt sich geänderte Kennzeichen. True, wenn sich etwas geändert hat."""
        changed, moved = False, False
        lost = {}
        for path, sign in found.items():
            entry = self._marks.get(_key(path))
            if entry:
                if sign and entry["sign"] != sign:
                    entry["sign"], changed = sign, True
                continue
            if not sign:
                continue
            if not lost:
                lost = {m["sign"]: k for k, m in self._marks.items() if m["sign"]} or {"": None}
            old = lost.get(sign)
            if old in self._marks and not os.path.isdir(self._marks[old]["path"]) \
                    and os.path.isdir(os.path.splitdrive(self._marks[old]["path"])[0] + os.sep):
                entry = self._marks.pop(old)
                self._marks[_key(path)] = {**entry, "path": os.path.normpath(path)}
                changed = moved = True
        if changed:
            if moved:
                self._count()
            self._save()
        return moved

    # ---------- Zusammenfassung für die Ordner darüber ----------
    def set_albums(self, paths):
        self._albums = {_key(p) for p in paths}
        self._count()

    def is_album(self, path):
        return _key(path) in self._albums

    def _count(self):
        self._below = {}
        for album in self._albums:
            mark = self._marks.get(album, {}).get("mark")
            above = os.path.dirname(album)
            while True:
                n = self._below.setdefault(above, [0, 0, 0])
                n[0] += 1
                n[1] += mark == OK
                n[2] += mark == TODO
                parent = os.path.dirname(above)
                if parent == above:
                    break
                above = parent

    def below(self, path):
        """(Alben, davon grün, davon rot) in den Ordnern unterhalb."""
        return tuple(self._below.get(_key(path), (0, 0, 0)))
