# SePlayer Qt-Prototyp (Branch `wip/qt`)

Ziel: prüfen, ob ein Umstieg der Oberfläche von **tkinter** auf **Qt (PySide6)** die Dauer-Baustellen
der tkinter-Version löst. Sprache bleibt **Python**; `seplayer/tags.py`, `seplayer/util.py` und
`seplayer/state.config_dir()` werden unverändert wiederverwendet.

## Starten

```bash
pip install -r requirements-qt.txt
python se_player_qt.py
```

exe bauen (Windows/macOS/Linux, jeweils auf dem System selbst):

```bash
pip install -r requirements-qt.txt -r requirements-build.txt
pyinstaller se_player_qt.spec --noconfirm --clean   # -> dist/SePlayer-Qt(.exe), ca. 52 MB unter Windows
```

Der Prototyp speichert seinen Zustand in **`state_qt.json`** (neben `state.json`), stört die
tkinter-Version also nicht.

## Was der Prototyp kann

| Thema | tkinter (v1.3.53) | Qt-Prototyp |
|---|---|---|
| Dunkle Titelleiste | DWM/uxtheme-Hacks, ~10 Releases | Fusion + Farbschema, ein dokumentierter DWM-Aufruf am echten HWND, Dialoge automatisch |
| Größere Sterne nur in der Liste | nicht sauber machbar (v1.3.51 revertiert) | `StarDelegate`: eigene Zeichnung nur in der Bewertungs-Spalte, exakte Hitbox, Hover-Vorschau |
| Type-Ahead im Ordnerbaum | eigene Logik, ~15 Releases | in `QTreeView` eingebaut (`keyboardSearch`) |
| Spalten verschieben/ausblenden/speichern | eigener Code | `QHeaderView` (Drag, Rechtsklick, `saveState`) |
| Wiedergabe | pygame, eigene Uhr, kein M4A/AAC/WMA | QtMultimedia (FFmpeg): genaue Position, Seek, auch WMA/M4A getestet |
| Tray | pystray (Thread) | `QSystemTrayIcon` |
| Große „Alle“-Ordner | Thread + `after` | `QThreadPool`, GUI bleibt bedienbar |

Außerdem: Favoriten, Live-Suche (Strg+F), Bewertung per Toolbar für alle markierten Titel,
Kontextmenü (Abspielen, Bewertung, Im Explorer zeigen), Cover, Loop aus/alle/einer,
Resume (Track + Position, am Ende → von vorn), Fenster-/Splitter-/Spalten-Layout gespeichert,
spielender Titel orange.

## Noch nicht im Prototyp (aus der tkinter-Version zu portieren)

- Eigenschaften-Dialog (Tags/Details/Bewertungsfelder/Cover bearbeiten), Inline-Edit in der Liste
- Auto-Organize, „Titel aus Dateiname übernehmen“, Konvertieren (WAV→FLAC/MP3)
- Erweiterte Suche (rekursiv, Strg+F-Dialog) — im Prototyp nur Live-Filter
- „Alle“-Knoten im Baum (im Prototyp: Rechtsklick auf Ordner → „Alle Titel darunter laden“)
- Einstellungen-Dialog, Sterne-Toolbar verschiebbar/fixierbar, Toolbar einklappen
- CI-Build (bewusst noch nicht in `build.yml`, damit keine Releases entstehen)

## Tests

`tests/test_qt_proto.py` (offscreen, eigenes Konfig-Verzeichnis, wird ohne PySide6 übersprungen):
Stern-Hitbox, Bewertung schreiben + Live-Filter, rekursiver Scan, Ordner laden + Layout speichern,
Resume, Type-Ahead im Baum.
