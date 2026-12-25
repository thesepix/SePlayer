"""Künstlerseite: Bild, Genres, Kurztext und Links, darunter Cover: was hier liegt, wo er sonst dabei ist und was fehlt."""
import html
import os

from PySide6.QtCore import QRectF, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QImage, QPainter, QPainterPath
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea, QVBoxLayout, QWidget

from seplayer import missing

from . import theme
from .albums import Grid, LostGrid
from .collection import LostTile
from .missingview import Row, kind_text
from .pages import AlbumHead, HeartButton

SHORT = 330     # so viele Zeichen des Kurztexts stehen da, der Rest nach „Mehr“


class Portrait(QWidget):
    clicked = Signal()
    BIG, SMALL = AlbumHead.COVER, AlbumHead.SMALL   # wie im Albumkopf, damit beim Durchklicken nichts springt

    def __init__(self):
        super().__init__()
        self.image, self._scaled = QImage(), None
        self.setCursor(Qt.PointingHandCursor)
        self.setAccessibleName("Künstlerbild")
        self.setToolTip("Klick: Bild ändern")
        self.setFixedSize(self.BIG, self.BIG)

    def set_image(self, image):
        self.image, self._scaled = image, None
        self.update()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self.rect().contains(event.position().toPoint()):
            self.clicked.emit()

    def paintEvent(self, _event):
        p, box, dpr = QPainter(self), QRectF(self.rect()), self.devicePixelRatioF()
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        clip = QPainterPath()
        clip.addRoundedRect(box, 8, 8)
        p.setClipPath(clip)
        p.fillRect(box, theme.color("hover"))
        if self.image.isNull():
            theme.draw_icon(p, "note", QRectF(box.center().x() - 28, box.center().y() - 28, 56, 56), theme.colors["off"])
            return
        side = round(self.width() * dpr)
        if self._scaled is None or self._scaled.width() != side:
            big = self.image.scaled(side, side, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
            self._scaled = big.copy((big.width() - side) // 2, (big.height() - side) // 4, side, side)  # oben sind die Gesichter
        p.drawImage(box, self._scaled)


def _label(name="hint"):
    label = QLabel()
    label.setObjectName(name)
    label.setWordWrap(True)
    label.setMinimumWidth(10)
    label.hide()
    return label


class _Part(QWidget):
    """Überschrift mit Kacheln darunter; ohne Kacheln unsichtbar."""

    def __init__(self, title, grid):
        super().__init__()
        self.grid, self.note = grid, QLabel()
        head = QLabel(title)
        head.setObjectName("homehead")
        self.note.setObjectName("hint")
        self.row = QHBoxLayout()
        self.row.setContentsMargins(18, 0, 18, 0)
        self.row.addWidget(head)
        self.row.addSpacing(6)
        self.row.addWidget(self.note)
        self.row.addStretch(1)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 14, 0, 0)
        lay.setSpacing(2)
        lay.addLayout(self.row)
        lay.addWidget(grid)
        self.hide()

    def show_albums(self, albums, note=""):
        self.grid.set_albums(albums)
        self.note.setText(note)
        self.setVisible(bool(albums))


class ArtistPage(QWidget):
    more = Signal()             # auch Live, Remixe und Sammlungen, auf der eigenen Seite
    menu = Signal(object, object)   # fehlende Platte (Row), Stelle am Bildschirm
    refused = Signal(object)    # Row

    def __init__(self):
        super().__init__()
        self.path, self.key, self.albums, self._text, self._whole = None, "", [], "", False
        self.portrait = Portrait()
        self.name, self.count = QLabel(), _label()
        self.name.setObjectName("albumtitle")
        self.name.setFixedHeight(36)
        self.name.setTextFormat(Qt.PlainText)
        self.name.setMinimumWidth(10)
        self.heart = HeartButton((40, 36), 25)
        self.folder, self.missing = QPushButton("In der Bibliothek zeigen"), QPushButton("Was fehlt mir?")
        for b in (self.folder, self.missing):
            b.setObjectName("homelink")
            b.setCursor(Qt.PointingHandCursor)
        self.missing.setToolTip("Offizielle Alben, EPs und Singles, die hier nicht liegen")
        self.genres, self.styles, self.people, self.text, self.links = _label("genres"), _label(), _label(), _label("bio"), _label("bio")
        self.styles.setToolTip("Nur zur Information, deine eigenen Genres bleiben, wie sie sind")
        self.text.setTextFormat(Qt.RichText)
        self.links.setTextFormat(Qt.RichText)
        self.text.linkActivated.connect(self._toggle_text)
        self.links.linkActivated.connect(lambda url: QDesktopServices.openUrl(QUrl(url)))
        self.links.linkHovered.connect(self.links.setToolTip)
        top = QHBoxLayout()
        top.setSpacing(8)
        top.addWidget(self.name)
        top.addWidget(self.heart)
        top.addStretch(1)
        top.addWidget(self.missing)
        top.addWidget(self.folder)
        words = QVBoxLayout()
        words.setSpacing(5)
        words.addLayout(top)
        for w in (self.genres, self.count, self.styles, self.people, self.text, self.links):
            words.addWidget(w)
        words.addStretch(1)
        head = QFrame()
        head.setObjectName("pagehead")
        self._head = hl = QHBoxLayout(head)
        hl.setContentsMargins(18, 16, 18, 4)
        hl.setSpacing(20)
        hl.addWidget(self.portrait, 0, Qt.AlignTop)
        hl.addLayout(words, 1)

        self.view, self.others = Grid("Alben des Künstlers"), Grid("Alben anderer, auf denen er dabei ist")
        self.records, self.singles = LostGrid("Fehlende Alben und EPs"), LostGrid("Fehlende Singles")
        self.mine, self.also = _Part("Bei dir", self.view), _Part("Auch dabei auf", self.others)
        self.lost, self.lost_singles = _Part("Fehlt dir", self.records), _Part("Singles, die dir fehlen", self.singles)
        self.link = QPushButton()
        self.link.setObjectName("homelink")
        self.link.setCursor(Qt.PointingHandCursor)
        self.link.clicked.connect(self.more)
        self.status = _label()
        self.status.setContentsMargins(18, 14, 18, 0)
        for grid in (self.records, self.singles):
            grid.opened.connect(lambda tile, g=grid: self._ask(g, tile))
            grid.menu.connect(lambda tile, pos: self.menu.emit(self._row(tile), pos))
            grid.love.connect(lambda tile: self.refused.emit(self._row(tile)))
        body = QWidget()
        body.setObjectName("home")
        lay = QVBoxLayout(body)
        lay.setContentsMargins(0, 0, 0, 18)
        lay.setSpacing(0)
        for w in (head, self.mine, self.lost, self.lost_singles):
            lay.addWidget(w)
        foot = QHBoxLayout()
        foot.setContentsMargins(0, 0, 18, 0)
        foot.addWidget(self.status, 1)
        foot.addWidget(self.link, 0, Qt.AlignBottom)
        lay.addLayout(foot)
        lay.addWidget(self.also)
        lay.addStretch(1)
        self.area = QScrollArea()
        self.area.setObjectName("home")
        self.area.setWidgetResizable(True)
        self.area.setFrameShape(QFrame.NoFrame)
        self.area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.area.setWidget(body)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(self.area)
        for grid in self.grids():
            grid.currentItemChanged.connect(lambda item, _old, g=grid: self._into_view(g, item))

    def grids(self):
        return [self.view, self.records, self.singles, self.others]

    def _into_view(self, grid, item):
        """Mit den Pfeiltasten rollt die Seite mit."""
        if item and grid.hasFocus():
            rect = grid.visualItemRect(item)
            at = grid.mapTo(self.area.widget(), rect.center())
            self.area.ensureVisible(at.x(), at.y(), 0, rect.height() // 2 + 10)

    def show_artist(self, path, albums, ready):
        """`albums`: seine Alben, zuletzt (mit dem Ordner des Künstlers als Pfad) die einzelnen Titel."""
        if path != self.path:
            self.path, self.key = path, missing.norm(os.path.basename(path))
            self.portrait.set_image(QImage())
            self.view.pictures = {}
            for w in (self.genres, self.styles, self.people, self.text, self.links, self.also, self.status, self.link, self.count):
                w.hide()
            for part in (self.lost, self.lost_singles):
                part.show_albums([])
            self.records.covers.clear()
            self.singles.covers.clear()
            self.area.verticalScrollBar().setValue(0)
        self.name.setText(os.path.basename(path))
        self.view.flat = {path}
        self.albums = [a for a in albums if a.path != path]
        self.mine.show_albums(albums, "" if ready else "Die Sammlung wird noch eingelesen …")

    def set_picture(self, image):
        self.portrait.set_image(image)
        side = min(image.width(), image.height())   # auch für die Kachel der einzelnen Titel
        self.view.pictures = {self.path: image.copy((image.width() - side) // 2, (image.height() - side) // 4, side, side)} \
            if side and self.path else {}
        self.view.viewport().update()

    def _put(self, label, text):
        label.setText(text)
        label.setVisible(bool(text))

    def show_mine(self, artist, heard, others):
        """Aus den eigenen Dateien. `artist`: missing.Artist oder None, `heard`: wie oft gehört, `others`: Alben anderer."""
        n = len(self.albums)
        parts = [f"{n} Alb{'um' if n == 1 else 'en'}"] if n else []
        if artist:
            parts.append(f"{artist.tracks} Titel")
            if artist.stars:
                parts.append(f"Ø {sum(artist.stars) / len(artist.stars):.1f} Sterne".replace(".", ","))
        if heard:
            parts.append(f"{heard}-mal gehört")
        self._put(self.count, "  ·  ".join(parts))
        self._put(self.genres, "  ·  ".join(g for g, k in artist.genres.most_common(5)
                                          if k * 20 >= artist.tracks) if artist else "")
        self.also.show_albums(others)

    def show_info(self, info, pages):
        """`pages`: [(Name, Adresse)] zusätzlich zu den Links aus der Datenbank."""
        self._put(self.styles, "Laut Discogs: " + ", ".join(info.styles[:6]) if info and info.styles else "")
        people = [f"Bürgerlich {info.real}"] if info and info.real and missing.norm(info.real) != self.key else []
        for word, names in (("Auch bei", info.groups), ("Mitglieder:", info.members)) if info else ():
            if names:
                people.append(f"{word} {', '.join(names[:6])}" + (" …" if len(names) > 6 else ""))
        self._put(self.people, "  ·  ".join(people))
        if (info.text if info else "") != self._text:
            self._text, self._whole = info.text if info else "", False
        self._show_text()
        have = {name for name, _url in (info.links if info else ())}
        both = [*(info.links if info else ()), *((n, u) for n, u in pages if n.removesuffix(" durchsuchen") not in have)]
        self._put(self.links, " &nbsp;·&nbsp; ".join(
            f'<a href="{html.escape(u)}" style="color:{theme.colors["acc"]}; text-decoration:none">{html.escape(n)}</a>' for n, u in both))

    def _show_text(self):
        text, link = " ".join(self._text.split()) if not self._whole else self._text, ""
        style = f'style="color:{theme.colors["acc"]}; text-decoration:none"'
        if len(self._text) > SHORT + 60:
            if not self._whole:
                text = text[:SHORT].rsplit(" ", 1)[0] + " … "
            link = f' <a href="#" {style}>{"Weniger" if self._whole else "Mehr"}</a>'
        self._put(self.text, html.escape(text).replace("\n", "<br>") + link if text else "")

    def _toggle_text(self, _link):
        self._whole = not self._whole
        self._show_text()

    # ---------- was fehlt ----------
    def show_lost(self, finder):
        key = self.key
        shown = bool(finder.online and finder.key_of(key))
        entry, lost, more = finder.lost_of(key) if shown else (None, [], 0)
        tiles = lambda single: [LostTile(r.id, r.title, "  ·  ".join(x for x in (r.kind, r.year) if x), 0, None, r)
                                for r in lost if (r.kind == missing.SINGLE) == single]
        records, singles = tiles(False), tiles(True)
        self.lost.show_albums(records, "laut MusicBrainz und Discogs" if finder.token else "laut MusicBrainz")
        self.lost_singles.show_albums(singles)
        busy = finder.asking(key)
        self._put(self.status, "" if not finder.online else
                  "Sieht nach, was dir fehlt …" if not finder.ready else
                  "" if not shown else
                  "Dieser Künstler ist bei „Fehlende Alben“ ausgeblendet" if finder.choices.get("artist:" + key) == missing.NO else
                  f"Sucht gerade online nach weiteren Platten ({busy}) …" if busy else
                  "" if lost else
                  "Dir fehlt nichts, soweit bekannt" if entry and entry.sure else
                  "Online nicht zu finden oder nicht sicher derselbe Künstler" if entry else "")
        self.link.setText(f"{more} weitere: Live, Remixe, Sammlungen …")
        self.link.setVisible(bool(more))
        self.missing.setVisible(not finder.online)   # führt zum Einschalten; sonst steht alles schon hier
        return [*records, *singles]

    def set_cover(self, which, image):
        for grid in (self.records, self.singles):
            grid.covers[which] = image
            grid.viewport().update()

    def _row(self, tile):
        r = tile.release
        return Row(self.key, r.title, kind_text(r), r.year, r)

    def _ask(self, grid, tile):
        item = grid.currentItem()
        rect = grid.visualItemRect(item) if item else grid.rect()
        self.menu.emit(self._row(tile), grid.viewport().mapToGlobal(rect.center()))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        side = Portrait.BIG if self.width() >= 620 and self.height() >= 460 else Portrait.SMALL
        if side != self.portrait.width():
            self.portrait.setFixedSize(side, side)

    def take_focus(self):
        next((g for g in self.grids() if g.count()), self.view).take_focus()
