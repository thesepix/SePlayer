"""Genres zum Antippen: ein Hauptgenre und höchstens eine Unterart, in der Datei „Braindance, Glitch“. Die Unterarten
sind die, die in der Sammlung schon vorkamen. Dieselbe Liste steht in der Handy-App (Genres.kt), ein Test vergleicht sie."""
import re

from .check import _JUNK_GENRE

MAIN = {
    "Breakcore": ("Dancecore", "Oldschool", "Hardcore", "Drumandbass", "Drill and Bass", "Noise", "Harshnoise",
                  "Jungle", "Speedcore", "Mashcore", "Raggacore", "Chiptune", "Soundscape", "Experimental", "Metal",
                  "Industrial", "Acid"),
    "Braindance": ("Glitch", "Acid", "Drill and Bass", "Melancholic", "Techno", "Noise", "Oldschool", "Electro",
                   "Ambient", "Chiptune", "Downtempo", "Jungle", "Breakcore", "Acoustic", "Uplifting", "Dub", "Shoegaze"),
    "Drill and Bass": ("Acid", "Glitch", "Melancholic", "Jungle", "Experimental"),
    "Hardcore": ("Thunderdome", "Gabber", "Speedcore", "Terror", "Drumandbass", "Industrial", "Digital", "Experimental"),
    "Jungle": ("Drumandbass", "Oldschool", "Breakbeat", "Liquid"),
    "Noise": ("Harshnoise", "Ambient", "Abstract", "Industrial", "Soundscape", "Drone", "Electro"),
    "Ambient": ("Soundscape", "Drone", "Abstract", "Noise"),
    "Techno": ("Acid", "Electro", "Minimal", "Rave", "House", "Industrial"),
    "Micromusic": ("Chiptune", "Chipbreak", "Lo-Fi", "Skweee"),
    "Hip-Hop": ("Instrumental", "Trip-Hop", "Rap", "Deutsch"),
    "Soundtrack": ("Game", "Film"),
    "Dub": ("Reggae", "Dubstep"),
    "Rock": ("Punk", "Metal", "Indie", "Grunge"),
    "Pop": ("Austropop", "Folk"),
    "Jazz": (),
    "Klassik": ("Piano",),
}


def split(text):
    """„Braindance, Glitch“ -> [„Braindance“, „Glitch“]; nichtssagende Angaben wie „Other“ fallen weg."""
    parts = (p.strip() for p in re.split(r"[,;/]", text or ""))
    return list(dict.fromkeys(p for p in parts if p and not _JUNK_GENRE.match(p)))


def choose(text, main, sub=""):
    """Nach dem Antippen: noch einmal dasselbe nimmt es wieder weg."""
    now = split(text)
    if not sub:
        return "" if now[:1] == [main] else main
    return main if now == [main, sub] else f"{main}, {sub}"
