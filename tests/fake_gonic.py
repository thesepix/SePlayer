"""Kleiner nachgebauter gonic-Server für Tests: Antworten wie gonic 0.23.0, Zustand im Speicher."""
import hashlib
import json
import threading
import time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

USER, PASSWORD = "tester", "geheim"


class FakeGonic:
    def __init__(self, files):
        """files: Pfade relativ zum Musikordner, wie der Server sie kennt."""
        self.songs = {f"tr-{i}": f for i, f in enumerate(files, 1)}
        self.dirs, self.bookmarks, self.queue = {}, {}, None
        self.artists, self.artist_stars = {}, []  # ID -> Name (aus den Tags); IDs mit Herz
        self.stars, self.lists = [], {}  # Album-IDs; Playlist-ID -> [Name, Titel-IDs, Besitzer]
        for path in files:
            parts = path.split("/")[:-1]
            for n in range(1, len(parts) + 1):
                self.dirs.setdefault("/".join(parts[:n]), f"al-{len(self.dirs) + 1}")
        self.ratings = {}  # Titel-ID -> Sterne
        self.log, self.delay = [], 0.0
        self.plays, self.now = [], []  # Gehörtes: (Pfad, Beginn); läuft gerade: Pfad
        self.reject, self.slow = "", 0  # Grund, aus dem ListenBrainz ablehnt; Sekunden, die es braucht
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode()
                url = urlsplit(self.path)
                time.sleep(outer.delay)
                answer = outer.answer(url.path.rsplit("/", 1)[-1].removesuffix(".view"), parse_qs(body), url.query)
                data = json.dumps({"subsonic-response": {"status": "ok", "version": "1.15.0", **answer}}).encode()
                try:
                    self.send_response(200)
                    self.end_headers()
                    self.wfile.write(data)
                except OSError:
                    pass

            def log_message(self, *args):
                pass
        self.http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.http.daemon_threads = True
        self.url = f"http://127.0.0.1:{self.http.server_port}"
        threading.Thread(target=self.http.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()

    def close(self):
        self.http.shutdown()
        self.http.server_close()

    def calls(self, name):
        return [p for n, p in self.log if n == name]

    def id(self, path):
        return next(i for i, p in self.songs.items() if p == path)

    recent = ()  # Ordner, zuletzt gehört zuerst

    def phone_plays(self, current, paths, seconds, client="Tempus", ago=0.0):
        self.queue = {"ids": [self.id(p) for p in paths], "current": self.id(current), "position": int(seconds * 1000),
                      "by": client, "changed": time.time() - ago}

    def _child(self, song):
        path = self.songs[song]
        rating = {"userRating": self.ratings[song]} if self.ratings.get(song) else {}  # wie gonic: 0 fehlt
        return {"id": song, "isDir": False, "path": path, "artist": "Band", **rating,
                "title": path.rsplit("/", 1)[-1].rsplit(".", 1)[0]}

    def answer(self, name, params, query):
        def one(key):
            return params[key][0]

        def error(code, message):
            return {"status": "failed", "error": {"code": code, "message": message}}
        self.log.append((name, params))
        assert not query, "Zugangsdaten gehören nicht in die Adresse"
        if one("u") != USER or one("t") != hashlib.md5((PASSWORD + one("s")).encode()).hexdigest():
            return error(40, "invalid password")
        if name == "getIndexes":
            top = [{"id": i, "name": d} for d, i in self.dirs.items() if "/" not in d]
            return {"indexes": {"index": [{"name": "#", "artist": top}]}}
        if name in ("getAlbumList2", "getAlbum"):
            inside = {i: [s for s, p in self.songs.items() if p.rpartition("/")[0] == d] for d, i in self.dirs.items()}
            if name == "getAlbumList2" and one("type") == "recent":
                return {"albumList2": {"album": [{"id": self.dirs[d]} for d in self.recent]}}
            if name == "getAlbumList2":
                return {"albumList2": {"album": [{"id": i, "songCount": len(s)} for i, s in inside.items() if s]}}
            return {"album": {"id": one("id"), "song": [self._child(s) for s in inside[one("id")]]}}
        if name == "getMusicDirectory":
            here = next((d for d, i in self.dirs.items() if i == one("id")), None)
            if here is None:
                return error(70, "couldn't find a directory with that id")
            child = [{"id": i, "isDir": True, "title": d.rsplit("/", 1)[-1]} for d, i in self.dirs.items()
                     if d.rpartition("/")[0] == here]
            child += [self._child(s) for s, p in self.songs.items() if p.rpartition("/")[0] == here]
            return {"directory": {"id": one("id"), "name": here, "child": child}}
        if name == "search3":
            want = one("query").casefold()
            hits = [self._child(s) for s in self.songs if want in self._child(s)["title"].casefold()]
            return {"searchResult3": {"song": hits[:int(params.get("songCount", ["20"])[0])]}}
        if name == "getBookmarks":
            return {"bookmarks": {"bookmark": [{"entry": self._child(s), "comment": c, "position": p}
                                               for s, (p, c) in self.bookmarks.items()]}}
        if name == "getStarred2":
            names = {i: d for d, i in self.dirs.items()}
            return {"starred2": {"album": [{"id": i, "name": "Album " + names[i].rsplit("/", 1)[-1], "displayArtist": "Band"}
                                           for i in reversed(self.stars)],
                                 "artist": [{"id": i, "name": self.artists[i]} for i in reversed(self.artist_stars)]}}
        if name == "getArtists":
            return {"artists": {"index": [{"name": "#", "artist": [{"id": i, "name": n}
                                                                   for i, n in self.artists.items()]}]}}
        if name in ("getPlaylists", "getPlaylist"):
            def shown(key, entries):
                title, songs, owner = self.lists[key]
                out = {"id": key, "name": title, "owner": owner, "songCount": len(songs),
                       "changed": f"{title}{songs}"}
                # wie gonic: verschwundene Dateien zählen in der Übersicht mit, fehlen aber in den Einträgen
                return {**out, "entry": [self._child(s) for s in songs if s in self.songs]} if entries else out
            if name == "getPlaylists":
                return {"playlists": {"playlist": [shown(k, False) for k in self.lists]}}
            return {"playlist": shown(one("id"), True)} if one("id") in self.lists else error(70, "playlist not found")
        if any(s not in self.songs for k in ("songId", "songIdToAdd") for s in params.get(k, [])):
            return error(70, "couldn't find a track with that id")
        if name == "scrobble":
            if self.reject:
                return error(0, f"error when submitting: {self.reject}")
            if one("id") not in self.songs:
                return error(0, "error finding track: record not found")
            time.sleep(self.slow)  # gonic wartet auf ListenBrainz
            if one("submission") == "true":
                self.plays.append((self.songs[one("id")], int(one("time")) / 1000))
            else:
                self.now.append(self.songs[one("id")])
        elif name == "setRating":
            if one("id") not in self.songs:
                return error(0, "fetch track: record not found")
            self.ratings[one("id")] = int(one("rating"))
        elif name == "star" and "artistId" in params:
            self.artist_stars.append(one("artistId"))
        elif name == "unstar" and "artistId" in params:
            self.artist_stars.remove(one("artistId"))
        elif name == "star":
            self.stars.append(one("albumId"))
        elif name == "unstar":
            self.stars = [s for s in self.stars if s != one("albumId")]
        elif name == "createPlaylist" and params.get("playlistId", [""])[0] in self.lists:
            self.lists[one("playlistId")][:2] = [one("name"), params.get("songId", [])]
            return {"playlist": {"id": one("playlistId")}}
        elif name == "createPlaylist":
            key = f"pl-{len(self.lists) + 1}"
            self.lists[key] = [one("name"), params.get("songId", []), USER]
            return {"playlist": {"id": key}}
        elif name == "deletePlaylist":
            del self.lists[one("id")]
        elif name == "updatePlaylist":
            entry = self.lists[one("playlistId")]
            entry[0] = params.get("name", [entry[0]])[0]
            gone = {int(i) for i in params.get("songIndexToRemove", [])}
            entry[1] = [s for i, s in enumerate(entry[1]) if i not in gone] + params.get("songIdToAdd", [])
        elif name == "createBookmark":
            self.bookmarks[one("id")] = (int(one("position")), params.get("comment", [""])[0])
        elif name == "deleteBookmark":
            self.bookmarks.pop(one("id"), None)
        elif name == "savePlayQueue":
            self.queue = {"ids": params["id"], "current": params.get("current", [""])[0],
                          "position": int(params.get("position", ["0"])[0]),
                          "by": one("c"), "changed": time.time()}
        elif name == "getPlayQueue" and self.queue:
            q = self.queue
            changed = datetime.fromtimestamp(q["changed"], timezone.utc).isoformat().replace("+00:00", "123Z")
            return {"playQueue": {"username": USER, "current": q["current"], "position": q["position"],
                                  "changedBy": q["by"], "changed": changed,
                                  "entry": [self._child(s) for s in q["ids"]]}}
        return {}
