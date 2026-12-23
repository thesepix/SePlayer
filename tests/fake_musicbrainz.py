"""Nachgebautes MusicBrainz für Tests: Künstler und ihre Veröffentlichungen, ohne Netz."""
import io
import json
import urllib.error
from unittest import mock
from urllib.parse import parse_qs, urlsplit

from seplayer import missing


class FakeMusicBrainz:
    def __init__(self):
        self.artists = []     # (ID, Name, [(ID, Titel, Art, Zusätze, Datum)])
        self.busy = 0         # so viele Anfragen lang überlastet
        self.offline = False
        self.calls = []

    def start(self, case):
        for patcher in (mock.patch.object(missing.urllib.request, "urlopen", self._open),
                        mock.patch.object(missing, "PAUSE", 0), mock.patch.object(missing, "WAITS", (0, 0))):
            patcher.start()
            case.addCleanup(patcher.stop)
        return self

    def _open(self, request, timeout=None):
        url = urlsplit(request.full_url)
        params = {k: v[0] for k, v in parse_qs(url.query).items()}
        self.calls.append((url.path.rsplit("/", 1)[-1], params))
        if self.offline:
            raise urllib.error.URLError("kein Netz")
        if self.busy:
            self.busy -= 1
            raise urllib.error.HTTPError(request.full_url, 503, "busy", {}, None)
        if url.path.endswith("release-group"):
            groups = next(r for i, _n, r in self.artists if i == params["artist"])
            at = int(params["offset"])
            data = {"release-groups": [{"id": i, "title": t, "primary-type": k, "secondary-types": x, "first-release-date": d}
                                       for i, t, k, x, d in groups[at:at + int(params["limit"])]]}
        else:
            name = params["query"].split('"')[1].casefold()
            data = {"artists": [{"id": i, "name": n} for i, n, _r in self.artists if name in n.casefold()]}
        return io.BytesIO(json.dumps(data).encode())
