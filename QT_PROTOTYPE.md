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

- Klicken in der Liste wählt nur aus, Doppelklick spielt ab (eigene Erkennung, verträgt leichtes Verrutschen und kurze
  Hänger). Bearbeitet wird mit F2, Rechtsklick oder wie in MediaMonkey: markierte Zeile anklicken und stillhalten.
- Windows: `WM_NCHITTEST` beantwortet das Fenster selbst (`_hit`). Qt schickt sonst bei dieser Frage schon einen
  Mausklick voraus, jeder echte Klick zählt doppelt. Nur mit echten Klicks sichtbar, nicht mit QTest/PostMessage.
- Windows malt beim Aktivieren/Verschieben seine eigene Titelleiste über die obere Zeile; `MainWindow.nativeEvent`
  fängt diese Malaufträge ab.

## Offen
- Test durch den Nutzer unter Windows; macOS und Linux bisher nur automatisch getestet, nie von Hand.
- Release-Build (`build.yml`) baut weiterhin die tkinter-Version.
- Seltene Hänger in der CI: Deadlock zwischen Qt-Audio-Thread und GUI-Thread, behoben in `Player._avoid_deadlock`.
  Hängt ein Test, geben die Tests alle Threads aus, unter macOS zusätzlich die vollständigen Aufrufstapel.
- Linux braucht zum Abspielen u. a. `libva2`, `libva-drm2`, `libva-x11-2`, `libpulse0` (Liste in `.github/workflows/qt-tests.yml`).
