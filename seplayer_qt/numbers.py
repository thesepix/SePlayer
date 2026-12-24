"""Einstellige Titelnummern der ganzen Sammlung zweistellig schreiben, im Hintergrund und jederzeit anhaltbar."""
import time

from PySide6.QtCore import QObject, QThreadPool, Signal

from seplayer import check
from seplayer import tags as taglib

from .collection import Job


def short_numbers(results):
    """Alle Dateien mit einstelliger Nummer, außer wo der Nutzer bei den Nummern „Passt so“ gesagt hat."""
    return [p for r in results if not any(f.kind == "nummer" for f in r.fine)
            for p, f in r.files.items() if check.is_short_number(p, f)]


class Padder(QObject):
    progress = Signal(int, int)
    done = Signal(int, list, bool)   # geschrieben, nicht geklappt (Dateien), angehalten?

    def __init__(self, parent, checks):
        super().__init__(parent)
        self.checks, self._job, self._stop = checks, None, False

    @property
    def running(self):
        return self._job is not None

    def start(self, paths):
        if self._job or not paths:
            return
        self._stop = False

        def work(cancelled):
            done, failed, told = 0, [], 0.0
            for n, path in enumerate(paths):
                if self._stop or cancelled():
                    return done, failed, True
                if taglib.pad_track(path):
                    done += 1
                    self.checks.padded(path)
                else:
                    failed.append(path)
                if time.monotonic() - told > 0.3:
                    told = time.monotonic()
                    self.progress.emit(n + 1, len(paths))
            return done, failed, False
        self._job = Job(work)
        self._job.signals.done.connect(self._on_done)
        QThreadPool.globalInstance().start(self._job)

    def _on_done(self, result):
        self._job = None
        self.done.emit(*result)

    def halt(self):
        """Nach der laufenden Datei aufhören und melden, wie weit es kam."""
        self._stop = True

    def close(self):
        """Programmende: die laufende Datei wird noch fertig geschrieben."""
        self._stop = True
        end = time.monotonic() + 10
        while self._job and not QThreadPool.globalInstance().waitForDone(50) and time.monotonic() < end:
            pass
