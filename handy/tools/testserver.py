"""Musikserver zum Ausprobieren der Handy-App, ohne echte Sammlung: Antworten wie gonic, erfundene Alben, erzeugte Töne.

    python handy/tools/testserver.py [Port]

Im nachgebauten Handy heißt die Adresse http://10.0.2.2:4747, Benutzer „tester“, Passwort „geheim“.
Unter /log steht, was die App gemeldet hat, unter /lists, was in den Playlists steht; /set?queue=pc tut so, als hätte der PC weitergespielt, /set?slow=20 bremst
„gehört“, /set?drop=<Playlist>:<Titel-ID> nimmt am PC etwas aus einer Playlist /set?rate=<Titel-ID>:<Sterne>
bewertet am PC, /set?genre=<Titel-ID>:<Genre> ändert dort das Genre, /set?broken=<Titel-ID>,… liefert
statt dieser Titel eine Fehlermeldung."""
import hashlib
import io
import json
import math
import random
import struct
import sys
import time
import wave
import zlib
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

ALBUMS = [  # Ordner, Künstler, Titel, Sterne je Titel
    ("#MusicNew/Nachtbus Linie 7", "Kabelsalat", "Nachtbus Linie 7", [5, 3, 4, 0]),
    ("#MusicNew/Hidden Garden EP", "Oma Overdrive", "Hidden Garden EP", [5, 0, 0]),
    ("#MusicNew/Tiefdruckgebiet", "Mirelle Fuchs", "Tiefdruckgebiet", [0, 0, 0]),
    ("#MusicNew/Fertig", "Diskette Berlin", "Sommer im Archiv", [4, 2]),
    ("#MusicNew/Sammlung/Tief", "Diskette Berlin", "Zwei Ordner tief", [0, 0]),
    ("Lina Vektor/Kopfkino", "Lina Vektor", "Kopfkino", [3, 5, 0, 4]),
    ("Lina Vektor/Glas und Kupfer", "Lina Vektor", "Glas und Kupfer", [4, 4]),
    ("Sandra Beispiel/Katalog", "Sandra Beispiel", "ERR106: Sandra Beispiel - Nullträger", [4, 0]),
    ("Einzelalbum", "Betonfieber", "Amen im Stiegenhaus", [5, 5]),
    ("Plattenkiste/Große Kiste", "Verschiedene", "Große Kiste", [n % 6 for n in range(600)]),
]
ALBUMS += [(f"{chr(65 + n % 26)}-Band {n}", f"{chr(65 + n % 26)}-Band {n}", f"Platte {n}", [0, 3]) for n in range(60)]
GENRES = {"Hidden Garden EP": "Braindance, Glitch", "Kopfkino": "Breakcore", "Glas und Kupfer": "Techno, Acid",
          "Große Kiste": "Other"}
SECONDS = 24
dirs, songs, albums, stars, hearts, log = {}, {}, {}, {}, {}, []
state = {"queue": None, "slow": 0.0, "broken": []}

for folder, artist, title, given in ALBUMS:
    parts = folder.split("/")
    for n in range(1, len(parts) + 1):
        dirs.setdefault("/".join(parts[:n]), f"al-{len(dirs) + 1}")
    here = dirs[folder]
    albums[here] = {"id": here, "name": title, "displayArtist": artist, "coverArt": here, "songCount": len(given)}
    for n, s in enumerate(given, 1):
        key = f"tr-{len(songs) + 1}"
        stars[key] = s
        songs[key] = {"id": key, "title": f"Titel {n} von {title}", "displayArtist": artist, "albumId": here,
                      "album": title, "track": n, "discNumber": 1, "duration": SECONDS, "suffix": "wav",
                      "coverArt": here, "path": f"{folder}/{n:02} Titel.wav", "genre": GENRES.get(title, "")}


def tone(key):
    rate, freq = 22050, 180 + 25 * int(key[3:])
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setparams((1, 2, rate, 0, "NONE", ""))
        w.writeframes(b"".join(struct.pack("<h", int((3000 if int(key[3:]) % 2 else 24000) * math.sin(2 * math.pi * freq * i / rate)))
                               for i in range(rate * SECONDS)))
    return out.getvalue()


def picture(key):
    n, size = int(key[3:]), 300
    a, b = [(n * 67 + i * 80) % 200 + 30 for i in range(3)], [(n * 41 + i * 50) % 220 + 20 for i in range(3)]
    rows = b"".join(b"\0" + b"".join(bytes(a if (x // 50 + y // 50 + n) % 3 else b) for x in range(size))
                    for y in range(size))

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))


tones, SIZE = {}, 44 + 2 * 22050 * SECONDS
playlists = {f"pl-{n}": {"name": name, "songs": ids, "changed": str(n)} for n, (name, ids) in enumerate([
    ("DJ Breakcore", ["tr-1", "tr-2", "tr-3", *(k for k in songs if songs[k]["album"] == "Große Kiste")]),
    ("DJ Breakcore New", ["tr-2"]), ("DJ Breakcore Classic", []), ("DJ Breakcore B-Sides", ["tr-3"]),
    ("DJ Braindance", ["tr-16", "tr-17"]), ("DJ Braindance New", []),
    ("Breakcore Rundown 24", [f"tr-{n}" for n in range(1, 16)]), ("Fremde Liste", ["tr-1"])], 1)}
pictures = {k: picture(k) for k in albums}


def with_genre(out, text):
    """Wie gonic: ohne Genre fehlen die Felder, sonst steht das erste noch einmal einzeln da."""
    out = {k: v for k, v in out.items() if k != "genre"}
    parts = [p.strip() for p in text.split(",") if p.strip()]
    return {**out, "genre": parts[0], "genres": [{"name": p} for p in parts]} if parts else out


def song(key):
    out = with_genre({**songs[key], "size": SIZE}, songs[key]["genre"])
    return {**out, "userRating": stars[key]} if stars[key] else out  # wie gonic: 0 fehlt


def album(key, full=False):
    out = {**albums[key], **({"starred": hearts[key]} if key in hearts else {})}
    out = with_genre(out, next(s["genre"] for s in songs.values() if s["albumId"] == key))
    return {**out, "song": [song(s) for s, v in songs.items() if v["albumId"] == key]} if full else out


def playlist(key, full=False):
    p = playlists[key]
    out = {"id": key, "name": p["name"], "owner": "jemand" if p["name"] == "Fremde Liste" else "tester",
           "changed": p["changed"], "songCount": len(p["songs"])}
    return {**out, "entry": [song(s) for s in p["songs"]]} if full and p["songs"] else out


def error(code, text):
    return {"status": "failed", "error": {"code": code, "message": text}}


def answer(name, p):
    def one(key, default=""):
        return p.get(key, [default])[0]
    if one("u") != "tester" or one("t") != hashlib.md5(("geheim" + one("s")).encode()).hexdigest():
        return error(40, "invalid password")
    if name == "getIndexes":
        return {"indexes": {"index": [{"artist": [{"id": i, "name": d} for d, i in dirs.items() if "/" not in d]}]}}
    if name == "getMusicDirectory":
        here = next((d for d, i in dirs.items() if i == one("id")), None)
        if here is None:
            return error(70, "couldn't find a directory with that id")
        child = [{"id": i, "isDir": True, "title": d.rsplit("/", 1)[-1]} for d, i in dirs.items()
                 if d.rpartition("/")[0] == here]
        return {"directory": {"child": child + [song(s) for s, v in songs.items() if v["albumId"] == one("id")]}}
    if name == "getAlbum":
        if one("id") in albums:
            return {"album": album(one("id"), True)}
        return {"album": {"id": one("id"), "name": "", "song": []}} if one("id") in dirs.values() else error(70, "nicht da")
    if name == "getAlbumList2":
        if one("type") != "alphabeticalByName":
            keys = {"newest": list(albums), "recent": list(albums)[4:12], "random": random.sample(list(albums), 20)}[one("type")]
            return {"albumList2": {"album": [album(k) for k in keys[:int(one("size"))]]}}
        at = int(one("offset", "0"))
        return {"albumList2": {"album": [album(k) for k in sorted(albums, key=lambda k: albums[k]["name"])][at:at + int(one("size"))]}}
    if name == "getStarred2":
        return {"starred2": {"album": [album(k) for k in hearts],
                             "artist": [{"id": "ar-Lina Vektor", "name": "Lina Vektor", "albumCount": 2, "starred": "2026"}]}}
    if name == "search3":
        want = one("query").casefold()
        names = {a["displayArtist"] for a in albums.values()}
        return {"searchResult3": {
            "artist": [{"id": "ar-" + n, "name": n, "albumCount": 1} for n in sorted(names) if want in n.casefold()]
            if one("artistCount", "20") != "0" else [],
            "album": [album(k) for k, a in albums.items() if want in a["name"].casefold()],  # wie gonic: nur der Titel
            "song": [song(k) for k, s in songs.items() if want in s["title"].casefold()]}}
    if name == "getArtist":
        return {"artist": {"album": [album(k) for k, a in albums.items() if "ar-" + a["displayArtist"] == one("id")]}}
    if name == "getPlaylists":
        return {"playlists": {"playlist": [playlist(k) for k in playlists]}}
    if name == "getPlaylist":
        log.append([time.strftime("%H:%M:%S"), name, one("id")])
        return {"playlist": playlist(one("id"), True)} if one("id") in playlists else error(70, "nicht da")
    if name == "getPlayQueue" and state["queue"]:
        q = state["queue"]
        return {"playQueue": {**q, "entry": [song(s) for s in q["entry"]]}}
    if name == "getPlayQueue" or name == "ping":
        return {}
    log.append([time.strftime("%H:%M:%S"), name, {k: v if len(v) > 1 else v[0] for k, v in p.items() if k not in "utsvcf"}])
    if name == "setRating":
        stars[one("id")] = int(one("rating"))
    elif name == "star":
        hearts[one("albumId")] = datetime.now(timezone.utc).isoformat()
    elif name == "unstar":
        hearts.pop(one("albumId"), None)
    elif name == "savePlayQueue":
        state["queue"] = {"entry": p["id"], "current": one("current"), "position": int(one("position", "0")),
                          "changedBy": one("c"), "changed": datetime.now(timezone.utc).isoformat()}
    elif name == "createPlaylist":
        key = one("playlistId") or f"pl-{time.time_ns()}"
        old = playlists.get(key, {})
        playlists[key] = {"name": one("name", old.get("name")), "songs": p.get("songId", []), "changed": str(time.time())}
        return {"playlist": playlist(key, True)}
    elif name == "deletePlaylist":
        playlists.pop(one("id"), None)
    elif name == "updatePlaylist":
        if one("playlistId") not in playlists:
            return error(0, "find playlist")
        playlists[one("playlistId")]["songs"] += p.get("songIdToAdd", [])
        playlists[one("playlistId")]["changed"] = str(time.time())
    elif name == "scrobble":
        time.sleep(state["slow"])
    return {}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def send(self, data, kind="application/json"):
        start, status = 0, 200
        asked = self.headers.get("Range")
        if asked:
            start, status = int(asked.split("=")[1].split("-")[0]), 206
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(len(data) - start))
        if asked:
            self.send_header("Content-Range", f"bytes {start}-{len(data) - 1}/{len(data)}")
        self.end_headers()
        self.wfile.write(data[start:])

    def reply(self, body):
        url = urlsplit(self.path)
        name, p = url.path.rsplit("/", 1)[-1].removesuffix(".view"), {**parse_qs(url.query), **parse_qs(body)}
        if name == "log":
            return self.send(json.dumps(log, ensure_ascii=False).encode())
        if name == "set":
            if "queue" in p:
                state["queue"] = {"entry": [k for k, s in songs.items() if s["album"] == "Kopfkino"], "current": "tr-16",
                                  "position": 9000, "changedBy": "SePlayer", "changed": datetime.now(timezone.utc).isoformat()}
            if "slow" in p:
                state["slow"] = float(p["slow"][0])
            if "rate" in p:
                key, _, n = p["rate"][0].partition(":")
                stars[key] = int(n)
            if "genre" in p:
                key, _, text = p["genre"][0].partition(":")
                songs[key]["genre"] = text
            if "broken" in p:
                state["broken"] = p["broken"][0].split(",")
            if "drop" in p:
                key, _, one = p["drop"][0].partition(":")
                playlists[key]["songs"].remove(one)
                playlists[key]["changed"] = str(time.time())
            return self.send(b"ok")
        if name == "lists":
            return self.send(json.dumps({v["name"]: v["songs"][:30] for v in playlists.values()}).encode())
        if name == "stream" and p["id"][0] in state["broken"]:
            return self.send(json.dumps({"subsonic-response": {"status": "failed", "error": {"code": 70}}}).encode(), "application/json")
        if name in ("stream", "getCoverArt") and "error" not in answer("ping", p):
            log.append([time.strftime("%H:%M:%S"), name, p["id"][0], self.headers.get("Range")])
            return (self.send(tones.get(p["id"][0]) or tones.setdefault(p["id"][0], tone(p["id"][0])), "audio/wav") if name == "stream"
                    else self.send(pictures[p["id"][0]], "image/png"))
        out = {"subsonic-response": {"status": "ok", "version": "1.15.0", **answer(name, p)}}
        self.send(json.dumps(out).encode())

    def do_GET(self):
        self.reply("")

    def do_POST(self):
        self.reply(self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode())

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 4747
    print(f"Testserver auf Port {port}", flush=True)
    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()
