"""Überflüssige Einträge in Musikdateien finden und auf Wunsch entfernen: den Albumkünstler, der zwei- oder dreimal
gleich dasteht, und Reste uralter Traktor-Versionen. Kommentare, Sterne und der heutige Traktor-Eintrag (Cue-Punkte,
Raster) werden nie angefasst. Was weggeht, steht vorher in einer Datei, damit es sich zurückholen lässt. Ohne Oberfläche."""
import json
import os
from typing import NamedTuple

from mutagen.flac import FLAC
from mutagen.id3 import TXXX

from . import state as statelib
from . import tags as taglib

LOG = "aufgeraeumt.jsonl"
KINDS = {"artist": "Albumkünstler doppelt", "traktor": "Uraltes Traktor"}
COPIES = ("album artist", "album_artist", "ensemble")  # schrieb MediaMonkey neben „albumartist“
# Traktor schreibt seit Jahren alles in einen eigenen Block, diese Felder liest es nicht mehr
OLD = ("TRAKTORID", "TRAKTORPERCEIVEDDB", "TRAKTORPEAKDB", "TRAKTORRELEASEDATE", "TRAKTORLASTPLAYED", "TRAKTORLOOPS",
       "TRAKTORCUEPOINTS", "TRAKTORRATING")


class Found(NamedTuple):
    path: str
    kind: str
    keeps: str      # was stehen bleibt
    gone: tuple     # Namen der Felder, die weggehen


def _same(text):
    return " ".join(str(text).split()).casefold()


def _flac_plan(tags):
    """(bleibt, {Feld: Werte, die weggehen}); ({}) wenn nichts sicher gleich ist."""
    own = list(tags.get("albumartist") or [])
    if len({_same(v) for v in own}) != 1 or not _same(own[0]):
        return "", {}
    gone = {name: list(tags[name]) for name in COPIES if name in tags and {_same(v) for v in tags[name]} == {_same(own[0])}}
    if len(own) > 1:
        gone["albumartist"] = own[1:]
    return own[0], gone


def _id3_plan(tag):
    year = bool(taglib._read_text(tag, "year"))
    return {f.desc: [str(t) for t in f.text] for f in tag.getall("TXXX") if f.desc.upper() in OLD
            and (year or f.desc.upper() != "TRAKTORRELEASEDATE")}


def look(path):
    """Found oder None. Liest nur; unlesbare Dateien gelten als in Ordnung."""
    ext = os.path.splitext(path)[1].lower()
    try:
        if ext == ".flac":
            keeps, gone = _flac_plan(FLAC(taglib._open_path(path)).tags or {})
            return Found(path, "artist", keeps, tuple(gone)) if gone else None
        if ext == ".mp3":
            gone = _id3_plan(taglib._load_mp3_id3(path)[0])
            return Found(path, "traktor", "", tuple(gone)) if gone else None
    except Exception:
        pass
    return None


def log_path():
    return os.path.join(statelib.config_dir(), LOG)


def _note(entry):
    with open(log_path(), "a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, ensure_ascii=False) + "\n")


def clean(path, run):
    """Aufräumen und vorher merken, was wegging; `run` kennzeichnet den Durchgang. True bei Erfolg."""
    try:
        if path.lower().endswith(".mp3"):
            tag, had = taglib._load_mp3_id3(path)
            gone = _id3_plan(tag)
            if not gone:
                return True
            _note({"run": run, "path": path, "gone": gone})
            for frame in [f for f in tag.getall("TXXX") if f.desc in gone]:
                tag.delall(frame.HashKey)
            return taglib._save_tag(tag, path, **taglib._id3_save_kwargs(tag, had))
        audio = taglib._patient(lambda: FLAC(taglib._open_path(path)), path)
        keeps, gone = _flac_plan(audio.tags or {})
        if not gone:
            return True
        _note({"run": run, "path": path, "gone": gone})
        for name in gone:
            if name != "albumartist":
                del audio.tags[name]
        if "albumartist" in gone:
            audio.tags["albumartist"] = [keeps]
        return taglib._save_audio(audio, path)
    except Exception as exc:
        return taglib._err(exc)


def last_run():
    """Einträge des letzten Durchgangs, der sich noch zurückholen lässt."""
    out = []
    try:
        with open(log_path(), encoding="utf-8") as fh:
            for line in fh:
                try:
                    entry = json.loads(line)
                except ValueError:
                    continue  # Absturz mitten in der Zeile
                if out and out[0]["run"] != entry["run"]:
                    out = []
                out.append(entry)
    except (OSError, KeyError, TypeError):
        return []
    return [] if out and out[0].get("back") else out


def restore(entry):
    """Eine Datei wieder so herstellen, wie sie vor dem Aufräumen war. Andere Änderungen seither bleiben."""
    path, gone = entry["path"], entry["gone"]
    try:
        if path.lower().endswith(".mp3"):
            tag, had = taglib._load_mp3_id3(path)
            for desc, text in gone.items():
                tag.add(TXXX(encoding=3, desc=desc, text=text))
            return taglib._save_tag(tag, path, **taglib._id3_save_kwargs(tag, had))
        audio = taglib._patient(lambda: FLAC(taglib._open_path(path)), path)
        for name, values in gone.items():
            audio.tags[name] = [*(audio.tags.get(name) or [])[:1], *values] if name == "albumartist" else values
        return taglib._save_audio(audio, path)
    except Exception as exc:
        return taglib._err(exc)


def restored(run):
    """Der Durchgang ist zurückgeholt und wird nicht noch einmal angeboten."""
    _note({"run": f"{run} zurück", "back": True, "path": "", "gone": {}})
