"""Lesen/Schreiben von Audio-Tags: Metadaten, Sternebewertungen (mehrere Felder), Cover.

Bewertungen folgen RATING_SPEC.md (gemeinsame Regel mit SeNMLsync):
  ID3 (MP3/WAV/AIFF): schreibt POPM „Windows Media Player 9 Series“ (1/64/128/196/255) +
                      POPM „traktor@native-instruments.de“ (51/102/153/204/255);
                      liest alle POPM (eine 0–255-Bereichstabelle) + TXXX:RATING MM (0–100)
  FLAC/OGG:           schreibt RATING (20–100) + RATING WMP (51–255); liest zusätzlich FMPS_RATING
  M4A/MP4:            vorerst nicht unterstützt

Robustheit: letzter Fehler landet in `last_error`; Windows-Pfade > 259 Zeichen bekommen
automatisch den \\\\?\\-Präfix; read-only-Dateien werden einmalig schreibbar gemacht.
"""
import base64
import os
import re
import stat
import time

from mutagen import File as MutagenFile
from mutagen import MutagenError
from mutagen.id3 import (APIC, COMM, ID3, POPM, TALB, TBPM, TCOM, TCON, TDRC, TIT2,
                         TPE1, TPE2, TPOS, TPUB, TRCK, TXXX, UFID, ID3NoHeaderError)

AUDIO_EXTENSIONS = {
    ".mp3", ".flac", ".ogg", ".oga", ".wav", ".opus",
    ".m4a", ".aac", ".wma", ".aif", ".aiff",
}

# Rating-Skalen nach RATING_SPEC.md (gemeinsam mit SeNMLsync — Änderungen in beiden Repos!)
STARS_TO_WMP = {1: 1, 2: 64, 3: 128, 4: 196, 5: 255}        # POPM „Windows Media Player 9 Series“
STARS_TO_TRAKTOR = {1: 51, 2: 102, 3: 153, 4: 204, 5: 255}  # POPM traktor@…, RATING WMP, NML RANKING
STARS_TO_100 = {1: 20, 2: 40, 3: 60, 4: 80, 5: 100}         # Vorbis RATING
STAR_TO_POPM = STARS_TO_TRAKTOR  # Abwärtskompatibilität

POPM_WMP = "Windows Media Player 9 Series"
POPM_TRAKTOR = "traktor@native-instruments.de"
# Lese-Priorität der POPM-E-Mails (kleiner = wichtiger); nicht gelistete -> nach "" (leer)
POPM_PRIORITY = [POPM_WMP.lower(), POPM_TRAKTOR, "no@email", "musicbee", ""]

TEXT_FIELDS = {
    "title": (["TIT2"], "title"),
    "artist": (["TPE1"], "artist"),
    "album": (["TALB"], "album"),
    "albumartist": (["TPE2"], "albumartist"),
    "composer": (["TCOM"], "composer"),
    "genre": (["TCON"], "genre"),
    "year": (["TDRC", "TYER", "TORY"], "date"),
    "track": (["TRCK"], "tracknumber"),
    "disc": (["TPOS"], "discnumber"),
    "comment": (["COMM"], "comment"),
}

# Weitere Angaben: Feld -> (ID3, Vorbis). Namen wie bei Picard und Traktor; geschrieben werden das Tempo und die aus ONLINE_FIELDS.
EXTRA_FIELDS = {
    "bpm": ("TBPM", ("BPM",)),
    "key": ("TKEY", ("INITIALKEY", "KEY")),
    "label": ("TPUB", ("LABEL", "ORGANIZATION", "PUBLISHER")),
    "catalog": ("TXXX:CATALOGNUMBER", ("CATALOGNUMBER",)),
    "mb_album": ("TXXX:MusicBrainz Album Id", ("MUSICBRAINZ_ALBUMID",)),
    "mb_group": ("TXXX:MusicBrainz Release Group Id", ("MUSICBRAINZ_RELEASEGROUPID",)),
    "mb_track": ("UFID:http://musicbrainz.org", ("MUSICBRAINZ_TRACKID",)),
}
ONLINE_FIELDS = ("label", "catalog", "mb_album", "mb_group", "mb_track")

ID3_FRAME_CLASS = {
    "title": TIT2, "artist": TPE1, "album": TALB, "albumartist": TPE2,
    "composer": TCOM, "genre": TCON, "year": TDRC, "track": TRCK, "disc": TPOS,
}

VORBIS_RATING_FIELDS = ["RATING", "RATING WMP", "FMPS_RATING"]

last_error = None


def _err(exc):
    global last_error
    last_error = f"{type(exc).__name__}: {exc}"
    return False


def _open_path(path):
    """Windows: Pfade > 259 Zeichen brauchen den \\\\?\\-Präfix."""
    if os.name == "nt" and len(path) > 259:
        return "\\\\?\\" + os.path.abspath(path)
    return path


def _ensure_tags(audio):
    """Stellt sicher, dass audio.tags existiert (FLAC ohne VORBIS_COMMENT usw.)."""
    if audio.tags is None:
        if not hasattr(audio, "add_tags"):
            raise RuntimeError("Datei hat keine Tag-Struktur")
        audio.add_tags()
    return audio.tags


def _id3_save_kwargs(tags, had_tag=True):
    """ID3-Version erhalten: v2.3 bleibt v2.3, v2.4 bleibt v2.4, neu angelegt -> v2.3
    (mutagen speichert sonst immer v2.4). Für Nicht-ID3-Tags: keine Argumente."""
    if tags is None or not hasattr(tags, "getall"):
        return {}
    version = getattr(tags, "version", (2, 4, 0)) if had_tag else (2, 3, 0)
    if tuple(version) >= (2, 4, 0):
        return {"v2_version": 4}
    _to_v23(tags)
    return {"v2_version": 3, "v23_sep": None}  # None: mehrere Werte bleiben getrennt


# gibt es offiziell erst seit v2.4, Picard und andere schreiben sie aber auch in v2.3: nicht wegwerfen
_KEEP_IN_V23 = ("TSOA", "TSOP", "TSOT", "TSST", "TMOO", "TDRL", "TDEN", "TDTG", "RVA2", "EQU2")


def _to_v23(tags):
    """mutagen rechnet beim Lesen alles auf v2.4 um. In einer v2.3-Datei muss das Jahr aber in TYER stehen, sonst sehen
    es Windows und andere Programme nicht."""
    keep = [f for key in _KEEP_IN_V23 for f in tags.getall(key)]
    day = _frame_text(next(iter(tags.getall("TDRC")), None))
    keep += [f for f in tags.getall("TDRC") if len(day) == 7]  # „1997-07“ passt nicht in TYER und TDAT
    tags.update_to_v23()
    for frame in keep:
        tags.add(frame)


def _patient(call, path):
    """`call()`, bis zu dreimal, solange die Datei gesperrt ist; ein Schreibschutz wird aufgehoben. Andere Fehler gehen
    gleich nach oben. mutagen verpackt Systemfehler in seinen eigenen: der echte steckt in `args`."""
    for last in (False, False, True):
        try:
            return call()
        except (PermissionError, MutagenError) as exc:
            if last or not isinstance(exc.args[0] if isinstance(exc, MutagenError) and exc.args else exc, PermissionError):
                raise
        try:
            if not os.access(path, os.W_OK):
                os.chmod(path, stat.S_IMODE(os.stat(path).st_mode) | stat.S_IWRITE)
        except OSError:
            pass
        time.sleep(0.3)


def _open_to_write(path):
    return _patient(lambda: MutagenFile(_open_path(path)), path)


def _save_audio(audio, path, **kwargs):
    try:
        _patient(lambda: audio.save(**kwargs), path)
        return True
    except Exception as exc:
        return _err(exc)


def _load_mp3_id3(path):
    """ID3v2 einer MP3 zum Bearbeiten laden -> (tag, had_tag).
    load_v1=False: sonst übernimmt mutagen Felder aus dem ID3v1-Tag am Dateiende (Kommentar,
    Jahr …) ins ID3v2-Tag, und sie landen beim Speichern dauerhaft dort.
    Nur wenn die Datei wirklich kein Tag hat, gibt es ein leeres. Jeder andere Fehler (gesperrt, Netz weg, beschädigt)
    geht nach oben: sonst ersetzte das Speichern alle vorhandenen Tags durch das eine neue."""
    try:
        return _patient(lambda: ID3(_open_path(path), load_v1=False), path), True
    except ID3NoHeaderError:
        return ID3(), False


def _id3v1_tail(path):
    """Vorhandenes ID3v1-Tag am Dateiende (128 Bytes, ggf. mit erweitertem TAG+-Block davor)."""
    with open(_open_path(path), "rb") as fh:
        fh.seek(0, os.SEEK_END)
        size = fh.tell()
        if size < 128:
            return b""
        fh.seek(-128, os.SEEK_END)
        last = fh.read(128)
        if last[:3] != b"TAG":
            return b""
        if size >= 355:
            fh.seek(-355, os.SEEK_END)
            ext = fh.read(227)
            if ext[:4] == b"TAG+":
                return ext + last
        return last


def _restore_id3v1_tail(path, tail):
    """Original-ID3v1 nach dem Speichern Byte für Byte wieder anhängen."""
    if not tail:
        return
    with open(_open_path(path), "rb+") as fh:
        fh.seek(0, os.SEEK_END)
        size = fh.tell()
        ext = tail[:-128]
        if ext and size >= len(ext):
            fh.seek(-len(ext), os.SEEK_END)
            if fh.read(len(ext)) == ext:  # TAG+ blieb stehen -> nur den 128-Byte-Teil anhängen
                tail = tail[-128:]
        fh.seek(0, os.SEEK_END)
        fh.write(tail)


def _save_tag(tag, path, **kwargs):
    """ID3v2 einer MP3 speichern, mit Retry bei Sperre. Ein vorhandenes ID3v1-Tag bleibt
    byte-identisch: mutagen würde es sonst aus den v2-Daten neu erzeugen (v1=UPDATE) und z. B.
    den v1-Kommentar verlieren -> mit v1=REMOVE speichern und das Original wieder anhängen.
    (Bis v1.3.53 rief sich die Funktion selbst auf -> Endlosrekursion; war ungenutzt.)"""
    from mutagen.id3 import ID3v1SaveOptions
    try:
        tail = _patient(lambda: _id3v1_tail(path), path)
        _patient(lambda: tag.save(_open_path(path), v1=ID3v1SaveOptions.REMOVE, **kwargs), path)
        _patient(lambda: _restore_id3v1_tail(path, tail), path)
        return True
    except Exception as exc:
        return _err(exc)


def is_audio_file(path):
    return os.path.splitext(path)[1].lower() in AUDIO_EXTENSIONS


def _ceil_div(a, b):
    return -(-a // b)


def _raw_number(raw):
    try:
        return float(str(raw).strip().split("/")[0].replace(",", "."))
    except (TypeError, ValueError):
        return None


def stars_from_255(raw):
    """0–255-Rohwert (POPM, RATING WMP, NML RANKING) -> Sterne. Eine Bereichstabelle für
    BEIDE 0–255-Skalen (WMP 1/64/128/196/255 und Traktor 51/102/153/204/255).
    Niemals die Skala aus der Größe raten (POPM 64 = 2 Sterne, nicht 4)."""
    v = _raw_number(raw)
    if v is None or v <= 0:
        return 0
    v = int(round(v))
    if v <= 54:
        return 1
    if v <= 115:
        return 2
    if v <= 175:
        return 3
    if v <= 229:
        return 4
    return 5


def stars_from_100(raw):
    """0–100-Rohwert (Vorbis RATING, TXXX:RATING MM) -> Sterne; 1–5 gilt direkt als Sterne."""
    v = _raw_number(raw)
    if v is None or v <= 0:
        return 0
    v = int(round(v))
    if v <= 5:
        return v
    if v <= 29:
        return 1
    if v <= 49:
        return 2
    if v <= 69:
        return 3
    if v <= 89:
        return 4
    return 5


def stars_from_fmps(raw):
    """FMPS_RATING: 0.0–1.0 (Spec) -> ×5 gerundet; ältere SePlayer schrieben 0–5."""
    text = str(raw).strip()
    v = _raw_number(text)
    if v is None or v <= 0:
        return 0
    if "." in text or "," in text or v <= 1.0:
        return max(0, min(5, int(round(v * 5))))
    return max(0, min(5, int(v)))


def _normalize_stars(raw):
    """Veraltet (rät die Skala aus der Größe) — nur noch für Abwärtskompatibilität.
    Neue Logik: stars_from_255 / stars_from_100 / stars_from_fmps je nach Feld."""
    v = _raw_number(raw)
    if v is None or v <= 0:
        return 0
    if v > 100:
        return stars_from_255(v)
    return stars_from_100(v)


def _popm_rank(email):
    e = (email or "").strip().lower()
    return POPM_PRIORITY.index(e) if e in POPM_PRIORITY else len(POPM_PRIORITY)


def _rating_candidates(audio):
    """Alle Rating-Felder in Lese-Priorität: Liste (Anzeigename, Rohwert, Sterne)."""
    out = []
    tags = getattr(audio, "tags", None)
    if tags is None:
        return out
    if hasattr(tags, "getall"):  # ID3 (MP3/WAV/AIFF)
        popms = sorted(tags.getall("POPM"), key=lambda f: _popm_rank(f.email))
        for f in popms:
            label = f"POPM „{f.email}“" if f.email else "POPM (leere E-Mail)"
            out.append((label, f.rating, stars_from_255(f.rating)))
        for txxx in tags.getall("TXXX"):
            if txxx.desc.upper().replace("_", " ") == "RATING MM":
                raw = txxx.text[0] if txxx.text else ""
                out.append(("TXXX:RATING MM (veraltet)", raw, stars_from_100(raw)))
        return out
    if _is_mp4(audio):
        return out  # M4A: laut Spec vorerst nicht unterstützt
    for key, conv in (("RATING", stars_from_100), ("RATING WMP", stars_from_255),
                      ("FMPS_RATING", stars_from_fmps)):
        values = tags.get(key)
        if values:
            out.append((key, values[0], conv(values[0])))
    return out


def _is_mp4(audio):
    return type(audio).__name__ in ("MP4", "EasyMP4") or "mp4" in type(audio).__module__


def _frame_text(frame):
    text = getattr(frame, "text", None)
    if text:
        return str(text[0]) if isinstance(text, (list, tuple)) else str(text)
    return ""


def _read_text(tags, field):
    id3_keys, vorbis_key = TEXT_FIELDS[field]
    if hasattr(tags, "getall"):
        for key in id3_keys:
            frames = tags.getall(key)
            if frames:
                return _frame_text(frames[0])
        return ""
    values = tags.get(vorbis_key)
    return str(values[0]) if values else ""


def _id3_extra(tags, spec):
    """Die Frames zu einem Eintrag aus EXTRA_FIELDS; bei TXXX zählt Groß/Klein nicht."""
    kind, _colon, desc = spec.partition(":")
    if kind == "TXXX":
        return [f for f in tags.getall("TXXX") if f.desc.casefold() == desc.casefold()]
    return [f for f in tags.getall(kind) if kind != "UFID" or f.owner == desc]


def _read_extra(tags, field):
    spec, names = EXTRA_FIELDS[field]
    if hasattr(tags, "getall"):
        frames = _id3_extra(tags, spec)
        if frames and spec.startswith("UFID"):
            return frames[0].data.decode("ascii", "ignore")
        return _frame_text(frames[0]).strip() if frames else ""
    for name in names:
        try:
            values = tags.get(name)
        except (KeyError, ValueError):
            continue
        if values:
            return str(values[0]).strip()
    return ""


def _write_extra(tags, fields):
    for field in ("bpm", *ONLINE_FIELDS):
        if field not in fields:
            continue
        spec, names = EXTRA_FIELDS[field]
        value = fields[field]
        if hasattr(tags, "getall"):
            for frame in _id3_extra(tags, spec):
                tags.delall(frame.HashKey)
            kind, _colon, desc = spec.partition(":")
            if value:
                tags.add(TXXX(encoding=3, desc=desc, text=[value]) if kind == "TXXX" else
                         UFID(owner=desc, data=value.encode("ascii")) if kind == "UFID" else
                         {"TBPM": TBPM, "TPUB": TPUB}[kind](encoding=3, text=[value]))
        else:
            for name in names:
                if name in tags:
                    del tags[name]
            if value:
                tags[names[0]] = [value]


def _keep_date(tags, fields):
    """Im Player steht nur das Jahr. Bleibt es gleich, bleibt in der Datei auch das genaue Datum."""
    year = str(fields.get("year") or "").strip()
    if len(year) == 4 and _read_text(tags, "year").startswith(year):
        return {k: v for k, v in fields.items() if k != "year"}
    return fields


def _only_new(tags, fields):
    """Was schon so dasteht, nicht noch einmal schreiben: Eine Datei kann mehrere Künstler oder Genres haben, der Player zeigt
    nur den ersten Wert, die anderen gingen verloren. Bei „1/12“ bleibt das „von 12“ stehen."""
    out = {}
    for key, value in fields.items():
        old = _read_text(tags, key) if key in TEXT_FIELDS else None
        if key in ("track", "disc") and old and value and "/" not in value and "/" in old:
            value = f"{value}/{old.split('/', 1)[1]}"
        if key == "comment" or not value or value != old:
            out[key] = value
    return out


DJ_FIELD = "DJTAGS"
_DJ_MP4 = "----:com.apple.iTunes:" + DJ_FIELD


def _read_dj(tags):
    """Eigenes Feld mit den DJ-Tags (siehe djtags.py)."""
    if hasattr(tags, "getall"):
        return next((_frame_text(f) for f in tags.getall("TXXX") if f.desc.upper() == DJ_FIELD), "")
    for key in (DJ_FIELD, _DJ_MP4):
        try:
            values = tags.get(key)
        except (KeyError, ValueError):
            continue
        if values:
            value = values[0]
            return value.decode("utf-8", "replace") if isinstance(value, bytes) else str(value)
    return ""


def _old_comment(tags):
    """Die längste Fassung des Kommentars: das alte ID3v1-Feld ist nach 30 Zeichen abgeschnitten."""
    if hasattr(tags, "getall"):
        found = [_frame_text(f) for f in tags.getall("COMM") if f.desc in ("", "ID3v1 Comment")]
    else:
        found = []
        for key in ("comment", "\xa9cmt"):
            try:
                found += [str(v) for v in tags.get(key) or []]
            except (KeyError, ValueError):
                continue
    return max(found, key=len, default="").strip("\0 ")


RATED_FIELD = "SEPLAYER_RATED"  # wann der Nutzer die Sterne vergeben oder bestätigt hat, „2026-12-23“


def _read_rated(tags):
    if hasattr(tags, "getall"):
        return next((_frame_text(f) for f in tags.getall("TXXX") if f.desc.upper() == RATED_FIELD), "")
    try:
        return str((tags.get(RATED_FIELD) or [""])[0])
    except (KeyError, ValueError, TypeError):
        return ""


def read_marks(path):
    """(Bewertungsdatum, Sterne im Feld, das Traktor schreibt, oder None). Traktor lässt andere Felder stehen."""
    try:
        audio = MutagenFile(_open_path(path))
        if audio is None or audio.tags is None:
            return "", None
        own = next((s for label, _raw, s in _rating_candidates(audio) if label == "RATING WMP" or POPM_TRAKTOR in label), None)
        return _read_rated(audio.tags), own
    except Exception:
        return "", None


def _set_rated(tags, stars, confirm):
    """Datum neben die Sterne schreiben; ohne `confirm` bleibt ein vorhandenes, ohne Sterne verschwindet es."""
    text = time.strftime("%Y-%m-%d") if confirm else _read_rated(tags)
    if hasattr(tags, "getall"):
        for frame in [f for f in tags.getall("TXXX") if f.desc.upper() == RATED_FIELD]:
            tags.delall(frame.HashKey)
        if stars and text:
            tags.add(TXXX(encoding=3, desc=RATED_FIELD, text=[text]))
    elif stars and text:
        tags[RATED_FIELD] = text
    elif RATED_FIELD in tags:
        del tags[RATED_FIELD]


def read_dj(path):
    """Nur (DJ-Tags, Kommentar), schnell genug für die ganze Sammlung."""
    try:
        if path.lower().endswith(".mp3"):
            tags = ID3(_open_path(path), load_v1=False)
        else:
            tags = getattr(MutagenFile(_open_path(path)), "tags", None)
        if tags is None:
            return "", ""
        return _read_dj(tags), _old_comment(tags)
    except Exception:
        return "", ""


def write_dj(path, text):
    """DJ-Tags schreiben, sonst nichts; leer löscht das Feld. True bei Erfolg."""
    global last_error
    last_error = None

    def put(tags):
        for frame in [f for f in tags.getall("TXXX") if f.desc.upper() == DJ_FIELD]:
            tags.delall(frame.HashKey)
        if text:
            tags.add(TXXX(encoding=3, desc=DJ_FIELD, text=[text]))
    try:
        if path.lower().endswith(".mp3"):
            tag, had_tag = _load_mp3_id3(path)
            put(tag)
            return _save_tag(tag, path, **_id3_save_kwargs(tag, had_tag))
        audio = _open_to_write(path)
        if audio is None:
            return _err(RuntimeError("Datei nicht lesbar"))
        had_tag = audio.tags is not None
        tags = _ensure_tags(audio)
        if hasattr(tags, "getall"):
            put(tags)
            return _save_audio(audio, path, **_id3_save_kwargs(tags, had_tag))
        key = _DJ_MP4 if _is_mp4(audio) else DJ_FIELD
        if text:
            tags[key] = [text.encode("utf-8") if _is_mp4(audio) else text]
        elif key in tags:
            del tags[key]
        return _save_audio(audio, path)
    except Exception as exc:
        return _err(exc)


def read_rating_fields(path):
    """Alle erkannten Rating-Felder in Lese-Priorität als {Anzeigename (Rohwert): Sterne 0-5}
    (für den Reiter „Bewertungsfelder“)."""
    try:
        audio = MutagenFile(_open_path(path))
    except Exception:
        return {}
    if audio is None:
        return {}
    return {f"{label} = {raw}": stars for label, raw, stars in _rating_candidates(audio)}


def read_rating(path):
    """Bewertung 0-5 nach RATING_SPEC.md: erstes Feld mit Wert > 0 in Lese-Priorität
    (ID3: POPM WMP9 > traktor > no@email > MusicBee > leere E-Mail > übrige > TXXX:RATING MM;
    Vorbis: RATING > RATING WMP > FMPS_RATING; M4A: 0)."""
    return read_rating_or_none(path) or 0


def read_rating_or_none(path):
    """Wie `read_rating`; None, wenn die Datei nicht lesbar ist (das ist nicht dasselbe wie 0 Sterne)."""
    try:
        audio = MutagenFile(_open_path(path))
    except Exception:
        return None
    return None if audio is None else _stars(audio)


def _stars(audio):
    return next((stars for _label, _raw, stars in _rating_candidates(audio) if stars > 0), 0)


def _set_id3_rating(tags, stars):
    """POPM WMP9 + POPM traktor setzen, alle anderen POPM + TXXX:RATING MM entfernen;
    höchsten Wiedergabezähler übernehmen. Andere Frames (PRIV:TRAKTOR4 …) bleiben."""
    count = 0
    for f in tags.getall("POPM"):
        count = max(count, int(getattr(f, "count", 0) or 0))
    tags.delall("POPM")
    for key in [k for k in tags.keys() if k.upper().startswith("TXXX:")]:
        if key[5:].upper().replace("_", " ") == "RATING MM":
            del tags[key]
    if stars > 0:
        tags.add(POPM(email=POPM_WMP, rating=STARS_TO_WMP[stars], count=count))
        tags.add(POPM(email=POPM_TRAKTOR, rating=STARS_TO_TRAKTOR[stars], count=count))
    elif count > 0:
        tags.add(POPM(email=POPM_WMP, rating=0, count=count))  # Zähler nicht verlieren


def _set_vorbis_rating(tags, stars):
    for key in ("RATING", "RATING WMP", "FMPS_RATING"):
        if key in tags:
            del tags[key]
    if stars > 0:
        tags["RATING"] = str(STARS_TO_100[stars])
        tags["RATING WMP"] = str(STARS_TO_TRAKTOR[stars])


def write_rating(path, stars, confirm=True):
    """Bewertung 0-5 nach RATING_SPEC.md in alle Rating-Felder des Formats schreiben.
    True bei Erfolg. `confirm`: Der Nutzer hat die Sterne jetzt vergeben, das heutige Datum kommt dazu.

    MP3/WAV/AIFF (ID3): POPM „Windows Media Player 9 Series“ (1/64/128/196/255) +
      POPM „traktor@native-instruments.de“ (51/102/153/204/255); ID3-Version bleibt erhalten.
    FLAC/OGG: RATING (20–100) + RATING WMP (51–255); FMPS_RATING wird entfernt.
    M4A/MP4: vorerst nicht unterstützt (False + last_error).
    """
    global last_error
    last_error = None
    stars = max(0, min(5, int(stars)))
    try:
        if path.lower().endswith(".mp3"):
            tag, had_tag = _load_mp3_id3(path)
            _set_id3_rating(tag, stars)
            _set_rated(tag, stars, confirm)
            return _save_tag(tag, path, **_id3_save_kwargs(tag, had_tag))
        audio = _open_to_write(path)
        if audio is None:
            return _err(RuntimeError("Datei nicht lesbar"))
        if _is_mp4(audio):
            return _err(RuntimeError("Bewertung für M4A/MP4 wird noch nicht unterstützt"))
        had_tag = audio.tags is not None
        tags = _ensure_tags(audio)
        if hasattr(tags, "getall"):  # WAV/AIFF mit ID3
            _set_id3_rating(tags, stars)
            _set_rated(tags, stars, confirm)
            return _save_audio(audio, path, **_id3_save_kwargs(tags, had_tag))
        _set_vorbis_rating(tags, stars)
        _set_rated(tags, stars, confirm)
        return _save_audio(audio, path)
    except Exception as exc:
        return _err(exc)


RIFF_INFO_MAP = {
    "INAM": "title", "IART": "artist", "IPRD": "album", "IGNR": "genre",
    "ICRD": "year", "ICMT": "comment", "ITRK": "track", "IPRT": "disc",
    "ICOP": None, "ISFT": None,
}


def _read_riff_info(path):
    """RIFF-INFO-Tags aus einer WAV-Datei lesen (INAM=Titel, IART=Interpret …)."""
    info = {}
    try:
        with open(_open_path(path), "rb") as fh:
            head = fh.read(12)
            if len(head) < 12 or head[:4] != b"RIFF" or head[8:12] != b"WAVE":
                return info
            while True:
                header = fh.read(8)
                if len(header) < 8:
                    break
                cid = header[:4]
                size = int.from_bytes(header[4:8], "little")
                if cid == b"LIST":
                    form = fh.read(4)
                    end = fh.tell() + size - 4
                    if form == b"INFO":
                        while fh.tell() + 8 <= end:
                            sub = fh.read(8)
                            if len(sub) < 8:
                                break
                            sid = sub[:4]
                            ssize = int.from_bytes(sub[4:8], "little")
                            data = fh.read(ssize + (ssize & 1))
                            try:
                                info[sid.decode("ascii", "ignore")] = data.rstrip(b"\x00").decode("utf-8", "ignore")
                            except Exception:
                                pass
                    else:
                        fh.seek(end)
                else:
                    fh.seek(size + (size & 1), 1)
    except OSError:
        pass
    return info


def read_metadata(path):
    """Liest alle Tags einer Audiodatei (inkl. technischer Infos)."""
    meta = {key: "" for key in (*TEXT_FIELDS, *EXTRA_FIELDS, "date")}
    meta.update({
        "duration": 0.0, "bitrate": 0, "sample_rate": 0, "channels": 0,
        "size": 0, "rating": 0, "djtags": "", "old_comment": "", "rated": "",
        "filename": os.path.basename(path),
        "ext": os.path.splitext(path)[1].lstrip(".").lower(),
        "path": path,
    })
    meta["title"] = ""  # Fallback auf Dateinamen erst ganz am Ende
    try:
        meta["size"] = os.path.getsize(path)
    except OSError:
        pass
    try:
        audio = MutagenFile(_open_path(path))
    except Exception:
        audio = None
    if audio is not None:
        meta["rating"] = _stars(audio)
        info = getattr(audio, "info", None)
        if info is not None:
            meta["duration"] = float(getattr(info, "length", 0.0) or 0.0)
            meta["bitrate"] = int(getattr(info, "bitrate", 0) or 0) // 1000
            meta["sample_rate"] = int(getattr(info, "sample_rate", 0) or 0)
            meta["channels"] = int(getattr(info, "channels", 0) or 0)
        tags = getattr(audio, "tags", None)
        if tags is not None:
            for field in TEXT_FIELDS:
                meta[field] = _read_text(tags, field)
            meta["djtags"], meta["old_comment"] = _read_dj(tags), _old_comment(tags)
            meta["rated"] = _read_rated(tags)
            for field in EXTRA_FIELDS:
                meta[field] = _read_extra(tags, field)
            meta["date"] = meta["year"]
            meta["year"] = meta["year"][:4]
            meta["track"] = meta["track"].split("/")[0]
            meta["disc"] = meta["disc"].split("/")[0]
        if meta["ext"] == "wav":
            # WAV ohne (vollständige) ID3-Tags: RIFF-INFO als Fallback
            info = _read_riff_info(path)
            for riff_key, field in RIFF_INFO_MAP.items():
                if field and riff_key in info and not meta[field]:
                    meta[field] = info[riff_key]
            if not meta["title"]:
                meta["title"] = os.path.splitext(meta["filename"])[0]
            meta["year"] = meta["year"][:4]
            meta["track"] = meta["track"].split("/")[0]
            meta["disc"] = meta["disc"].split("/")[0]
    if not meta["title"]:
        meta["title"] = os.path.splitext(meta["filename"])[0]
    return meta


def has_title(path):
    try:
        tags = getattr(MutagenFile(_open_path(path)), "tags", None)
        return tags is not None and bool(_read_text(tags, "title").strip())
    except Exception:
        return False


def _write_id3(tag, fields):
    fields = _only_new(tag, _keep_date(tag, fields))
    _write_extra(tag, fields)
    for key, frame_cls in ID3_FRAME_CLASS.items():
        if key in fields:
            try:
                tag.delall(frame_cls.__name__)
            except KeyError:
                pass
            if fields[key]:
                tag.add(frame_cls(encoding=3, text=[fields[key]]))
    if "comment" in fields:
        try:
            tag.delall("COMM")
        except KeyError:
            pass
        if fields["comment"]:
            tag.add(COMM(encoding=3, lang="eng", desc="", text=[fields["comment"]]))


def _write_vorbis(tags, fields):
    fields = _only_new(tags, _keep_date(tags, fields))
    _write_extra(tags, fields)
    for key, (_id3_keys, vorbis_key) in TEXT_FIELDS.items():
        if key in fields:
            if fields[key]:
                tags[vorbis_key] = [fields[key]]
            elif vorbis_key in tags:
                del tags[vorbis_key]


def tidy_track(text):
    """Titelnummern stehen immer zweistellig da: „1“ wird „01“, „1/12“ wird „01/12“."""
    return re.sub(r"^\s*([1-9])\s*(?=$|/)", r"0\1", text or "")


def pad_track(path):
    """Die Titelnummer einer Datei zweistellig machen; „von 12“ dahinter bleibt. True, wenn sie es danach ist."""
    try:
        tags = getattr(MutagenFile(_open_path(path)), "tags", None)
        text = _read_text(tags, "track") if tags is not None else ""
    except Exception as exc:
        return _err(exc)
    if not text and path.lower().endswith(".wav"):
        text = read_metadata(path)["track"]  # stand nur in den RIFF-Angaben
    return tidy_track(text) == text or write_metadata(path, {"track": text})


def write_metadata(path, fields):
    """Text-Tags schreiben (leerer Wert löscht das Feld). True bei Erfolg."""
    global last_error
    last_error = None
    if "track" in fields:
        fields = {**fields, "track": tidy_track(fields["track"])}
    try:
        if path.lower().endswith(".mp3"):
            # direkt über ID3 (ohne v1-Übernahme, v1 bleibt byte-identisch) — wie write_rating
            tag, had_tag = _load_mp3_id3(path)
            _write_id3(tag, fields)
            return _save_tag(tag, path, **_id3_save_kwargs(tag, had_tag))
        audio = _open_to_write(path)
        if audio is None:
            return _err(RuntimeError("Datei nicht lesbar"))
        if audio.tags is not None and hasattr(audio.tags, "getall"):
            _write_id3(audio.tags, fields)
            return _save_audio(audio, path, **_id3_save_kwargs(audio.tags))
        had_tag = audio.tags is not None
        tags = _ensure_tags(audio)  # MP3/WAV ohne Tag: legt ID3 an
        if hasattr(tags, "getall"):
            _write_id3(tags, fields)
            return _save_audio(audio, path, **_id3_save_kwargs(tags, had_tag))
        _write_vorbis(tags, fields)
        return _save_audio(audio, path)
    except Exception as exc:
        return _err(exc)


def read_cover(path):
    """Cover-Bilddaten (bytes) aus den Tags lesen, oder None wenn keines vorhanden."""
    try:
        audio = MutagenFile(_open_path(path))
    except Exception:
        return None
    if audio is None or audio.tags is None:
        return None
    tags = audio.tags
    if hasattr(tags, "getall"):
        apic = tags.getall("APIC")
        if apic:
            return apic[0].data
        return None
    pictures = getattr(audio, "pictures", None)
    if pictures:
        return pictures[0].data
    block = tags.get("METADATA_BLOCK_PICTURE")
    if block:
        try:
            return base64.b64decode(block[0])
        except Exception:
            return None
    return None


def write_cover(path, image_bytes, mime="image/png"):
    """Cover setzen (image_bytes=None entfernt das Cover). True bei Erfolg."""
    global last_error
    last_error = None
    try:
        ext = os.path.splitext(path)[1].lower()
        if ext == ".mp3":
            tag, had_tag = _load_mp3_id3(path)
            tag.delall("APIC")
            if image_bytes:
                tag.add(APIC(encoding=3, mime=mime, type=3, desc="Cover", data=image_bytes))
            return _save_tag(tag, path, **_id3_save_kwargs(tag, had_tag))
        audio = _open_to_write(path)
        if audio is None:
            return _err(RuntimeError("Datei nicht lesbar"))
        if _is_mp4(audio):
            return _err(RuntimeError("Cover für M4A/MP4 wird noch nicht unterstützt"))
        if ext in (".wav", ".aif", ".aiff"):
            # ID3 im RIFF/AIFF-Container über mutagen — NICHT ID3(path) direkt, das würde
            # einen ID3-Kopf vor den RIFF-Header schreiben (bis v1.3.53).
            had_tag = audio.tags is not None
            tags = _ensure_tags(audio)
            tags.delall("APIC")
            if image_bytes:
                tags.add(APIC(encoding=3, mime=mime, type=3, desc="Cover", data=image_bytes))
            return _save_audio(audio, path, **_id3_save_kwargs(tags, had_tag))
        if ext in (".ogg", ".oga"):
            tags = _ensure_tags(audio)
            if image_bytes:
                tags["METADATA_BLOCK_PICTURE"] = [base64.b64encode(image_bytes).decode("ascii")]
            elif "METADATA_BLOCK_PICTURE" in tags:
                del tags["METADATA_BLOCK_PICTURE"]
            return _save_audio(audio, path)
        _ensure_tags(audio)
        if image_bytes:
            from mutagen.flac import Picture
            pic = Picture()
            pic.type = 3
            pic.mime = mime
            pic.desc = "Cover"
            pic.data = image_bytes
            audio.clear_pictures()
            audio.add_picture(pic)
        else:
            audio.clear_pictures()
        return _save_audio(audio, path)
    except Exception as exc:
        return _err(exc)


def remove_cover(path):
    return write_cover(path, None)
