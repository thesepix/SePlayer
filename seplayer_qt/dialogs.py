"""Dialoge: Eigenschaften, Umbenennen (Auto-Organize), Konvertieren, Überall suchen, Einstellungen.

Die Datei-Logik steckt in seplayer.fileops.
"""
import os
import re
import threading

from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout,
                               QGroupBox, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMenu, QMessageBox,
                               QPushButton, QRadioButton, QTabWidget, QVBoxLayout, QWidget)

from seplayer import check, discogs, djtags, fileops, genres, gonic, missing, traktor
from seplayer import tags as taglib
from seplayer.util import format_size, stars_text

from .jobs import send
from .models import format_time
from . import theme
from .widgets import CoverView

MAX_RESULTS = 500


def _buttons(dialog, accept_text, on_accept):
    box = QDialogButtonBox()
    ok = box.addButton(accept_text, QDialogButtonBox.AcceptRole)
    ok.setDefault(True)
    box.addButton("Abbrechen", QDialogButtonBox.RejectRole)
    box.accepted.connect(on_accept)
    box.rejected.connect(dialog.reject)
    return box, ok


def _wrapped(text, name="dim"):
    label = QLabel(text)
    label.setObjectName(name)
    label.setWordWrap(True)
    return label


def _failed_text(names):
    text = "\n".join(names[:10]) + (f"\n… und {len(names) - 10} weitere" if len(names) > 10 else "")
    return text + (f"\n\nLetzter Fehler: {taglib.last_error}" if taglib.last_error else "")


# ---------- Eigenschaften ----------
def fill_genres(m, have, own, put):
    """Hauptgenre und Unterart zum Anklicken. `have`: [Hauptgenre, Unterart] je Titel, `put(Hauptgenre, Unterart)`."""
    m.clear()
    for main, subs in genres.table([*own, *(", ".join(g[:2]) for g in have)]).items():
        on = all(g[:1] == [main] for g in have)
        if not subs:
            a = m.addAction(main, lambda main=main: put(main, ""))
            a.setCheckable(True)
            a.setChecked(on)
            continue
        menu = m.addMenu(main)
        menu.menuAction().setCheckable(True)
        menu.menuAction().setChecked(on)
        for sub in ("", *subs):
            a = menu.addAction(sub or f"nur {main}", lambda main=main, sub=sub: put(main, sub))
            a.setCheckable(True)
            a.setChecked(all(g == [main, *filter(None, [sub])] for g in have))
            if not sub:
                menu.addSeparator()



class PropertiesDialog(QDialog):
    """tracks: ausgewählte Titel (Mehrfachauswahl möglich)."""

    def __init__(self, parent, tracks, guard, on_saved, on_cover_changed, on_rated=None, make_cover=None, own_genres=()):
        super().__init__(parent)
        self.tracks, self.guard = tracks, guard
        self.own_genres = own_genres
        self.make_cover = make_cover
        self.on_saved, self.on_cover_changed, self.on_rated = on_saved, on_cover_changed, on_rated
        multi = len(tracks) > 1
        self.setWindowTitle(f"Eigenschaften — {len(tracks)} Dateien" if multi
                            else f"Eigenschaften — {tracks[0]['filename']}")
        self.resize(600, 520)
        tabs = QTabWidget()
        tabs.addTab(self._tags_tab(), "Tags")
        tabs.addTab(self._details_tab(), "Details")
        tabs.addTab(self._rating_tab(), "Bewertungsfelder")
        tabs.addTab(self._cover_tab(), "Cover")
        lay = QVBoxLayout(self)
        lay.addWidget(tabs, 1)
        lay.addWidget(_buttons(self, "Speichern", self.save)[0])

    def _tags_tab(self):
        page, form = QWidget(), QFormLayout()
        page.setLayout(form)
        form.setVerticalSpacing(7)
        if len(self.tracks) > 1:
            form.addRow(_wrapped(f"{len(self.tracks)} Dateien: gleiche Werte sind vorausgefüllt, unterschiedliche "
                                 "leer. Leer lassen heißt: nicht ändern."))
        self.prefill, self.entries = {}, {}
        for key, label in fileops.EDIT_FIELDS:
            values = {str(t.get(key) or "") for t in self.tracks}
            self.prefill[key] = values.pop() if len(values) == 1 else ""
            self.entries[key] = QLineEdit(self.prefill[key])
            if len(values) > 0:
                self.entries[key].setPlaceholderText("(unterschiedlich)")
            form.addRow(label, self._genre_row() if key == "genre" else self.entries[key])
        ratings = {int(t.get("rating") or 0) for t in self.tracks}
        self.prefill_stars = ratings.pop() if len(ratings) == 1 else 0
        self.stars = QButtonGroup(self)
        row = QHBoxLayout()
        for n in range(6):
            b = QRadioButton("★" * n if n else "keine")
            b.setChecked(n == self.prefill_stars)
            self.stars.addButton(b, n)
            row.addWidget(b)
        row.addStretch(1)
        form.addRow("Bewertung", row)
        return page

    def _genre_row(self):
        """Feld mit Auswahl daneben; tippen geht weiterhin."""
        entry, pick, row = self.entries["genre"], QPushButton("Auswählen"), QHBoxLayout()
        self.genre_pick = QMenu(pick)
        self.genre_pick.aboutToShow.connect(lambda: fill_genres(
            self.genre_pick, [genres.split(entry.text())], self.own_genres,
            lambda main, sub: entry.setText(genres.choose(entry.text(), main, sub))))
        pick.setMenu(self.genre_pick)
        pick.setAutoDefault(False)
        row.addWidget(entry, 1)
        row.addWidget(pick)
        return row

    def _details_tab(self):
        page, form = QWidget(), QFormLayout()
        page.setLayout(form)
        form.setVerticalSpacing(9)
        t, more = self.tracks[0], len(self.tracks) - 1
        for name, value in (
                ("Datei", t["filename"] + (f"  (+ {more} weitere)" if more else "")),
                ("Pfad", t["path"]),
                ("Größe", format_size(t.get("size") or 0)),
                ("Format", (t.get("ext") or "").upper()),
                ("Bitrate", f"{t['bitrate']} kbps" if t.get("bitrate") else "–"),
                ("Samplerate", f"{t['sample_rate']} Hz" if t.get("sample_rate") else "–"),
                ("Kanäle", str(t.get("channels") or "–")),
                ("Dauer", format_time(t.get("duration") or 0))):
            label = QLabel(value)
            label.setTextFormat(Qt.PlainText)
            label.setWordWrap(True)
            label.setTextInteractionFlags(Qt.TextSelectableByMouse)
            form.addRow(name, label)
        return page

    def _rating_tab(self):
        page, form = QWidget(), QFormLayout()
        page.setLayout(form)
        form.setVerticalSpacing(9)
        fields = taglib.read_rating_fields(self.tracks[0]["path"])
        for name, stars in (fields or {}).items():
            form.addRow(name, QLabel(stars_text(stars) if stars else "keine"))
        if not fields:
            form.addRow(QLabel("In dieser Datei sind keine Bewertungsfelder gesetzt."))
        form.addRow(_wrapped("\n" + fileops.RATING_WRITE_HINT))
        return page

    def _cover_tab(self):
        page, lay = QWidget(), QVBoxLayout()
        page.setLayout(lay)
        self.cover = CoverView()
        lay.addWidget(self.cover, 1)
        self.cover_info = QLabel()
        self.cover_info.setAlignment(Qt.AlignCenter)
        self.cover_info.setTextInteractionFlags(Qt.TextSelectableByMouse)
        lay.addWidget(self.cover_info)
        self.cover_check = QLabel()
        self.cover_check.setAlignment(Qt.AlignCenter)
        lay.addWidget(self.cover_check)
        row = QHBoxLayout()
        row.addStretch(1)
        make = (("Cover.jpg machen …", self._make_cover),) if self.make_cover else ()
        for text, slot in (*make, ("Cover ersetzen …", self._pick_cover), ("Cover entfernen", self._remove_cover)):
            b = QPushButton(text)
            b.setAutoDefault(False)
            b.clicked.connect(slot)
            row.addWidget(b)
        row.addStretch(1)
        lay.addLayout(row)
        self._show_cover()
        return page

    def _show_cover(self):
        data = taglib.read_cover(self.tracks[0]["path"])
        self.cover.set_cover(data)
        text = self.cover.info or ("Cover nicht lesbar" if data else "Kein Cover")
        self.cover_info.setText(f"Erste Datei: {text}" if len(self.tracks) > 1 else text)
        problem = check.image_problem(data) if data else "kein Cover in der Datei"
        self.cover_check.setText(f"Passt nicht: {problem}" if problem else "✓ Größe passt")
        self.cover_check.setStyleSheet(f"color: {theme.colors['warn' if problem else 'good']}; font-weight: 600")

    def _make_cover(self):
        if self.make_cover():
            self._show_cover()

    def _change_cover(self, action, what):
        failed = []
        for t in self.tracks:
            with self.guard(t["path"]):
                if not action(t["path"]):
                    failed.append(t["filename"])
        if failed:
            QMessageBox.warning(self, "Cover", f"Cover konnte nicht {what} werden bei:\n{_failed_text(failed)}")
        self._show_cover()
        self.on_cover_changed()

    def _pick_cover(self):
        path, _ = QFileDialog.getOpenFileName(self, "Cover-Bild wählen", os.path.dirname(self.tracks[0]["path"]),
                                              "Bilder (*.png *.jpg *.jpeg *.gif *.bmp *.webp)")
        if not path:
            return
        try:
            with open(path, "rb") as fh:
                data = fh.read()
        except OSError as exc:
            QMessageBox.warning(self, "Cover", f"Bild nicht lesbar:\n{exc}")
            return
        ext = os.path.splitext(path)[1].lower().lstrip(".")
        mime = "image/" + {"jpg": "jpeg"}.get(ext, ext or "png")
        self._change_cover(lambda p: taglib.write_cover(p, data, mime), "geschrieben")

    def _remove_cover(self):
        self._change_cover(taglib.remove_cover, "entfernt")

    def save(self):
        values = {key: e.text().strip() for key, e in self.entries.items()}
        stars = self.stars.checkedId()
        fields, rate = fileops.plan_save(self.tracks, values, self.prefill, stars, self.prefill_stars)
        if "track" in fields:
            fields["track"] = taglib.tidy_track(fields["track"])
        failed = []
        for t in self.tracks:
            ok_fields = ok_rating = True
            if fields or rate:
                with self.guard(t["path"]):
                    if fields.get("comment") == "" and not t.get("djtags") and djtags.of(t):
                        # der DJ-Tag stand nur im alten Kommentar: erst übernehmen
                        if ok_fields := taglib.write_dj(t["path"], djtags.of(t)):
                            t["djtags"] = djtags.of(t)
                    if fields and ok_fields:
                        ok_fields = taglib.write_metadata(t["path"], fields)
                    if rate:
                        ok_rating = taglib.write_rating(t["path"], stars, confirm=stars != t.get("rating"))
            if fields and ok_fields:
                t.update(fields)
                if "year" in fields and not str(t.get("date") or "").startswith(fields["year"] or "-"):
                    t["date"] = fields["year"]
                if "comment" in fields:
                    t["old_comment"] = fields["comment"]
            if rate and ok_rating:
                t["rating"] = stars
                if self.on_rated:
                    self.on_rated(t)
            if not (ok_fields and ok_rating):
                failed.append(t["filename"])
            self.on_saved(t)
        if failed:
            QMessageBox.warning(self, "Eigenschaften",
                                f"Bei {len(failed)} Datei(en) konnte nicht alles gespeichert werden:\n"
                                + _failed_text(failed))
            return
        self.accept()


# ---------- Umbenennen ----------

class OrganizeDialog(QDialog):
    def __init__(self, parent, tracks, guard, on_done):
        super().__init__(parent)
        self.tracks, self.guard, self.on_done = tracks, guard, on_done
        self.setWindowTitle(f"Auto-Organize — {len(tracks)} Datei(en) umbenennen")
        self.resize(680, 440)
        numbered = any(str(t.get("track") or "").strip() for t in tracks)  # sonst entstünde eine Reihenfolge, die es nicht gibt
        self.pattern = QLineEdit(fileops.DEFAULT_PATTERN if numbered else fileops.PLAIN_PATTERN)
        self.pattern.textChanged.connect(self._refresh)
        self.preview = QListWidget()
        self.preview.setSelectionMode(QListWidget.NoSelection)
        lay = QVBoxLayout(self)
        row = QHBoxLayout()
        row.addWidget(QLabel("Muster"))
        row.addWidget(self.pattern, 1)
        lay.addLayout(row)
        lay.addWidget(_wrapped("## = Track-Nr. zweistellig, # = Track-Nr., Feldname oder <Feld> = Wert aus dem Tag "
                               "(title, artist, album, year …)"))
        lay.addWidget(self.preview, 1)
        box, self.ok = _buttons(self, "Umbenennen", self.rename)
        lay.addWidget(box)
        self._refresh()

    def _refresh(self):
        self.preview.clear()
        for track, name in fileops.planned_names(self.tracks, self.pattern.text()):
            same = not name or name == track["filename"]
            self.preview.addItem(f"{track['filename']}   →   {'(unverändert)' if same else name}")

    def rename(self):
        try:
            renamed, skipped, errors = fileops.rename_tracks(
                fileops.planned_names(self.tracks, self.pattern.text()), self.guard)
        finally:
            self.on_done()  # immer neu laden, sonst zeigen alte Namen ins Leere
        msg = f"{len(renamed)} Datei(en) umbenannt." + (f"\n{len(skipped)} unverändert." if skipped else "")
        if errors:
            QMessageBox.warning(self, "Auto-Organize", msg + "\n\nFehler:\n" + "\n".join(errors[:10]))
        self.result_text = msg
        self.accept()


# ---------- Hintergrund-Arbeit ----------

class _Signals(QObject):
    step = Signal(object)
    done = Signal(object)


class _Job(QRunnable):
    """Führt work(job) im Hintergrund aus; work meldet über job.signals.step und prüft job.cancelled."""

    def __init__(self, work):
        super().__init__()
        self.setAutoDelete(False)
        self._work = work
        self.cancelled = False
        self.signals = _Signals()

    def run(self):
        send(self.signals, "done", self._work(self))


# ---------- Konvertieren ----------

def convert_tracks(tracks, fmt, ffmpeg, job):
    converted, skipped, errors = [], [], []
    for i, track in enumerate(tracks, 1):
        if job.cancelled:
            break
        send(job.signals, "step", (i, track["filename"]))
        dst = fileops.convert_target(track, fmt)
        if os.path.exists(dst):
            skipped.append(os.path.basename(dst))
        elif fileops.convert_file(track["path"], dst, fmt, ffmpeg):
            converted.append(dst)
        else:
            errors.append(track["filename"])
            if os.path.exists(dst):
                try:
                    os.remove(dst)  # unvollständige Datei, die dieser Lauf selbst angelegt hat
                except OSError:
                    pass
    return converted, skipped, errors


class ConvertDialog(QDialog):
    def __init__(self, parent, tracks, on_done):
        super().__init__(parent)
        self.tracks, self.on_done = tracks, on_done
        self.job = None
        self.setWindowTitle(f"Konvertieren — {len(tracks)} Datei(en)")
        self.resize(620, 420)
        self.flac = QRadioButton("FLAC (verlustfrei)")
        self.mp3 = QRadioButton("MP3 (320 kbps)")
        self.flac.setChecked(True)
        self.flac.toggled.connect(self._refresh)
        self.preview = QListWidget()
        self.preview.setSelectionMode(QListWidget.NoSelection)
        self.info = _wrapped("Die Originale bleiben erhalten.")
        row = QHBoxLayout()
        for w in (QLabel("Zielformat"), self.flac, self.mp3):
            row.addWidget(w)
        row.addStretch(1)
        lay = QVBoxLayout(self)
        lay.addLayout(row)
        lay.addWidget(self.preview, 1)
        lay.addWidget(self.info)
        box, self.ok = _buttons(self, "Konvertieren", self.convert)
        lay.addWidget(box)
        self._refresh()

    def fmt(self):
        return "flac" if self.flac.isChecked() else "mp3"

    def _refresh(self):
        self.preview.clear()
        for t in self.tracks:
            dst = fileops.convert_target(t, self.fmt())
            note = "   (gibt es schon)" if os.path.exists(dst) else ""
            self.preview.addItem(f"{t['filename']}   →   {os.path.basename(dst)}{note}")

    def convert(self):
        ffmpeg = fileops.find_ffmpeg()
        if not ffmpeg:
            QMessageBox.warning(self, "Konvertieren", "ffmpeg wurde nicht gefunden.")
            return
        for w in (self.ok, self.flac, self.mp3):
            w.setEnabled(False)
        tracks, fmt = [dict(t) for t in self.tracks], self.fmt()
        self.job = _Job(lambda job: convert_tracks(tracks, fmt, ffmpeg, job))
        self.job.signals.step.connect(self._on_step)
        self.job.signals.done.connect(self._finished)
        QThreadPool.globalInstance().start(self.job)

    def _on_step(self, step):  # Methode statt lambda: läuft sicher im GUI-Thread
        self.info.setText(f"{step[0]} von {len(self.tracks)}: {step[1]} …")

    def _finished(self, result):
        converted, skipped, errors = result
        self.job = None
        self.on_done()
        msg = f"{len(converted)} Datei(en) konvertiert." + (
            f"\n{len(skipped)} übersprungen (gibt es schon)." if skipped else "")
        if errors:
            QMessageBox.warning(self, "Konvertieren", msg + "\n\nFehler bei:\n" + "\n".join(errors[:10]))
        self.result_text = msg
        super().accept()

    def reject(self):
        if self.job:  # laufende Datei noch fertigstellen, dann schließen
            self.job.cancelled = True
            self.info.setText("Wird nach der aktuellen Datei beendet …")
            return
        super().reject()


# ---------- Einstellungen ----------

class GonicSettings(QGroupBox):
    """Zugang zum Musikserver. Das Passwort wird nur in Salt+Token umgerechnet und nie gespeichert."""
    _tested = Signal(int, str)
    UPLOAD = "Alle Sterne mit dem Server abgleichen"

    def __init__(self, cfg):
        super().__init__("Musikserver gonic")
        self._cfg, self._run = cfg, 0
        self.enabled = QCheckBox("Mit dem Musikserver abgleichen: Weiterhören, Herzen, Playlists, Sterne, Gehörtes")
        self.url = QLineEdit(cfg.get("url") or "")
        self.url.setPlaceholderText("http://musikserver:4747")
        self.user = QLineEdit(cfg.get("user") or "")
        self.password = QLineEdit()
        self.password.setEchoMode(QLineEdit.Password)
        if cfg.get("token"):
            self.password.setPlaceholderText("gespeichert – leer lassen, um es zu behalten")
        self.music_dir = QLineEdit(cfg.get("music_dir") or "")
        self.music_dir.setPlaceholderText("derselbe Ordner, den der Server einliest")
        pick = QPushButton("Wählen …")
        pick.setAutoDefault(False)
        pick.clicked.connect(self._pick)
        folder = QHBoxLayout()
        folder.addWidget(self.music_dir, 1)
        folder.addWidget(pick)
        self.test = QPushButton("Verbindung testen")
        self.test.setAutoDefault(False)
        self.test.clicked.connect(self._test)
        self.upload = QPushButton(self.UPLOAD)
        self.upload.setAutoDefault(False)
        self.upload.setToolTip("Damit auch das Handy die Sterne aus deinen Dateien zeigt. Wo am Server schon andere Sterne stehen,\n"
                               "bleiben diese. Fehlen in deinen Dateien Sterne vom Handy, wirst du am Ende gefragt.")
        self.upload.clicked.connect(self._start_upload)
        self.link = None
        self.upload.setEnabled(False)
        buttons = QHBoxLayout()
        buttons.addWidget(self.test)
        buttons.addWidget(self.upload)
        buttons.addStretch(1)
        self.result = _wrapped("")
        self._tested.connect(self._show)
        self.fields = QWidget()
        form = QFormLayout(self.fields)
        form.setContentsMargins(0, 0, 0, 0)
        form.addRow("Adresse", self.url)
        form.addRow("Benutzer", self.user)
        form.addRow("Passwort", self.password)
        form.addRow("Musikordner", folder)
        form.addRow(buttons)
        form.addRow(self.result)
        self.listens = _wrapped("Gehörtes meldet SePlayer an gonic. Von dort geht es weiter an ListenBrainz, wenn du auf der "
                                "Webseite von gonic unter „listenbrainz“ deinen Token einträgst.")
        self.listens.setObjectName("hint")
        form.addRow(self.listens)
        lay = QVBoxLayout(self)
        lay.addWidget(self.enabled)
        lay.addWidget(self.fields)
        self.enabled.toggled.connect(self.fields.setEnabled)
        self.enabled.setChecked(bool(cfg.get("enabled")))
        self.fields.setEnabled(self.enabled.isChecked())

    def attach(self, link):
        """Mit dem laufenden Abgleich verbinden: Stand zeigen, Sterne übertragen."""
        self.link = link
        if link.sync:
            self.result.setText(link.sync.status())
            self.upload.setEnabled(True)
        if link.uploading():
            self._show_upload("Sterne werden übertragen …", True)
        link.upload_changed.connect(self._show_upload)

    def _start_upload(self):
        if self.link.uploading():
            self.link.cancel_upload()
        elif self.changed():
            self.result.setText("Die Einstellungen sind geändert. Bitte zuerst auf „Speichern“ klicken.")
        else:
            self.link.upload_ratings()

    def _show_upload(self, text, running):
        self.upload.setText("Übertragen abbrechen" if running else self.UPLOAD)
        self.result.setText(text)

    def _pick(self):
        path = QFileDialog.getExistingDirectory(self, "Musikordner", self.music_dir.text())
        if path:
            self.music_dir.setText(os.path.normpath(path))

    def config(self, base=None):
        """Eingaben als Einstellungen; `base` liefert, was der Abgleich sich gemerkt hat."""
        cfg = dict(self._cfg if base is None else base)
        url, user, folder = gonic.clean_url(self.url.text()), self.user.text().strip(), self.music_dir.text().strip()
        if (url, user) != (cfg.get("url"), cfg.get("user")):  # anderer Server: Gemerktes gilt dort nicht
            for key in ("own_bookmarks", "last_own", "dismissed", "ratings", "listens"):
                cfg.pop(key, None)
        cfg.update(enabled=self.enabled.isChecked(), url=url, user=user,
                   music_dir=os.path.normpath(folder) if folder else "")
        if self.password.text():
            cfg["salt"], cfg["token"] = gonic.make_token(self.password.text())
        return cfg

    def changed(self):
        keys = ("enabled", "url", "user", "salt", "token", "music_dir")
        new = self.config()
        return any((new.get(k) or "") != (self._cfg.get(k) or "") for k in keys)

    def problem(self):
        """Was noch fehlt, oder ''."""
        cfg = self.config()
        if not cfg["url"]:
            return "Bitte eine gültige Adresse eintragen, zum Beispiel http://musikserver:4747"
        if not cfg["user"] or not cfg.get("token"):
            return "Bitte Benutzer und Passwort eintragen."
        if not os.path.isdir(cfg["music_dir"]):
            return "Bitte den Musikordner auf diesem Rechner wählen."
        return ""

    def _test(self):
        problem = self.problem()
        self._run += 1
        if problem:
            self.result.setText(problem)
            return
        self.test.setEnabled(False)
        self.result.setText("Verbinde …")
        cfg, run, unsaved = self.config(), self._run, self.changed()

        def work():
            try:
                text = gonic.check_connection(
                    gonic.Client(cfg["url"], cfg["user"], cfg["salt"], cfg["token"]), cfg["music_dir"])
                if unsaved:
                    text += " Zum Einschalten noch auf „Speichern“ klicken."
            except gonic.GonicError as exc:
                text = str(exc)
            except Exception:
                text = "Unter dieser Adresse antwortet kein Musikserver."
            try:
                self._tested.emit(run, text)
            except RuntimeError:
                pass  # Dialog inzwischen geschlossen
        threading.Thread(target=work, daemon=True).start()

    def _show(self, run, text):
        if run == self._run:
            self.test.setEnabled(True)
            self.result.setText(text)


class TraktorSettings(QGroupBox):
    """Sterne-Abgleich mit Traktor: an/aus, Sammlung, Stand und „Jetzt abgleichen“."""
    NOW = "Jetzt abgleichen"

    def __init__(self, cfg):
        super().__init__("Traktor")
        self._cfg = {"on": bool(cfg.get("on")), "nml": cfg.get("nml") or ""}
        self.enabled = QCheckBox("Sterne mit Traktor auf diesem Rechner abgleichen, in beide Richtungen")
        self.nml = QLineEdit(self._cfg["nml"])
        self.nml.setPlaceholderText("collection.nml im Traktor-Ordner unter Dokumente")
        pick = QPushButton("Wählen …")
        pick.setAutoDefault(False)
        pick.clicked.connect(self._pick)
        file = QHBoxLayout()
        file.addWidget(self.nml, 1)
        file.addWidget(pick)
        self.now = QPushButton(self.NOW)
        self.now.setAutoDefault(False)
        self.now.clicked.connect(self._start)
        self.now.setEnabled(False)
        buttons = QHBoxLayout()
        buttons.addWidget(self.now)
        buttons.addStretch(1)
        self.result = _wrapped("")
        self.sync = None
        self.fields = QWidget()
        form = QFormLayout(self.fields)
        form.setContentsMargins(0, 0, 0, 0)
        form.addRow("Sammlung", file)
        form.addRow(buttons)
        form.addRow(self.result)
        lay = QVBoxLayout(self)
        lay.addWidget(self.enabled)
        lay.addWidget(self.fields)
        self.enabled.setChecked(self._cfg["on"])
        self.fields.setVisible(self._cfg["on"])
        self.enabled.toggled.connect(self._toggled)

    def _toggled(self, on):
        self.fields.setVisible(on)
        if on and not self.nml.text().strip():
            self.nml.setText(traktor.find_collection())
            if not self.nml.text():
                self.result.setText("Auf diesem Rechner ist keine Traktor-Sammlung zu finden. Du kannst sie über „Wählen …“ angeben.")

    def _pick(self):
        path, _filter = QFileDialog.getOpenFileName(self, "Traktor-Sammlung", os.path.dirname(self.nml.text()),
                                                    "Traktor-Sammlung (*.nml)")
        if path:
            self.nml.setText(os.path.normpath(path))

    def config(self):
        return {"on": self.enabled.isChecked(), "nml": self.nml.text().strip()}

    def changed(self):
        return self.config() != self._cfg

    def problem(self):
        if self.enabled.isChecked() and not os.path.isfile(self.nml.text().strip()):
            return "Bitte die Traktor-Sammlung (collection.nml) über „Wählen …“ angeben."
        return ""

    def attach(self, sync):
        self.sync = sync
        sync.changed.connect(self._show)
        self._show()

    def _show(self):
        self.now.setEnabled(self.sync.on)
        self.now.setText("Abgleich abbrechen" if self.sync.busy else self.NOW)
        if self.sync.on:
            self.result.setText(self.sync.status)

    def _start(self):
        if self.sync.busy:
            self.sync.cancel()
        elif self.changed():
            self.result.setText("Die Einstellungen sind geändert. Bitte zuerst auf „Speichern“ klicken.")
        else:
            self.sync.start()


class NewerStarsDialog(QDialog):
    """Einmalig nach dem ersten Abgleich: Titel, die in Traktor wohl zuletzt bewertet wurden. Häkchen = Traktor gilt."""

    def __init__(self, parent, newer):
        super().__init__(parent)
        self.setWindowTitle("Neuere Sterne aus Traktor")
        self.list = QListWidget()
        for path, here, there, sure in sorted(newer, key=lambda n: n[0].casefold()):
            item = QListWidgetItem(f"{'★' * here}{'☆' * (5 - here)}  →  {'★' * there}{'☆' * (5 - there)}   "
                                   f"{os.path.basename(path)}   ({os.path.basename(os.path.dirname(path))})")
            item.setData(Qt.UserRole, path)
            item.setToolTip(path)
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            item.setCheckState(Qt.Checked if sure else Qt.Unchecked)
            self.list.addItem(item)
        lay = QVBoxLayout(self)
        lay.addWidget(_wrapped(f"Beim ersten Abgleich galt die Datei. Bei diesen {len(newer)} Titeln hast du aber wohl zuletzt in "
                               "Traktor bewertet. Links stehen die Sterne von jetzt, rechts die aus Traktor. Mit Häkchen gelten "
                               "wieder die aus Traktor, in der Datei und in Traktor. Ohne Häkchen ist unklar, was neuer ist.", ""))
        lay.addWidget(self.list, 1)
        box, _ok = _buttons(self, "Angehakte übernehmen", self.accept)
        lay.addWidget(box)
        self.resize(820, 560)

    def chosen(self):
        items = (self.list.item(n) for n in range(self.list.count()))
        return {i.data(Qt.UserRole) for i in items if i.checkState() == Qt.Checked}


class DiscogsSettings(QGroupBox):
    """Persönlicher Schlüssel für Discogs. Er wird nie angezeigt."""
    _tested = Signal(str)

    def __init__(self, token):
        super().__init__("Discogs")
        self._token = token
        self.enabled = QCheckBox("Für „Fehlende Alben“ auch bei Discogs nachsehen")
        about = _wrapped("Discogs kennt viele kleine Labels, verlangt aber einen persönlichen Schlüssel. Du brauchst dort ein "
                         "kostenloses Konto. Klicke auf der Seite auf „Generate new token“ und kopiere die Zeichen hierher. "
                         "„Consumer Key“ und „Consumer Secret“ sind etwas anderes und gehen hier nicht. An Discogs gehen nur Künstler- und Albumnamen. "
                         "Von dort kommen auch das Künstlerbild und der Stil im Albumkopf.")
        about.setObjectName("hint")
        self.open = QPushButton("Seite bei Discogs öffnen")
        self.open.setAutoDefault(False)
        self.open.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(discogs.KEY_PAGE)))
        self.key = QLineEdit()
        self.key.setEchoMode(QLineEdit.Password)
        if token:
            self.key.setPlaceholderText("gespeichert – leer lassen, um ihn zu behalten")
        self.test = QPushButton("Schlüssel prüfen")
        self.test.setAutoDefault(False)
        self.test.clicked.connect(self._test)
        buttons = QHBoxLayout()
        buttons.addWidget(self.open)
        buttons.addWidget(self.test)
        buttons.addStretch(1)
        self.result = _wrapped("")
        self._tested.connect(self._show)
        self.fields = QWidget()
        form = QFormLayout(self.fields)
        form.setContentsMargins(0, 0, 0, 0)
        form.addRow(about)
        form.addRow("Schlüssel", self.key)
        form.addRow(buttons)
        form.addRow(self.result)
        lay = QVBoxLayout(self)
        lay.addWidget(self.enabled)
        lay.addWidget(self.fields)
        self.enabled.toggled.connect(self.fields.setEnabled)
        self.enabled.setChecked(bool(token))
        self.fields.setEnabled(bool(token))

    def token(self):
        return (self.key.text().strip() or self._token) if self.enabled.isChecked() else ""

    def problem(self):
        if not self.enabled.isChecked():
            return ""
        if not self.token():
            return "Bitte den Schlüssel von Discogs eintragen."
        return "" if re.fullmatch(r"[!-~]+", self.token()) else "Das ist kein Schlüssel von Discogs, dort gibt es nur Buchstaben und Ziffern."

    def _test(self):
        problem, token = self.problem(), self.token()
        if problem:
            self.result.setText(problem)
            return
        self.test.setEnabled(False)
        self.result.setText("Verbinde …")

        def work():
            try:
                name = discogs.Discogs(token, stopped=lambda: True).check()  # hier nicht minutenlang geduldig sein
                text = f"Der Schlüssel gilt, angemeldet als {name}." + ("" if token == self._token else " Jetzt noch auf „Speichern“ klicken.")
            except (missing.Offline, missing.Busy) as exc:
                text = f"{exc}."
            try:
                self._tested.emit(text)
            except RuntimeError:
                pass  # Dialog inzwischen geschlossen
        threading.Thread(target=work, daemon=True).start()

    def _show(self, text):
        self.test.setEnabled(True)
        self.result.setText(text)


class PreferencesDialog(QDialog):
    def __init__(self, parent, dark, autoload, resume, gonic_cfg, traktor_cfg=None, level=True, discogs_token=""):
        super().__init__(parent)
        self.setWindowTitle("Einstellungen")
        self.dark = QRadioButton("Dunkel")
        self.light = QRadioButton("Hell")
        (self.dark if dark else self.light).setChecked(True)
        self.autoload = QCheckBox("Beim Start den zuletzt geöffneten Ordner zeigen")
        self.autoload.setChecked(autoload)
        self.resume = QCheckBox("Beim Start die letzte Wiedergabe fortsetzen (Titel und Stelle)")
        self.resume.setChecked(resume)
        self.level = QCheckBox("Alle Titel gleich laut abspielen")
        self.level.setChecked(level)
        about = QLabel("Laute Titel werden leiser, leise lauter. An deinen Dateien ändert sich nichts.")
        about.setObjectName("hint")
        about.setWordWrap(True)
        about.setContentsMargins(26, 0, 0, 0)
        row = QHBoxLayout()
        row.addWidget(QLabel("Farbschema"))
        row.addWidget(self.light)
        row.addWidget(self.dark)
        row.addStretch(1)
        general = QWidget()
        lay = QVBoxLayout(general)
        lay.setSpacing(12)
        lay.addLayout(row)
        lay.addWidget(self.autoload)
        lay.addWidget(self.resume)
        lay.addWidget(self.level)
        lay.addWidget(about)
        lay.addStretch(1)
        self.gonic = GonicSettings(gonic_cfg)
        self.traktor = TraktorSettings(traktor_cfg or {})
        self.discogs = DiscogsSettings(discogs_token)
        self.tabs = QTabWidget()  # untereinander wäre das Fenster für einen Laptop zu hoch
        self.tabs.addTab(general, "Allgemein")
        for box, name in ((self.gonic, "Musikserver"), (self.traktor, "Traktor"), (self.discogs, "Discogs")):
            page = QWidget()
            lay = QVBoxLayout(page)
            lay.addWidget(box)
            lay.addStretch(1)
            self.tabs.addTab(page, name)
        lay = QVBoxLayout(self)
        lay.addWidget(self.tabs)
        lay.addWidget(_buttons(self, "Speichern", self._save)[0])
        self.setMinimumSize(600, 500)

    def _save(self):
        problem = self.gonic.problem() if self.gonic.enabled.isChecked() else ""
        self.gonic.result.setText(problem)  # eingeschaltet, aber unvollständig: gleich sagen, was fehlt
        other = self.traktor.problem()
        if other:
            self.traktor.result.setText(other)
        key = self.discogs.problem()
        if key:
            self.discogs.result.setText(key)
        if problem or other or key:
            self.tabs.setCurrentIndex(1 if problem else 2 if other else 3)
        else:
            self.accept()
