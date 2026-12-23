"""Genres zum Antippen: ein Hauptgenre und höchstens eine Unterart, in der Datei „Braindance, Glitch“. Die Unterarten
sind die, die in der Sammlung schon vorkamen. Dieselbe Liste steht in der Handy-App (Genres.kt), ein Test vergleicht sie."""
import re

from .check import _JUNK_GENRE

MAIN = {
    "Breakcore": ("Dancecore", "Oldschool", "Hardcore", "Drumandbass", "Drill and Bass", "Noise", "Harshnoise",
                  "Jungle", "Speedcore", "Mashcore", "Raggacore", "Chiptune", "Soundscape", "Experimental", "Metal",
                  "Industrial", "Acid", "Fuckedup", "Intro"),
    "Braindance": ("Glitch", "Acid", "Drill and Bass", "Melancholic", "Techno", "Noise", "Oldschool", "Electro",
                   "Ambient", "Chiptune", "Downtempo", "Jungle", "Breakcore", "Acoustic", "Uplifting", "Dub", "Shoegaze",
                   "Fuckedup", "Intro"),
    "Drill and Bass": ("Acid", "Glitch", "Melancholic", "Jungle", "Experimental", "Intro"),
    "Hardcore": ("Thunderdome", "Gabber", "Speedcore", "Terror", "Drumandbass", "Industrial", "Digital", "Experimental",
                 "Fuckedup", "Intro"),
    "Jungle": ("Drumandbass", "Oldschool", "Breakbeat", "Liquid", "Intro"),
    "Noise": ("Harshnoise", "Ambient", "Abstract", "Industrial", "Soundscape", "Drone", "Electro", "Fuckedup", "Intro"),
    "Ambient": ("Soundscape", "Drone", "Abstract", "Noise", "Intro"),
    "Techno": ("Acid", "Electro", "Minimal", "Rave", "House", "Industrial", "Intro"),
    "Micromusic": ("Chiptune", "Chipbreak", "Lo-Fi", "Skweee", "Intro"),
    "Hip-Hop": ("Instrumental", "Trip-Hop", "Rap", "Deutsch", "Intro"),
    "Soundtrack": ("Game", "Film", "Intro"),
    "Dub": ("Reggae", "Dubstep", "Intro"),
    "Rock": ("Punk", "Metal", "Indie", "Grunge", "Intro"),
    "Pop": ("Austropop", "Folk", "Intro"),
    "Jazz": ("Intro",),
    "Klassik": ("Piano", "Intro"),
}


def split(text):
    """„Braindance, Glitch“ -> [„Braindance“, „Glitch“]; nichtssagende Angaben wie „Other“ fallen weg."""
    parts = (p.strip() for p in re.split(r"[,;/]", text or ""))
    return list(dict.fromkeys(p for p in parts if p and not _JUNK_GENRE.match(p)))


def is_own(text):
    """Selbst eingetippt, also nicht in der Liste oben?"""
    parts = split(text)[:2]
    return bool(parts) and (parts[0] not in MAIN or len(parts) > 1 and parts[1] not in MAIN[parts[0]])


def table(own=()):
    """MAIN, ergänzt um selbst eingetippte wie „Footwork“ oder „Techno, Schranz“."""
    out = {main: list(subs) for main, subs in MAIN.items()}
    for text in own:
        main, sub = (*split(text)[:2], "", "")[:2]
        if main and sub not in out.setdefault(main, []) and sub:
            out[main].append(sub)
    return out


def choose(text, main, sub=""):
    """Nach dem Antippen: noch einmal dasselbe nimmt es wieder weg."""
    now = split(text)
    if not sub:
        return "" if now[:1] == [main] else main
    return main if now == [main, sub] else f"{main}, {sub}"
