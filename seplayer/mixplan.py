"""Mix-Pläne: Titel in der Reihenfolge eines geplanten Mixes. Liegen neben den Einstellungen und werden bei jeder
Änderung gespeichert. Ohne Oberfläche."""
import json
import os
import re
from dataclasses import asdict, dataclass, field

from . import djtags
from . import state as statelib

PLANS_FILE = "mix_plans.json"
NEW_NAME = "Neuer Mix"


@dataclass
class Plan:
    name: str = NEW_NAME
    paths: list = field(default_factory=list)
    playlist: str = ""                         # ID der Playlist am Server
    stored: list = field(default_factory=list)  # Titel-IDs dort nach dem letzten Speichern
    saved: list = field(default_factory=list)   # [Name, *Dateien] beim letzten Speichern

    @property
    def unsaved(self):
        return self.saved != [self.name, *self.paths]

    def add(self, paths, at=None):
        """Einfügen oder, was schon drin ist, dorthin verschieben. `at`: vor dieser Stelle, None = ans Ende."""
        at = len(self.paths) if at is None else max(0, min(at, len(self.paths)))
        paths = list(dict.fromkeys(paths))
        moving = {_key(p) for p in paths}
        before = [p for p in self.paths[:at] if _key(p) not in moving]
        after = [p for p in self.paths[at:] if _key(p) not in moving]
        self.paths = before + paths + after
        return len(before)

    def remove(self, paths):
        gone = {_key(p) for p in paths}
        self.paths = [p for p in self.paths if _key(p) not in gone]

    def __contains__(self, path):
        return _key(path) in {_key(p) for p in self.paths}


def _key(path):
    return os.path.normcase(os.path.normpath(path))


class Plans:
    def __init__(self):
        self.plans, self.at = [], 0
        try:
            with open(self._file(), encoding="utf-8") as fh:
                data = json.load(fh)
            known = Plan.__dataclass_fields__
            for one in data["plans"]:
                plan = Plan(**{k: v for k, v in one.items() if k in known})
                if isinstance(plan.name, str) and all(isinstance(p, str) for p in plan.paths):
                    self.plans.append(plan)
            self.at = int(data.get("at") or 0)
        except FileNotFoundError:
            pass
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            try:  # unlesbar: beiseitelegen statt überschreiben
                os.replace(self._file(), self._file() + ".defekt")
            except OSError:
                pass
        if not self.plans:
            self.plans = [Plan()]
        self.at = max(0, min(self.at, len(self.plans) - 1))

    @staticmethod
    def _file():
        return os.path.join(statelib.config_dir(), PLANS_FILE)

    @property
    def current(self):
        return self.plans[self.at]

    def save(self):
        try:
            with open(self._file() + ".tmp", "w", encoding="utf-8") as fh:
                json.dump({"at": self.at, "plans": [asdict(p) for p in self.plans]}, fh, ensure_ascii=False, indent=1)
            os.replace(self._file() + ".tmp", self._file())
            return True
        except OSError:
            return False

    def choose(self, plan):
        self.at = self.plans.index(plan)
        self.save()

    def new(self, plan=None):
        """Neuen Plan öffnen; ein leerer, nie gespeicherter wird dabei ersetzt."""
        plan = plan or Plan()
        if not self.current.paths and not self.current.playlist:
            self.plans[self.at] = plan
        else:
            self.plans.append(plan)
        self.choose(plan)

    def delete(self):
        del self.plans[self.at]
        if not self.plans:
            self.plans = [Plan()]
        self.at = min(self.at, len(self.plans) - 1)
        self.save()

    def take_over(self, playlists):
        """Am Handy umsortierte Playlists in ihre Pläne holen, außer der Plan hat selbst Ungespeichertes: dann fragt
        das Speichern. Liefert die Namen der geänderten Pläne."""
        changed = []
        for plan in self.plans:
            if not plan.playlist or plan.unsaved or len(plan.stored) != len(plan.paths):
                continue  # (kennt der Server nicht alle Titel, gingen die übrigen verloren)
            there = next((p for p in playlists if p.id == plan.playlist), None)
            if not there or not there.entries or len(there.entries) != there.count \
                    or any(path is None for _id, path in there.entries):
                continue  # unvollständig: nichts wegwerfen
            ids, paths = [i for i, _p in there.entries], list(dict.fromkeys(p for _id, p in there.entries))
            if ids != plan.stored or there.name != plan.name:
                plan.name, plan.paths, plan.stored, plan.saved = there.name, paths, ids, [there.name, *paths]
                changed.append(plan.name)
        if changed:
            self.save()
        return changed

    def moved(self, paths):
        """Dateien wurden umbenannt: {alt: neu}."""
        new = {_key(a): b for a, b in paths.items() if a != b}
        if new:
            for plan in self.plans:
                same = not plan.unsaved
                plan.paths = [new.get(_key(p), p) for p in plan.paths]
                if same:
                    plan.saved = [plan.name, *plan.paths]
            self.save()
        return bool(new)


def suggest_name(group, mixes):
    """Nach „Rundown 23“ kommt „Breakcore Rundown 24“."""
    numbered = [m for m in (re.fullmatch(r"(.*\S)\s+(\d+)", name) for name in mixes) if m]
    if not numbered:
        return NEW_NAME
    last = max(numbered, key=lambda m: int(m[2]))
    return f"{group} {last[1]} {int(last[2]) + 1:02d}"


def mixed_tag(name, group):
    """DJ-Tag für einen fertigen Mix: „Breakcore Rundown 24“ -> „Breakcore/Mixed/Rundown 24“."""
    name = djtags.clean(name)
    for g in djtags.GROUPS:
        if name.casefold().startswith(g.casefold() + " "):
            group, name = g, name[len(g) + 1:].strip()
            break
    return djtags.tidy(f"{group}/Mixed/{name}")
