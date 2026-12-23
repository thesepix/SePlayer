"""Sterne und Genres vom Handy. Der Musikserver kann Dateien nicht ändern, deshalb legt die Handy-App Titel in
Playlists wie „Handy Sterne 4“ oder „Handy Genre Braindance, Glitch“; SePlayer schreibt das in die Dateien und nimmt
sie wieder heraus. Was es auf diesem Rechner (noch) nicht gibt, bleibt liegen. Ohne Oberfläche."""
import os
from dataclasses import dataclass, field

from . import tags as taglib
from .gonic import local_path, relative_parts, split_path

STARS, GENRE = "Handy Sterne ", "Handy Genre "
NOTHING = "ohne"  # „Handy Genre ohne“: Genre entfernen


def parse(name):
    """Name einer Playlist -> („rating“, 4), („genre“, „Braindance, Glitch“) oder None."""
    name = name or ""
    if name.startswith(STARS) and name[len(STARS):] in tuple("012345"):
        return "rating", int(name[len(STARS):])
    if name.startswith(GENRE) and name[len(GENRE):].strip():
        genre = name[len(GENRE):].strip()
        return "genre", "" if genre == NOTHING else genre
    return None


def owns(listed):
    return parse(listed.get("name")) is not None


@dataclass
class Post:
    """Was vom Handy da ist."""
    changes: dict = field(default_factory=dict)  # Datei -> {„rating“: 4, „genre“: …}
    boxes: list = field(default_factory=list)    # (Playlist-ID, Feld, Wert, {Titel-ID: Datei})


def pull(client, root):
    post = Post()
    mine = [p for p in client.playlists() if owns(p)
            and (p.get("owner") or client.user).casefold() == client.user.casefold()]
    for listed in sorted(mine, key=lambda p: str(p.get("changed") or "")):  # das Neueste gilt
        key, value = parse(listed["name"])
        there = {}
        for entry in client.playlist(listed["id"]).get("entry") or []:
            path = local_path(root, entry.get("path"))
            if path:
                there[entry["id"]] = path
                post.changes.setdefault(path, {})[key] = value
        post.boxes.append((listed["id"], key, value, there))
    return post


def clear(client, post, failed=()):
    """Erledigtes herausnehmen. Vorher neu gelesen: inzwischen kann am Handy etwas dazugekommen sein."""
    names = {p["id"]: p.get("name") for p in client.playlists()}
    for box, _key, _value, there in post.boxes:
        done = {song for song, path in there.items() if path not in failed}
        if box not in names or not done:
            continue
        listed = client.playlist(box)
        now = [e["id"] for e in listed.get("entry") or []]
        rest = [song for song in now if song not in done]
        if rest:
            client.create_playlist(names[box], rest, box)
        elif (listed.get("songCount") or 0) <= len(now):  # sonst stehen dort noch Titel, die der Server gerade nicht findet
            client.delete_playlist(box)


def missing_stars(client, library, folder, skip=()):
    """Unterschiede in diesem Ordner: ({Datei: Sterne}, die nur am Server stehen, {Datei: Sterne}, die ihm fehlen)."""
    found, lost = {}, {}

    def walk(here, folder_id):
        folders, songs = client.rated_directory(folder_id)
        for name, (_song, stars) in songs:
            path = os.path.join(here, name)
            if path in skip or not os.path.isfile(path):
                continue
            here_stars = taglib.read_rating(path)
            if stars and not here_stars:
                found[path] = stars
            elif here_stars and not stars:
                lost[path] = here_stars
        for name, child in folders:
            if os.path.isdir(os.path.join(here, name)):
                walk(os.path.join(here, name), child)
    parts = relative_parts(folder, library.root)
    start = library._folder(parts) if parts else None
    if start is not None:
        walk(os.path.join(library.root, *split_path("/".join(parts))), start)
    return found, lost


def lost_stars(client, root, seen, skip=(), count=100):
    """{Datei: Sterne}, die dem Server fehlen, bei den zuletzt dazugekommenen Alben. Umbenannte und verschobene Dateien
    sind für ihn neue Titel ohne Sterne. `seen` merkt sich {Album: Zahl der Titel}, damit jedes nur einmal drankommt."""
    lost = {}
    for album, songs in client.newest_albums(count):
        if seen.get(album) == songs:
            continue
        for server_path, stars in client.rated_album(album):
            path = None if stars else local_path(root, server_path)
            here = taglib.read_rating(path) if path and path not in skip else 0
            if here:
                lost[path] = here
        seen[album] = songs
    return lost
