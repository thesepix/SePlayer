# SePlayer mit Qt-Oberfläche (Branch `wip/qt`)

Start: `pip install -r requirements-qt.txt`, dann `python se_player_qt.py`.
exe: `pip install -r requirements-build.txt`, dann `pyinstaller se_player_qt.spec --noconfirm` → `dist/SePlayer-Qt(.exe)`.
Tests: `python -m unittest tests.test_qt` (offscreen, eigenes Konfig-Verzeichnis).

Eigener Zustand in `state_qt.json`. Beim ersten Start werden Favoriten, Ordner und Einstellungen aus
`state.json` gelesen; die tkinter-Version bleibt unverändert benutzbar.

## Anders als in der tkinter-Version
- Eine obere Zeile, die unter Windows/macOS zugleich Titelleiste ist; Mini-Player; Seitenleiste ausblendbar.
- Favoriten über dem Ordnerbaum, Pfadzeile mit anklickbaren Ebenen, Sterne des laufenden Titels in der Player-Leiste.
- Wiedergabe über QtMultimedia statt pygame (auch M4A/WMA).
- Große Ordner laden in Portionen, Konvertieren und Suchen laufen im Hintergrund.
- Systemordner und versteckte Ordner (`$…`, `.…`) erscheinen nicht im Baum.

## Offen
- Test durch den Nutzer unter Windows; macOS und Linux bisher nur automatisch getestet, nie von Hand.
- Release-Build (`build.yml`) baut weiterhin die tkinter-Version.
