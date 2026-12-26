"""Nachgebautes MusicBrainz und Discogs für Tests: Künstler und ihre Veröffentlichungen, ohne Netz."""
import io
import json
import re
import urllib.error
from unittest import mock
from urllib.parse import parse_qs, urlsplit

from seplayer import missing


class FakeMusicBrainz:
    def __init__(self):
        self.artists = []     # (ID, Name, [(ID, Titel, Art, Zusätze, Datum)])
        self.editions = {}    # {ID der Veröffentlichung: [(Datum, [[Titel, …], …])]}
        self.busy = 0         # so viele Anfragen lang überlastet
        self.offline = False
        self.calls = []
        self.discogs = []     # (ID, Name, [Einträge wie in der Antwort von Discogs])
        self.details = {}     # {ID der Ausgabe: Antwort}
        self.token = "abc"
        self.images, self.photos = {}, {}   # {Adresse: Bild}, {Künstler: [Adressen]}
        self.styled = []     # Treffer der Albumsuche: {"title": "Künstler - Album", "style": [...]}
        self.pressings = {}   # {Gruppe: [Ausgaben wie in der Antwort]}
        self.discogs_calls = []
        self.archive, self.fronts = [], {}   # gefragte Kennungen, {Kennung: Bild}
        self.labels, self.label_pages = [], {}   # [(ID, Name, [Ausgaben])], {Nummer bei Discogs: (Name, [Einträge])}
        self.about, self.found = {}, []      # {Künstler: weitere Angaben}, Treffer der Suche nach seinen Platten

    def start(self, case):
        for patcher in (mock.patch.object(missing.urllib.request, "urlopen", self._open),
                        mock.patch.object(missing, "PAUSE", 0), mock.patch.object(missing, "WAITS", (0, 0))):
            patcher.start()
            case.addCleanup(patcher.stop)
        return self

    def _open(self, request, timeout=None):
        url = urlsplit(request.full_url)
        params = {k: v[0] for k, v in parse_qs(url.query).items()}
        if url.netloc == "coverartarchive.org":
            self.archive.append(url.path.split("/")[2])
            if self.archive[-1] not in self.fronts:
                raise urllib.error.HTTPError(request.full_url, 404, "", {}, None)
            return io.BytesIO(self.fronts[self.archive[-1]])
        if url.netloc == "i.discogs.com":
            return io.BytesIO(self.images[request.full_url])
        if url.netloc == "api.discogs.com":
            return self._discogs(request, url.path, params)
        self.calls.append((url.path.rsplit("/", 1)[-1], params))
        if self.offline:
            raise urllib.error.URLError("kein Netz")
        if self.busy:
            self.busy -= 1
            raise urllib.error.HTTPError(request.full_url, 503, "busy", {}, None)
        if url.path.endswith("/label"):
            names = [n.casefold() for n in params["query"].split('"')[1::2]]
            data = {"labels": [{"id": i, "name": n} for i, n, _r in self.labels if any(x in n.casefold() for x in names)]}
        elif url.path.endswith("/release") and "label" in params:
            rows, at = next(r for i, _n, r in self.labels if i == params["label"]), int(params["offset"])
            data = {"release-count": len(rows), "releases": rows[at:at + int(params["limit"])]}
        elif url.path.endswith("/release") and "query" in params:
            names = params["query"].split(" AND ")[0].casefold().split('"')[1::2]
            data = {"releases": [{**r, "score": 100} for rs in self.pressings.values() for r in rs if r["title"].casefold() in names]}
        elif url.path.endswith("/recording"):
            names = params["query"].split(" AND ")[0].casefold().split('"')[1::2]
            data = {"recordings": [{"title": t["title"], "releases": [r]} for rs in self.pressings.values() for r in rs
                                   for m in r["media"] for t in m["tracks"] if t["title"].casefold() in names]}
        elif url.path.endswith("/release") and params["release-group"] in self.pressings:
            data = {"releases": self.pressings[params["release-group"]]}
        elif url.path.endswith("/release"):
            data = {"releases": [{"date": day, "media": [{"tracks": [{"title": t} for t in disc]} for disc in discs]}
                                 for day, discs in self.editions.get(params["release-group"], ())]}
        elif url.path.endswith("release-group"):
            groups = next(r for i, _n, r in self.artists if i == params["artist"])
            at = int(params["offset"])
            data = {"release-groups": [{"id": i, "title": t, "primary-type": k, "secondary-types": x, "first-release-date": d}
                                       for i, t, k, x, d in groups[at:at + int(params["limit"])]]}
        else:
            name = params["query"].split('"')[1].casefold()
            data = {"artists": [{"id": i, "name": n} for i, n, _r in self.artists if name in n.casefold()]}
        return io.BytesIO(json.dumps(data).encode())

    def _discogs(self, request, path, params):
        self.discogs_calls.append((path, params))
        fail = lambda code: urllib.error.HTTPError(request.full_url, code, "", {}, None)
        if request.get_header("Authorization") != f"Discogs token={self.token}":
            raise fail(401)
        if path == "/oauth/identity":
            data = {"id": 1, "username": "hoerer"}
        elif path == "/database/search" and params.get("type") == "label":
            data = {"results": [{"id": i, "title": n, "type": "label"} for i, (n, _r) in self.label_pages.items()]}
        elif path.startswith("/labels/"):
            data = {"pagination": {"pages": 1}, "releases": self.label_pages[int(path.split("/")[2])][1]}
        elif path == "/database/search" and "type" not in params:
            data = {"pagination": {"pages": 1}, "results": self.found}
        elif path == "/database/search" and "track" in params:
            data = {"results": [{"id": i} for i, d in self.details.items()
                                if params["track"] in [t["title"] for t in d.get("tracklist", ())]]}
        elif path == "/database/search" and params["type"] == "release":
            data = {"results": [{"id": i} for i, d in self.details.items() if d.get("title") == params["release_title"]]}
        elif path == "/database/search" and "release_title" in params:
            data = {"results": [r for r in self.styled if params["artist"] in r["title"]] if params["type"] == "master" else []}
        elif path == "/database/search":
            data = {"results": [{"id": i, "title": n, "type": "artist"} for i, n, _r in self.discogs]}
        elif re.fullmatch(r"/artists/\d+", path):
            urls = self.photos.get(int(path.split("/")[2]), [])
            data = {**self.about.get(int(path.split("/")[2]), {}), "images": [{"type": "secondary" if n else "primary", "uri": u} for n, u in enumerate(urls)][::-1]}
        elif path.startswith("/artists/"):
            rows = next(r for i, _n, r in self.discogs if str(i) == path.split("/")[2])
            page, size = int(params["page"]), int(params["per_page"])
            data = {"pagination": {"page": page, "pages": -(-len(rows) // size)}, "releases": rows[(page - 1) * size:page * size]}
        else:
            data = self.details.get(int(path.rsplit("/", 1)[-1]))
            if data is None:
                raise fail(404)
        return io.BytesIO(json.dumps(data).encode())


def pressing(i, group, title, artist, tracks, day="", label="", catalog="", country="GB", first="", status="Official"):
    """Ausgabe bei MusicBrainz; `tracks`: [(Titel, Sekunden)]."""
    credit = [{"name": artist, "joinphrase": ""}]
    return {"id": i, "title": title, "date": day, "country": country, "status": status, "artist-credit": credit,
            "release-group": {"id": group, "first-release-date": first or day},
            "label-info": [{"catalog-number": catalog, "label": {"name": label}}] if label else [],
            "media": [{"format": "CD", "tracks": [{"position": n, "title": t, "length": s * 1000, "artist-credit": credit,
                                                   "recording": {"id": f"rec-{t}"}} for n, (t, s) in enumerate(tracks, 1)]}]}


def issue(i, group, title, artist, catalog, label="l1", kind="Album", day="2005", status="Official"):
    """Ausgabe in der Liste eines Labels bei MusicBrainz."""
    return {"id": i, "title": title, "date": day, "status": status, "artist-credit": [{"name": artist}],
            "release-group": {"id": group, "title": title, "primary-type": kind, "secondary-types": []},
            "label-info": [{"catalog-number": catalog, "label": {"id": label}}]}


def single(i, title, form, year=2005, role="Main"):
    return {"id": i, "type": "release", "title": title, "format": form, "year": year, "role": role, "status": "Accepted"}


def master(i, title, main, year=2005, role="Main"):
    return {"id": i, "type": "master", "title": title, "main_release": main, "year": year, "role": role}


def details(*words, released=""):
    return {"formats": [{"name": words[0], "qty": "1", "descriptions": list(words[1:])}], "released": released}
