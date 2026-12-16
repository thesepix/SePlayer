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
        for path in files:
            parts = path.split("/")[:-1]
            for n in range(1, len(parts) + 1):
                self.dirs.setdefault("/".join(parts[:n]), f"al-{len(self.dirs) + 1}")
        self.log, self.delay = [], 0.0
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

    def phone_plays(self, current, paths, seconds, client="Tempus", ago=0.0):
        self.queue = {"ids": [self.id(p) for p in paths], "current": self.id(current), "position": int(seconds * 1000),
                      "by": client, "changed": time.time() - ago}

    def _child(self, song):
        path = self.songs[song]
        return {"id": song, "isDir": False, "path": path, "artist": "Band",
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
        if name == "getMusicDirectory":
            here = next((d for d, i in self.dirs.items() if i == one("id")), None)
            if here is None:
                return error(70, "couldn't find a directory with that id")
            child = [{"id": i, "isDir": True, "title": d.rsplit("/", 1)[-1]} for d, i in self.dirs.items()
                     if d.rpartition("/")[0] == here]
            child += [self._child(s) for s, p in self.songs.items() if p.rpartition("/")[0] == here]
            return {"directory": {"id": one("id"), "name": here, "child": child}}
        if name == "getBookmarks":
            return {"bookmarks": {"bookmark": [{"entry": self._child(s), "comment": c, "position": p}
                                               for s, (p, c) in self.bookmarks.items()]}}
        if name == "createBookmark":
            self.bookmarks[one("id")] = (int(one("position")), params.get("comment", [""])[0])
        elif name == "deleteBookmark":
            self.bookmarks.pop(one("id"), None)
        elif name == "savePlayQueue":
            self.queue = {"ids": params["id"], "current": one("current"), "position": int(one("position")),
                          "by": one("c"), "changed": time.time()}
        elif name == "getPlayQueue" and self.queue:
            q = self.queue
            changed = datetime.fromtimestamp(q["changed"], timezone.utc).isoformat().replace("+00:00", "123Z")
            return {"playQueue": {"username": USER, "current": q["current"], "position": q["position"],
                                  "changedBy": q["by"], "changed": changed,
                                  "entry": [self._child(s) for s in q["ids"]]}}
        return {}
