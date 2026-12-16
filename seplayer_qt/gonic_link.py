"""Verbindet den Player mit seplayer.gonic: wann gemeldet wird und wie ein Angebot abgespielt wird."""
import threading

from PySide6.QtCore import QObject, QTimer, Signal

from seplayer import gonic
from seplayer import tags as taglib


class GonicLink(QObject):
    offer_changed = Signal(object)          # gonic.Offer oder None
    continued = Signal(str)                 # angenommen: dieser Titel spielt jetzt
    _found = Signal(object, object)         # aus dem Hintergrund: Sync, Angebot
    _loaded = Signal(object, object)        # aus dem Hintergrund: Angebot, Titel

    def __init__(self, player, parent=None):
        super().__init__(parent)
        self.player, self.sync, self.offer = player, None, None
        self._ended = False      # Queue zu Ende: das Stoppen danach ist keine Pause
        self._accepting = None
        self._soon = QTimer(self, singleShot=True, interval=700)  # schnelles Weiterklicken = eine Meldung
        self._soon.timeout.connect(self._report)
        self._tick = QTimer(self, interval=30000)
        self._tick.timeout.connect(self._on_tick)
        self._found.connect(self._on_found)
        self._loaded.connect(self._on_loaded)
        player.track_changed.connect(self._on_track)
        player.state_changed.connect(self._on_state)
        player.seeked.connect(self._soon.start)
        player.user_played.connect(self._on_user_played)
        player.queue_finished.connect(self._on_finished)

    # --- Einrichten ---
    def configure(self, cfg):
        """Mit gespeicherten Einstellungen (neu) starten; ausgeschaltet läuft gar nichts."""
        self.close()
        if gonic.is_ready(cfg):
            self.sync = sync = gonic.Sync(cfg, lambda offer: self._found.emit(sync, offer))
            if self.player.is_playing() and self.player.user_started:
                sync.user_played()
                self._soon.start()
            else:
                sync.check()
            self._tick.start()

    def close(self, timeout=2.0):
        self._tick.stop()
        self._soon.stop()
        sync, self.sync = self.sync, None
        if sync:
            self._report(sync)
            sync.stop(timeout)
        self._set_offer(None)

    # --- Melden ---
    def _report(self, sync=None, just_paused=False):
        sync, p = sync or self.sync, self.player
        if sync and p.current and not self._ended and (p.is_playing() or p.user_started):
            start = max(0, p.index - gonic.QUEUE_BEFORE)
            queue = [t["path"] for t in p.queue[start:p.index + gonic.QUEUE_AFTER + 1]]
            sync.report(p.current["path"], p.resume_position(), queue, p.is_playing(), just_paused)

    def _on_tick(self):
        if self.sync and self.sync.needs_check():
            self.sync.check()
        if self.player.is_playing():
            self._report()

    def _on_track(self, _track):
        self._ended = False
        self._soon.start()

    def _on_state(self, playing):
        if playing:
            self._ended = False
        elif self.player.is_paused():  # nicht beim kurzen Stoppen für einen Titelwechsel
            self._report(just_paused=True)

    def _on_finished(self, track):
        self._ended = True
        self._soon.stop()
        if self.sync:
            self.sync.finished(track["path"])

    # --- Angebot ---
    def _on_user_played(self):
        self._accepting = None
        if self.sync:
            self.sync.user_played()
            self._soon.start()
        self._set_offer(None)

    def window_activated(self):
        if self.sync and not self.player.is_playing():
            self.sync.check()

    def _on_found(self, sync, offer):
        if sync is self.sync:
            self._set_offer(offer)

    def _set_offer(self, offer):
        if offer is not self.offer:
            self.offer = offer
            self.offer_changed.emit(offer)

    def dismiss(self):
        if self.offer and self.sync:
            self.sync.dismiss(self.offer, self.player.is_playing())
        self._set_offer(None)

    def accept(self):
        """Titel im Hintergrund einlesen, dann abspielen — außer der Nutzer startet inzwischen selbst etwas."""
        offer = self.offer
        if offer and self._accepting is not offer:
            self._accepting = offer
            threading.Thread(target=lambda: self._loaded.emit(offer, [taglib.read_metadata(p) for p in offer.paths]),
                             daemon=True).start()

    def _on_loaded(self, offer, tracks):
        if offer is self._accepting:
            self.player.play_queue(tracks, offer.index, start=offer.position)
            self.player.user_played.emit()
            self.continued.emit(tracks[offer.index]["path"])
