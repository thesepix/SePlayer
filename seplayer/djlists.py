"""DJ-Tags am Handy: je gewähltem Tag eine Playlist am Musikserver, in beide Richtungen abgeglichen. Kommt am Handy ein
Titel dazu, bekommt die Datei den Tag; fliegt er dort heraus, verliert sie ihn. Ohne Oberfläche.

Verglichen wird immer mit dem Stand des letzten Abgleichs (`Known`). Nur so ist zu unterscheiden, ob ein Titel am
Handy entfernt oder hier neu dazugekommen ist. Im Zweifel bleibt ein Tag stehen: ein Titel, den der Server nur nicht
mehr findet, und eine gelöschte Playlist nehmen niemandem etwas weg."""
import json
import os
from dataclasses import asdict, dataclass, field

from . import djtags
from . import state as statelib
from .gonic import GonicError, local_path

FILE = "dj_lists.json"
PREFIX = "DJ "
DEFAULT = tuple(f"{g}{s}" for g in djtags.GROUPS for s in ("", "/New", "/Classic"))


def list_name(want):
    return PREFIX + want.replace("/", " ")


def names_of(tags):
    """Namen der Playlists zu diesen Tags, zum Vergleichen."""
    return frozenset(list_name(t).casefold() for t in tags)


USUAL = names_of([*djtags.ASIDE, *djtags.GROUPS, *(f"{g}/{s}" for g in djtags.GROUPS for s in djtags.SUBS)])


def _key(path):
    return os.path.normcase(os.path.normpath(path))


def put_in(tags, want):
    """Am Handy in die Playlist gelegt: danach gehört der Titel wirklich dazu (siehe djtags.chosen)."""
    if want not in djtags.ASIDE:
        for aside in djtags.ASIDE:
            tags = djtags.remove(tags, aside)
        if "/" not in want:
            tags = djtags.remove(tags, want + "/B-Sides")
    return djtags.add(tags, want)


def take_out(tags, want):
    """Am Handy entfernt. In welchen Mixen ein Titel schon war, bleibt auch dann stehen, wenn er die ganze Gruppe
    verlässt; er gehört damit weiter zu ihr."""
    mixed = [] if "/" in want else [t for t in tags if t.casefold().startswith(f"{want}/Mixed/".casefold())]
    tags = djtags.remove(tags, want)
    for tag in mixed:
        tags = djtags.add(tags, tag)
    return tags


@dataclass
class Known:
    """Eine Playlist beim letzten Abgleich."""
    id: str = ""
    state: list = field(default_factory=list)    # [geändert, Anzahl] am Server; leer = beim nächsten Mal nachlesen
    entries: list = field(default_factory=list)  # [[Titel-ID, Datei hier oder ""]] in der Reihenfolge der Playlist


@dataclass
class Remote:
    """Eine Playlist jetzt."""
    id: str = ""            # leer: gibt es noch nicht
    state: list = field(default_factory=list)
    entries: list = field(default_factory=list)
    added: list = field(default_factory=list)    # am Handy dazugekommen (Dateien)
    removed: list = field(default_factory=list)  # am Handy entfernt
    first: bool = False     # zum ersten Mal verbunden, die Playlist gab es aber schon
    deleted: bool = False   # gab es beim letzten Mal, jetzt nicht mehr


class DjLists:
    def __init__(self):
        self.wants, self.known, self.server = [], {}, ""
        self.names = USUAL  # so heißen DJ-Playlists, auch die, die ein anderer Rechner führt
        try:
            with open(self._file(), encoding="utf-8") as fh:
                data = json.load(fh)
            self.wants = [w for w in data["wants"] if isinstance(w, str)]
            self.server = str(data.get("server") or "")
            self.known = {w: Known(str(k["id"]), list(k["state"]), [[str(i), str(p)] for i, p in k["entries"]])
                          for w, k in data["known"].items()}
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            pass  # ohne letzten Stand wird nur zusammengeführt, nie etwas entfernt

    @staticmethod
    def _file():
        return os.path.join(statelib.config_dir(), FILE)

    def save(self):
        try:
            with open(self._file() + ".tmp", "w", encoding="utf-8") as fh:
                json.dump({"server": self.server, "wants": self.wants,
                           "known": {w: asdict(k) for w, k in self.known.items()}}, fh, ensure_ascii=False)
            os.replace(self._file() + ".tmp", self._file())
            return True
        except OSError:
            return False

    def use(self, server):
        """Anderer Server oder Musikordner: der gemerkte Stand gilt dort nicht."""
        if server != self.server:
            self.server, self.known = server, {}

    def owns(self, listed):
        """Ist das eine DJ-Playlist fürs Handy (Antwort des Servers)? Im SePlayer steht das alles unter „DJ“. Welcher
        Rechner sie führt, ist egal: Die Auswahl der Tags kennt nur er, die Namen kennen alle."""
        return (listed.get("name") or "").casefold() in self.names or any(listed.get("name") == list_name(w) or (w in self.known and self.known[w].id == listed.get("id"))
                   for w in list(self.wants))

    def want_of(self, listed_id):
        return next((w for w in self.wants if w in self.known and self.known[w].id == listed_id), None)


# ---------- im Hintergrund ----------

def _listed(client):
    return [p for p in client.playlists() if (p.get("owner") or client.user).casefold() == client.user.casefold()]


def _state(listed):
    return [listed.get("changed"), listed.get("songCount")]


def _find(lists, known, want):
    """Über die ID, sonst über den Namen: manche Apps löschen eine Playlist beim Ändern und legen sie neu an."""
    return (next((p for p in lists if known and p["id"] == known.id), None)
            or next((p for p in lists if p.get("name") == list_name(want)), None))


def pull(client, library, wants, known):
    """Was hat sich am Server getan? {Tag: Remote}"""
    lists, out, fresh = _listed(client), {}, False
    for want in wants:
        base = known.get(want)
        there = _find(lists, base, want)
        if there is None:
            out[want] = Remote(deleted=base is not None)
            continue
        state = _state(there)
        if base and base.id == there["id"] and base.state == state:
            out[want] = Remote(there["id"], state, base.entries)
            continue
        paths = {i: p for i, p in base.entries if p and os.path.isfile(p)} if base else {}
        entries = [[e["id"], paths.get(e["id"]) or local_path(library.root, e.get("path")) or ""]
                   for e in client.playlist(there["id"]).get("entry") or []]
        before = {_key(p) for _i, p in base.entries if p} if base else set()
        now = {_key(p) for _i, p in entries if p}
        added = list(dict.fromkeys(p for _i, p in entries if p and _key(p) not in before))
        removed, ids = [], {i for i, _p in entries}
        for song, path in base.entries if base else ():
            if path and song not in ids and _key(path) not in now and os.path.isfile(path):
                if not fresh:
                    library.forget()
                    fresh = True
                if library.song_id(path) == song:  # sonst fehlt er nur, weil der Server ihn nicht mehr findet
                    removed.append(path)
        out[want] = Remote(there["id"], state, entries, added, removed, first=base is None)
    return out


def push(client, library, want, remote, paths, progress=lambda done, total: None, cancelled=lambda: False):
    """Playlist auf den Stand der Dateien bringen. Ergebnis: (Known, dem Server unbekannte Titel), oder None: am Handy
    wurde inzwischen wieder etwas geändert, oder abgebrochen. Dann ist nichts geschrieben."""
    wanted = {_key(p): p for p in paths}
    target, have = [], set()
    for song, path in remote.entries:
        key = _key(path) if path else song  # was es auf diesem Rechner nicht gibt, bleibt
        if key not in have and (not path or key in wanted):
            have.add(key)
            target.append([song, path])
    unknown, todo = 0, [p for key, p in wanted.items() if key not in have]
    for n, path in enumerate(todo):
        if cancelled():
            return None
        progress(n, len(todo))
        song = library.song_id(path)
        if song is None:
            unknown += 1
        else:
            target.append([song, path])
    if remote.id and target == remote.entries:
        return Known(remote.id, remote.state, target), unknown
    there = _find(_listed(client), Known(remote.id) if remote.id else None, want)
    if cancelled() or (there is None) != (not remote.id) or (there and _state(there) != remote.state):
        return None
    ids, now = [i for i, _p in target], [i for i, _p in remote.entries]
    try:
        if remote.id and ids[:len(now)] == now:
            client.update_playlist(remote.id, songIdToAdd=ids[len(now):])
            made = remote.id
        else:
            made = client.create_playlist(list_name(want), ids, remote.id or None).get("id") or remote.id
    except GonicError as exc:
        if exc.kind == "server":
            library.forget()  # eine Titel-ID gilt nicht mehr
        raise
    # Stand leer: das nächste Mal nachlesen, vielleicht kam genau jetzt etwas vom Handy dazu
    return Known(made, [], target), unknown
