"""Datei-Aktionen ohne Oberfläche: gemeinsam genutzt von der tkinter- und der Qt-Version."""
import contextlib
import glob
import os
import re
import shutil
import subprocess
import sys
import time

from .util import apply_filename_pattern

DEFAULT_PATTERN = "## - artist - title"
PLAIN_PATTERN = "artist - title"   # Einzeltitel ohne Nummern

EDIT_FIELDS = [
    ("title", "Titel"), ("artist", "Interpret"), ("album", "Album"),
    ("albumartist", "Albuminterpret"), ("composer", "Komponist"),
    ("genre", "Genre"), ("year", "Jahr"), ("track", "Track"), ("disc", "Disc"),
    ("comment", "Kommentar"),
]

RATING_WRITE_HINT = (
    "Beim Speichern wird die Bewertung nach RATING_SPEC.md geschrieben:\n"
    "MP3/WAV/AIFF: POPM „Windows Media Player 9 Series“ + POPM „traktor@native-instruments.de“ "
    "(andere POPM und TXXX:RATING MM werden entfernt)  ·  FLAC/OGG: RATING + RATING WMP "
    "(FMPS_RATING wird entfernt)  ·  M4A: noch nicht unterstützt"
)


def plan_save(tracks, field_values, prefill, stars, prefill_stars):
    """Entscheidet, was beim Speichern geschrieben wird.

    Einzel-Track: alles. Mehrfachauswahl: nur Felder, die sich vom gemeinsamen
    Vorbelegungs-Wert unterscheiden (leer vorbefüllt = unverändert lassen)."""
    multi = len(tracks) > 1
    fields = {}
    for key, value in field_values.items():
        if not multi or value != prefill.get(key, ""):
            fields[key] = value
    write_rating = (not multi) or stars != prefill_stars
    return fields, write_rating


# ---------- Umbenennen (Auto-Organize) ----------

def planned_names(tracks, pattern):
    """[(track, neuer Dateiname oder "")]"""
    planned = []
    for track in tracks:
        # ohne Nummer fällt sie im Namen weg; durchzuzählen ergäbe eine Reihenfolge, die es nicht gibt
        numbered = str(track.get("track") or "").strip()
        base = apply_filename_pattern(pattern if numbered else re.sub(r"#+[\s._-]*", "", pattern), track)
        ext = os.path.splitext(track["path"])[1]
        planned.append((track, base + ext if base else ""))
    return planned


def _rename(old, new, patience=3.0):
    """os.rename mit Geduld: Die Wiedergabe gibt eine Datei erst nach einem Moment frei (WinError 5, 32, 183)."""
    end = time.monotonic() + patience
    while True:
        try:
            os.rename(old, new)
            return
        except OSError as exc:
            if getattr(exc, "winerror", None) not in (5, 32, 183) or time.monotonic() > end:
                raise
            time.sleep(0.1)


def _same_file(a, b):
    try:
        return os.path.samefile(a, b)
    except OSError:
        return False


def rename_folder(old, new):
    """Benennt einen Ordner um; wirft OSError, wenn es nicht geht oder es den neuen schon gibt."""
    if os.path.exists(new) and os.path.normcase(old) != os.path.normcase(new):
        raise FileExistsError(f"Den Ordner „{os.path.basename(new)}“ gibt es schon.")
    _rename(old, new)


def rename_tracks(planned, guard=None):
    """Benennt um; `guard(path, target)` gibt die spielende Datei kurz frei und setzt sie am
    neuen Namen fort. Rückgabe: (umbenannt, übersprungen, Fehler) als Namenslisten."""
    guard = guard or (lambda *a, **k: contextlib.nullcontext())
    renamed, skipped, errors = [], [], []
    for track, new_name in planned:
        if not new_name:
            skipped.append(track["filename"])
            continue
        folder = os.path.dirname(track["path"])
        target = os.path.join(folder, new_name)
        if os.path.abspath(target) == os.path.abspath(track["path"]):
            skipped.append(track["filename"])
            continue
        base, ext = os.path.splitext(new_name)
        n = 1
        while os.path.exists(target) and not _same_file(track["path"], target):  # nur Groß und Klein anders: dieselbe Datei
            target = os.path.join(folder, f"{base} ({n}){ext}")
            n += 1
        try:
            with guard(track["path"], target):
                _rename(track["path"], target)
        except Exception as exc:
            errors.append(f"{track['filename']}: {exc}")
            continue
        track["path"] = target
        track["filename"] = os.path.basename(target)
        renamed.append(track["filename"])
    return renamed, skipped, errors


# ---------- Konvertieren ----------

def find_ffmpeg():
    try:
        import imageio_ffmpeg
        exe = imageio_ffmpeg.get_ffmpeg_exe()
        if exe and os.path.exists(exe):
            return exe
    except Exception:
        pass
    if getattr(sys, "frozen", False):
        for path in glob.glob(os.path.join(sys._MEIPASS, "ffmpeg*")):
            if os.path.isfile(path):
                return path
    return shutil.which("ffmpeg") or shutil.which("ffmpeg.exe")


def convert_target(track, fmt):
    return os.path.splitext(track["path"])[0] + (".flac" if fmt == "flac" else ".mp3")


def convert_file(src, dst, fmt, ffmpeg):
    codec = ["-c:a", "flac"] if fmt == "flac" else ["-c:a", "libmp3lame", "-b:a", "320k"]
    tmp = dst + ".teil"  # bricht es ab, liegt keine halbe Musikdatei da
    args = [ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-i", src, *codec, "-f", fmt, tmp]
    # sonst blitzt unter Windows je Datei ein Konsolenfenster auf
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        if subprocess.run(args, capture_output=True, stdin=subprocess.DEVNULL, creationflags=flags).returncode == 0:
            os.replace(tmp, dst)
            return True
    except OSError:
        pass
    with contextlib.suppress(OSError):
        os.remove(tmp)
    return False
