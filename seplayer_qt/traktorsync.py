"""Sterne-Abgleich mit Traktor (seplayer.traktor): wann, in welchem Thread, und was der Nutzer davon sieht."""
import threading
import time

from PySide6.QtCore import QObject, QTimer, Signal

from seplayer import traktor, traktorlists

LOOK_EVERY = 5     # Sekunden: so oft wird nachgesehen, ob Traktor offen ist und seine Sammlung geändert wurde
AFTER_START = 10
AFTER_RATING = 120  # so lange nach der letzten Bewertung: mehrere kommen zusammen dran
AFTER_EDIT = 15     # nach der letzten Änderung an einer Traktor-Liste
AFTER_ERROR = 300
AT_ONCE = 5        # so viele Dateien werden geschrieben, bevor die Oberfläche wieder dran ist


class TraktorSync(QObject):
    """Vergleichen (Hintergrund), Sterne in die Dateien (hier, auf dem normalen Weg), NML schreiben (Hintergrund).

    Der erste Lauf beginnt nur auf Klick und schreibt erst nach der Rückfrage. Solange Traktor offen ist, passiert nichts."""
    note = Signal(str, bool)  # für die Statuszeile: Text, läuft noch
    listed = Signal()         # Traktors Listen sind neu gelesen
    changed = Signal()        # `status` oder `busy` ist neu
    _progress = Signal(object, int, int)
    _read = Signal(bool)
    _back = Signal(object, object, object)  # Lauf, Ergebnis, Fehler

    def __init__(self, parent=None):
        super().__init__(parent)
        self.write = lambda path, stars, new: False       # Sterne in die Datei; `new`: gerade erst vergeben
        self.ask = lambda plan, reason: False             # „first“ oder „removed“: schreiben?
        self.settle = lambda plan: None                   # was bei verschiedenen Änderungen gilt
        self.choose = lambda newer: None                  # [(Datei, Sterne jetzt, in Traktor, sicher?)] -> Dateien oder None
        self.is_running = traktor.is_running
        self.lists, self._reading, self._listed = traktorlists.Lists(), False, 0
        self._read.connect(self._on_read)
        self.on, self.nml, self.status = False, "", ""
        self._last = ""          # wann zuletzt abgeglichen, leer: noch nie
        self._run = self._plan = None
        self._manual = self._was_open = self._writing = False
        self._due = self._seen = self._before = None  # wann fällig, Stand der NML nach dem letzten Lauf und beim letzten Blick
        self._hold = 0.0         # nach einem Fehler: vorher kein neuer Versuch, auch wenn sich die NML ändert
        self._newer = False      # der Nutzer hat über `newer_in_traktor` entschieden
        self._told = []          # von diesen Konflikten weiß der Nutzer schon
        self._look = QTimer(self, interval=LOOK_EVERY * 1000)
        self._look.timeout.connect(self._tick)
        self._next = QTimer(self, interval=0)
        self._next.timeout.connect(self._write_some)
        self._progress.connect(self._on_progress)
        self._back.connect(self._on_back)

    @property
    def busy(self):
        return self._run is not None

    @property
    def fresh(self):
        """Eingeschaltet, aber noch nie abgeglichen."""
        return self.on and not self._last

    def configure(self, on, nml):
        self.stop()
        self.on, self.nml, self._seen, self._before, self._told = bool(on and nml), nml, None, None, []
        self._last, self._hold = traktor.last_run(nml) if self.on else "", 0.0
        self._set("" if not self.on else f"Zuletzt abgeglichen: {self._last}" if self._last else
                  "Noch nie abgeglichen. Der erste Abgleich zeigt dir zuerst, was er ändern würde.")
        self.lists.open(self.nml if self.on else "")
        self.look_at_lists()
        if self.on:
            self._due = time.monotonic() + AFTER_START
            self._look.start()

    def stop(self):
        """Abbrechen; was schon in Dateien steht, erkennt der nächste Lauf als gleich."""
        if self._run:
            self._run.cancelled = True
        self._run = self._plan = self._due = None
        self._look.stop()
        self._next.stop()

    # --- Traktors Listen ---
    def look_at_lists(self):
        """Liest sie im Hintergrund, wenn sich die Sammlung geändert hat; das geht auch, während Traktor offen ist."""
        if self._reading or not self.on:
            self.listed.emit()
            return
        self._reading, lists = True, self.lists

        def work():
            try:
                new = lists.look()
            except (OSError, traktor.TraktorError):
                new = False  # etwa gerade beim Schreiben erwischt: der nächste Blick kommt gleich
            try:
                self._read.emit(new)
            except RuntimeError:
                pass  # Programm inzwischen beendet
        threading.Thread(target=work, name="traktorlisten", daemon=True).start()

    def _on_read(self, new):
        self._reading = False
        if new:
            self.listed.emit()

    def edited(self):
        """Eine Liste wurde in SePlayer geändert."""
        if self.on:
            self._due = time.monotonic() + AFTER_EDIT
        self.listed.emit()

    def rated(self):
        if self.on and not self._writing:
            self._due = time.monotonic() + AFTER_RATING

    def start(self):
        """Auf Klick."""
        if not self.on or self.busy:
            return
        if self.is_running():
            self._say("Traktor ist offen. Bitte beende es zuerst, sonst überschreibt es die Sterne wieder.")
        else:
            self._compare(manual=True)

    def cancel(self):
        if self.busy:
            self._run.cancelled = True
            self._due = None
            try:  # erst die nächste Änderung löst wieder aus
                self._seen = traktor.signature(self.nml)
            except OSError:
                pass
            self._end("Abgleich mit Traktor abgebrochen")

    # --- wann ---
    def _tick(self):
        if self.on and not self._reading:
            self.look_at_lists()
        if self.busy or not self._last:
            return
        if self.is_running():
            self._was_open, self._hold = True, 0.0
            return
        try:
            now = traktor.signature(self.nml)
        except OSError:
            return
        calm, self._before = now == self._before, now  # Traktor schreibt beim Beenden noch
        due = self._was_open or self._seen not in (None, now) or (self._due is not None and time.monotonic() >= self._due)
        if due and calm and time.monotonic() >= self._hold:
            self._compare(manual=False)

    # --- Ablauf ---
    def _compare(self, manual):
        self._manual, self._due, self._was_open, self._newer = manual, None, False, False
        nml = self.nml

        def work(run):
            plan = traktor.plan(nml, lambda: run.cancelled, lambda n, total: self._progress.emit(run, n, total))
            if plan and manual:
                plan.newer = traktor.newer_in_traktor(plan)
            return plan
        self._work(work)
        self._set("Vergleiche mit Traktor …")
        if manual:
            self.note.emit(self.status, True)

    def _work(self, work):
        class Run:
            cancelled = False
        run = self._run = Run()

        def body():
            try:
                result, error = work(run), None
            except Exception as exc:  # der Player läuft weiter
                result, error = None, exc
            try:
                self._back.emit(run, result, error)
            except RuntimeError:
                pass  # Programm inzwischen beendet
        threading.Thread(target=body, name="traktor", daemon=True).start()

    def _on_progress(self, run, n, total):
        if run is self._run and not run.cancelled:
            self._set(f"Vergleiche mit Traktor: {traktor.number(n)} von {traktor.number(total)} Titeln …")
            if self._manual:
                self.note.emit(self.status, True)

    def _on_back(self, run, result, error):
        if run is not self._run or run.cancelled:
            return
        if error is not None:
            self._failed(error)
        elif isinstance(result, traktor.Plan):
            self._decide(run, result)
        else:
            self._finished()

    def _decide(self, run, plan):
        if self._manual and plan.conflicts:
            self.settle(plan)
            if run is not self._run or run.cancelled:
                return
        if plan.newer:
            chosen = self.choose(plan.newer)
            if run is not self._run or run.cancelled:
                return
            if chosen is not None:
                traktor.use_newer(plan, chosen)
                self._newer = True  # gemerkt wird das erst, wenn alles geschrieben ist
        many = plan.removed > traktor.MANY_REMOVED
        if plan.first or many:
            if not self._manual:  # nie ohne Rückfrage
                self._end(f"Traktor: Bei {plan.removed} Titeln würden die Sterne verschwinden. Bitte in den Einstellungen "
                          "auf „Jetzt abgleichen“ klicken und nachsehen.")
                self._seen = plan.signature
                return
            yes = self.ask(plan, "first" if plan.first else "removed")
            if run is not self._run or run.cancelled:  # während der Frage abgebrochen oder umgestellt
                return
            if not yes:
                self._end("Abgleich mit Traktor: nichts geändert")
                self._seen = plan.signature
                return
        if plan.changes and self.is_running():
            self._failed(traktor.TraktorError("Traktor wurde gerade geöffnet, es ist noch nichts geändert."))
            return
        self._plan, self._todo, self._written, self._stuck = plan, list(plan.to_file.items()), set(), 0
        self._next.start()

    def _write_some(self):
        plan = self._plan
        for path, (stars, new) in self._todo[:AT_ONCE]:
            if not traktor.unchanged(plan, path):
                continue  # inzwischen hier bewertet: der nächste Lauf vergleicht neu
            self._writing = True
            ok = self.write(path, stars, new)
            self._writing = False
            if ok:
                self._written.add(path)
            else:
                self._stuck += 1
        del self._todo[:AT_ONCE]
        if self._plan is not plan:
            return
        if self._todo:
            self._set(f"Sterne aus Traktor in die Dateien: noch {traktor.number(len(self._todo))} …")
            return
        self._next.stop()
        written, running = self._written, self.is_running
        self._set("Sterne nach Traktor schreiben …" if plan.to_nml or plan.scale else self.status)

        def work(_run):
            traktor.finish(plan, written, running)
            self._listed = 0
            self._listed = self.lists.write(running)
        self._work(work)

    def _finished(self):
        plan, self._plan = self._plan, None
        if self._newer:
            self._newer = False
            traktor.newer_decided()
        self._last = traktor.last_run(self.nml)
        try:
            self._seen = self._before = traktor.signature(self.nml)
        except OSError:
            self._seen = None
        parts = [f"{traktor.number(n)} {text}" for n, text in ((len(plan.to_nml), "nach Traktor"),
                                                               (len(self._written), "in die Dateien")) if n]
        if self._listed:
            parts.append("1 geänderte Liste nach Traktor" if self._listed == 1 else f"{self._listed} geänderte Listen nach Traktor")
        self.listed.emit()
        text = "Mit Traktor abgeglichen" + (": " + ", ".join(parts) if parts else ", alles gleich")
        if self._stuck:
            text += f". {self._stuck} Dateien ließen sich nicht ändern, neuer Versuch beim nächsten Mal"
        new = [c for c in plan.conflicts if c not in self._told]
        if plan.conflicts:
            text += f". {len(plan.conflicts)} auf beiden Seiten verschieden geändert: über „Jetzt abgleichen“ entscheiden"
        self._told = plan.conflicts
        self._run = None
        self._set(f"Zuletzt abgeglichen: {self._last}\n{plan.summary()}")
        if self._manual or parts or new or self._stuck:
            self.note.emit(text, False)

    def _failed(self, error):
        self._due = self._hold = time.monotonic() + AFTER_ERROR
        text = str(error) if isinstance(error, traktor.TraktorError) else f"Abgleich mit Traktor: {error}"
        self._end(text.rstrip(". ") + "." + (" Neuer Versuch später." if self._last else " Bitte später noch einmal auf „Jetzt abgleichen“ klicken."))

    def _end(self, text):
        self._next.stop()
        self._run = self._plan = None
        self._say(text)

    def _say(self, text):
        self._set(text)
        self.note.emit(text, False)

    def _set(self, text):
        self.status = text
        self.changed.emit()
