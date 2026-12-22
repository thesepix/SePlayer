"""Musikserver zum Ausprobieren der Handy-App, ohne echte Sammlung: Antworten wie gonic, erfundene Alben, erzeugte Töne.

    python handy/tools/testserver.py [Port]

Im nachgebauten Handy heißt die Adresse http://10.0.2.2:4747, Benutzer „tester“, Passwort „geheim“.
Unter /log steht, was die App gemeldet hat; /set?queue=pc tut so, als hätte der PC weitergespielt, /set?slow=20 bremst
„gehört“ und /set?rate=<Titel-ID>:<Sterne> bewertet am PC."""
import hashlib
import io
import json
import math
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
    ("Einzelalbum", "Betonfieber", "Amen im Stiegenhaus", [5, 5]),
]
SECONDS = 24
dirs, songs, albums, stars, hearts, log = {}, {}, {}, {}, {}, []
state = {"queue": None, "slow": 0.0}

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
                      "coverArt": here, "path": f"{folder}/{n:02} Titel.wav"}


def tone(key):
    rate, freq = 22050, 180 + 25 * int(key[3:])
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setparams((1, 2, rate, 0, "NONE", ""))
        w.writeframes(b"".join(struct.pack("<h", int(3000 * math.sin(2 * math.pi * freq * i / rate)))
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


tones = {k: tone(k) for k in songs}
pictures = {k: picture(k) for k in albums}


def song(key):
    out = {**songs[key], "size": len(tones[key])}
    return {**out, "userRating": stars[key]} if stars[key] else out  # wie gonic: 0 fehlt


def album(key, full=False):
    out = {**albums[key], **({"starred": hearts[key]} if key in hearts else {})}
    return {**out, "song": [song(s) for s, v in songs.items() if v["albumId"] == key]} if full else out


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
    if name == "getStarred2":
        return {"starred2": {"album": [album(k) for k in hearts]}}
    if name == "search3":
        want = one("query").casefold()
        return {"searchResult3": {
            "album": [album(k) for k, a in albums.items() if want in (a["name"] + a["displayArtist"]).casefold()],
            "song": [song(k) for k, s in songs.items() if want in s["title"].casefold()]}}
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
            return self.send(b"ok")
        if name in ("stream", "getCoverArt") and "error" not in answer("ping", p):
            log.append([time.strftime("%H:%M:%S"), name, p["id"][0], self.headers.get("Range")])
            return (self.send(tones[p["id"][0]], "audio/wav") if name == "stream"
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
