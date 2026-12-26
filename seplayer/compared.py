"""Welche Alben schon online verglichen wurden und wo sie gefunden wurden. Liegt neben den Einstellungen. Ohne Oberfläche."""
import json
import os
from datetime import date

from . import check
from . import state as statelib

FILE = "online_compared.json"


def _key(path):
    return os.path.normcase(os.path.normpath(path))


def _sign(tracks):
    return check.sign({n: {"duration": t.get("duration")} for n, t in enumerate(tracks)})


class Compared:
    def __init__(self):
        try:
            with open(self._file(), encoding="utf-8") as fh:
                self._albums = {k: {n: str(v.get(n) or "") for n in ("day", "source", "sign")} for k, v in json.load(fh).items()}
        except (OSError, ValueError, AttributeError):
            self._albums = {}

    @staticmethod
    def _file():
        return os.path.join(statelib.config_dir(), FILE)

    def put(self, folder, tracks, source):
        """`source`: „MusicBrainz“ oder „Discogs“, "" für: dort nicht zu finden."""
        self._albums = {**self._albums, _key(folder): {"day": date.today().isoformat(), "source": source, "sign": _sign(tracks)}}   # neu statt geändert: die Prüfung liest nebenher
        with open(self._file() + ".tmp", "w", encoding="utf-8") as fh:
            json.dump(self._albums, fh, ensure_ascii=False, indent=0)
        os.replace(self._file() + ".tmp", self._file())

    def get(self, folder, tracks):
        """(Tag, Quelle); None: noch nicht verglichen. Ein umbenannter Ordner wird an den Titellängen erkannt,
        solange es den alten nicht mehr gibt. Steht die Kennung von MusicBrainz in den Dateien, gilt das Album auch ohne Eintrag als gefunden, dann ohne Tag."""
        entry = self._albums.get(_key(folder))
        if not entry and (sign := _sign(tracks)):
            entry = next((e for k, e in self._albums.items() if e["sign"] == sign and not os.path.isdir(k)), None)
        if entry and entry["source"]:
            return entry["day"], entry["source"]
        if tracks and sum(bool(t.get("mb_album") or t.get("mb_group")) for t in tracks) * 2 > len(tracks):
            return "", "MusicBrainz"
        return (entry["day"], "") if entry else None
