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
    """{Datei: Sterne}, die am Server stehen, in den Dateien dieses Ordners aber fehlen (früher am Handy vergeben)."""
    found = {}

    def walk(here, folder_id):
        folders, songs = client.rated_directory(folder_id)
        for name, (_song, stars) in songs:
            path = os.path.join(here, name)
            if stars and path not in skip and os.path.isfile(path) and not taglib.read_rating(path):
                found[path] = stars
        for name, child in folders:
            if os.path.isdir(os.path.join(here, name)):
                walk(os.path.join(here, name), child)
    parts = relative_parts(folder, library.root)
    start = library._folder(parts) if parts else None
    if start is not None:
        walk(os.path.join(library.root, *split_path("/".join(parts))), start)
    return found
