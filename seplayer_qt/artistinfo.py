"""Holt Infos zu Künstlern und Cover fehlender Platten (seplayer.artistinfo): sofort für die offene Künstlerseite, danach
gemächlich im Hintergrund für die Lieblingskünstler."""
import sqlite3
import threading
import time
from collections import deque
from dataclasses import dataclass, field

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QObject, Qt, Signal
from PySide6.QtGui import QImage

from seplayer import artistinfo
from seplayer.missing import Busy, Offline, Refused

SIDE = 320               # so groß werden Cover gemerkt
FAVOURITES = 300         # für so viele Künstler wird vorgesorgt
COVERS = 60              # so viele Cover je Künstler
START, BETWEEN, IMAGE = 45, 6, 1.5   # Sekunden: bis es im Hintergrund losgeht, zwischen Künstlern, zwischen Bildern
REST = 300               # wenn etwas nicht zu erreichen ist


@dataclass
class InfoJob:
    key: str
    id: str                                        # Nummer bei Discogs oder leer
    covers: list = field(default_factory=list)     # [(Kennung, dieselbe Platte bei Discogs oder leer)]
    urls: dict = field(default_factory=dict)       # {Kennung: Adresse des Covers}, soweit schon bekannt
    only: tuple = None                             # nur diese Kennungen laden, sonst alle


def shrink(data):
    """(Bild, als kleine JPEG-Datei)"""
    image = QImage.fromData(data) if data else QImage()
    if image.isNull():
        return image, b""
    if max(image.width(), image.height()) > SIDE:
        image = image.scaled(SIDE, SIDE, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    raw = QByteArray()
    buffer = QBuffer(raw)
    buffer.open(QIODevice.WriteOnly)
    image.convertToFormat(QImage.Format_RGB32).save(buffer, "JPG", 85)
    return image, bytes(raw)


class ArtistInfos(QObject):
    info = Signal(str, object)        # Künstler, Info
    cover = Signal(str, object)       # Kennung der Platte, QImage

    def __init__(self, token, parent=None):
        super().__init__(parent)
        self.token, self.online = token, False     # token(): Schlüssel für Discogs oder „“
        self._first, self._rest, self._wake = None, deque(), threading.Event()
        self._thread, self._closed = None, False

    def show(self, *jobs):
        """Für die offene Seite, sofort. Was schon gemerkt ist, kommt auch ohne Netz."""
        self._first = jobs
        self._go()

    def prepare(self, jobs, online):
        """Für später, die Liebsten zuerst."""
        self.online, self._rest = online, deque(jobs[:FAVOURITES] if online else ())
        if self._rest:
            self._go()

    def _go(self):
        self._wake.set()
        if not self._closed and not (self._thread and self._thread.is_alive()):
            self._thread = threading.Thread(target=self._work, name="artistinfo", daemon=True)
            self._thread.start()

    def close(self):
        self._closed = True
        self._wake.set()

    def _wait(self, seconds, shown):
        """False: Es gibt etwas Dringenderes."""
        end = time.monotonic() + seconds
        while not self._closed and (left := end - time.monotonic()) > 0:
            if not shown and self._first:
                return False
            self._wake.wait(min(left, 0.5))
            self._wake.clear()
        return not self._closed

    def _work(self):
        cache = None
        try:
            cache = artistinfo.Cache()
            idle = START
            while not self._closed:
                jobs, self._first = self._first, None
                if jobs:
                    for job in jobs:
                        if self._closed or self._first is not None:
                            break
                        self._do(cache, job, True)
                elif self._wait(idle if self._rest else 5, False) and self._rest:
                    rest = self._rest
                    job = rest.popleft()
                    idle = self._do(cache, job, False)
                    if idle is None:      # unterbrochen
                        rest.appendleft(job)
                        idle = BETWEEN
        except (sqlite3.Error, RuntimeError):
            pass  # Datei gesperrt oder Programm beendet: beim nächsten Künstler wieder
        finally:
            if cache:
                cache.close()

    def _do(self, cache, job, shown):
        """Sekunden bis zum nächsten; None: unterbrochen."""
        changed, token = False, self.token()
        halted = lambda: self._closed or self._first is not None
        info = cache.info(job.key)
        if info and shown:
            self.info.emit(job.key, info)
        wanted = [d for which, twin in job.covers for d in (which, twin) if d and d.startswith("d:")]
        covers = [c for c in job.covers if c[0] in job.only] if job.only is not None else job.covers
        asks = job.only is None or any(which.startswith("d:") for which, _twin in covers)   # Adressen kennt nur Discogs
        try:
            if self.online and token and job.id and asks and (not info or info.id != job.id or info.is_due(wanted)):
                info = artistinfo.Source(token, halted, lambda s: self._wait(s, shown)).fetch(job.id, wanted)
                changed = True
                cache.save_info(job.key, info)
                self.info.emit(job.key, info)
            for which, twin in covers if job.urls or shown else covers[:COVERS]:
                if halted():
                    return None
                data = cache.cover(which)
                if data is None and self.online:
                    known = {**job.urls, **(info.covers if info else {})}
                    url = known.get(which) or known.get(twin) or ("" if which.startswith("d:") else artistinfo.ARCHIVE.format(which))
                    if not url:
                        continue
                    image, data = shrink(artistinfo.load(url))
                    changed = True
                    cache.save_cover(which, data)
                    if data:
                        self.cover.emit(which, image)
                    if not self._wait(0.1 if shown else IMAGE, shown):
                        return None
                elif data and shown:
                    self.cover.emit(which, QImage.fromData(data))
        except Refused:
            return REST * 12
        except (Busy, Offline):
            return None if halted() else REST
        except (KeyError, TypeError, ValueError, AttributeError):
            return BETWEEN   # unerwartete Antwort: der nächste
        return BETWEEN if changed else 0
