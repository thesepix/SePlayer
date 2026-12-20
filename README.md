# SePlayer

Desktop-Musikplayer für **Windows, macOS und Linux** — geschrieben in Python mit Qt (PySide6). Seit 1.4.0 ist die Qt-Oberfläche die veröffentlichte Version; die alte tkinter-Oberfläche (`se_player.py`) liegt noch im Code, wird aber nicht mehr gebaut. Als fertige Datei (exe/dmg/Linux-Binary) startbar **ohne Python-Installation**.

## Für Entwickler & KI-Agenten

- [AGENTS.md](AGENTS.md) — Kurzregeln für KI-Agenten (Build, Tests, Release-Flow)
- [HANDOVER.md](HANDOVER.md) — vollständiger Projekt-Kontext, Historie, offene Punkte
- [CONTRIBUTING.md](CONTRIBUTING.md) — Setup, Entwicklung, PR-Prozess
- [CHANGELOG.md](CHANGELOG.md) — Versionshistorie
- Vor jedem Commit: `python3 tools/check.py` (Tests inkl. headless GUI-Test, siehe `tests/README.md`)
- Lizenz: GPL-3.0 (s. LICENSE)

## Funktionen

- **Folder-basierter Datei-Browser:** links ein aufklappbarer Ordner-Baum der Festplatte
  (unter Windows werden alle Laufwerke als Wurzeln angezeigt, sonst `/` und das Home-Verzeichnis).
  Jeder Ordner hat einen fetten **„Alle"**-Eintrag (rekursiv alle Tracks darunter auf einen Schlag),
  ganz oben ein globaler **„Alle"**-Knoten (alle Favoriten bzw. der zuletzt geöffnete Ordner)
- **Sterne-Bewertung per 1-Klick-Feld in der Toolbar oben** („Bewertung: ★★★★★“): Klick auf einen Stern
  setzt die Bewertung für alle markierten Titel (Hover-Vorschau); alternativ weiter das alphabetisch sortierte Rechtsklick-Menü oder
  Klick direkt in die Bewertungs-Spalte der Liste
- **Menü ohne grauen Balken:** Menüs (Datei/Bearbeiten/Ansicht/Hilfe) hängen am **☰-Button** in der Toolbar;
  die Toolbar klappt per **Pfeil ▴** oder **Alt-Taste** ein/aus (schmaler Strip mit ▾ zum Wiederaufklappen)
- **Sterne-Bewertung verschiebbar + fixierbar:** per Griff „⋮⋮“ nach **links / Mitte / rechts** ziehen (Position wird gespeichert), mit **🔒** fixieren; Sterne groß & fett, plus **✕** zum Löschen (0 Sterne)
- **Toolbar oben & Statusleiste unten** (MediaMonkey-Vorbild): Suchfeld rechts oben filtert die Liste live
  (Treffer-Anzeige, Esc leert, „Erweitert …“ = Volltextsuche Strg+F); Statusleiste zeigt Playing/Auswahl
  (Anzahl + Gesamtdauer) und die Zeit pos/gesamt; Sortier-Pfeil im aktiven Spaltenkopf, horizontale Scrollleisten für Liste und Baum (lange Spalten wie „Pfad“ komplett lesbar)
- **Dateiliste:** alle Audiodateien des gewählten Ordners in der Mitte, inkl. Tags
  (Titel, Interpret, Album, Sternebewertung, Dauer, Format/Bitrate), sortierbar per Klick auf die Spaltenköpfe (Bewertungs-Spalte mit großen Sternen, Klick auf einen Stern setzt die Bewertung exakt)
- **Album-Cover:** links unten wird das Cover des ausgewählten Albums angezeigt
- **Resume:** letzter Track + Abspielposition + Sortierung werden gespeichert und beim Start wiederhergestellt (Einstellungen → abschaltbar)
- **Player-Leiste unten:** ⏮ Vorheriger, ▶/⏸ Play/Pause, ⏹ Stop, ⏭ Nächster, Fortschrittsbalken
  (klickbar zum Springen), Zeitanzeige (aktuell/gesamt), Lautstärke-Regler
- **Tags & Sternebewertungen (Popularimeter):** Anzeige der Bewertung als ★ in der Liste;
  Setzen/Entfernen per **Rechtsklick → „Sternebewertung setzen“**
  - MP3: ID3-`POPM`-Frame (Rating-Byte, 5 Sterne = 255)
  - FLAC/OGG: Vorbis-Comments `RATING` (0–100) und `FMPS_RATING` (0–5)
- **Flexibles Layout:** alle Bereiche über verschiebbare Trennlinien (PanedWindow) anpassbar;
  Fenstergröße, Sash-Positionen, **letzter Ordner**, Favoriten und Spalten werden gespeichert
  und beim nächsten Start wiederhergestellt
- **Favoriten:** beliebige Ordner links oben anpinnen („+ pin“ bzw. *Ansicht → … pinnen*),
  per Doppelklick direkt laden
- **Type-Ahead (Buchstaben tippen):** im Ordnerbaum, in der Titelliste und in den Favoriten springt
  der getippte Text (case-insensitiv) direkt zum passenden Eintrag; der Puffer wird im Rahmen oben
  links angezeigt (z. B. „Ordner ‚v‘“)
  (Reihenfolge: Geschwister des aktuellen Knotens → alle geladenen Baumknoten → direkt im
  Dateisystem des aktuellen Ordners; nicht aufklappte Ordner werden dafür automatisch geladen)
  Diagnose bei Problemen: Tastendrücke werden in `<Config>/SePlayer/typeahead.log` protokolliert
  (Windows: `%APPDATA%\SePlayer\typeahead.log`)
- **Suche (Strg+F bzw. Ansicht → Suchen …):** rekursive Suche ab einem Ordner nach Dateiname UND
  Tags (Titel/Interpret/Album/Genre), max. 500 Treffer, Stop-Taste; Doppelklick auf einen Treffer
  lädt dessen Ordner im Baum und spielt den Titel ab
- **Konfigurierbare Spalten:** über *Ansicht → Spalten anpassen …* Felder ein-/ausblenden,
  Reihenfolge per ▲/▼ ändern, Breite setzen — verfügbare Felder: Track-Nr., Disc, Titel, Interpret,
  Album, Bewertung, Dauer, Bitrate, Genre, Jahr, Kommentar, Größe, Format, Datei, Pfad
- **Eigenschaften-Dialog:** Rechtsklick auf einen Titel → „Eigenschaften …“ — Reiter **Tags**
  (Titel, Interpret, Album, Albuminterpret, Komponist, Genre, Jahr, Track, Disc, Kommentar,
  Bewertung — alles editierbar), **Details** (Pfad, Größe, Bitrate, Samplerate, Kanäle, Dauer)
  und **Bewertungsfelder** (welche Rating-Felder in der Datei stehen)
- **Direkt in der Liste bearbeiten:** Zelle eines markierten Titels anklicken → Feld wird editierbar
  (Titel, Interpret, Album, Genre, Jahr, Kommentar, Track-Nr., Disc — Enter schreibt den Tag in die Datei,
  Esc bricht ab). **Bewertung: ein Klick auf die Sterne in der Spalte „Bewertung"** setzt direkt 1–5 Sterne
  (Position in der Zelle = Sternzahl; 0 Sterne über Rechtsklick → „Bewertung entfernen").
- **Mehrfachauswahl:** mehrere Titel markieren (Klick, Maus-Ziehen, Strg+Klick, Shift+Klick, **Strg+A** = alle)
  — Rechtsklick-Menü (Bewertung, Eigenschaften) wirkt auf **alle** markierten Dateien, z. B. Artist eines
  ganzen Albums ändern
- **Tastenkürzel:** Enter = markierten Titel bzw. im Ordnerbaum den ganzen Ordner abspielen,
  Leertaste = Play/Pause, Strg+→ / Strg+← = nächster/vorheriger Titel. Im Baum: Pfeiltasten = bewegen und
  auf-/zuklappen, Rücktaste = eine Ebene höher, Tab = zur Liste; in der Liste bringt ← zurück zum Baum
- **Spalten per Rechtsklick auf die Kopfzeile** ein-/ausblenden und per Drag verschieben
  (Reihenfolge wird gespeichert); Felder: Nr., Titel, Interpret, Album, Bewertung, Dauer, Bitrate,
  Genre, Jahr, Kommentar, Größe, Format, Datei, Pfad
- **Einstellungen (Preferences):** Farbschema **Hell/Dunkel** (Dark Mode), „letzten Ordner beim Start
  laden", Start-Lautstärke — alles in state.json gespeichert
- Rechtsklick auf einen Titel → **„Im Explorer/Finder öffnen"** (Windows: Explorer mit markierter
  Datei, macOS: Finder, Linux: Dateimanager)
- **Umbenennen/Beschreiben während der Wiedergabe** (Windows-Sperre WinError 32): die spielende Datei
  wird für 20 ms durch eine stille WAV ersetzt (Handle wird freigegeben), dann umbenannt/beschrieben
  und ab letzter Position weiter abgespielt
- **Auto-Organize (Umbenennen per Muster)** wie in MediaMonkey: Rechtsklick → „Auto-Organize: umbenennen …",
  Muster z. B. `## - artist - title` (`##` = Track-Nr. zweistellig, `#` = Track-Nr., `<feld>` oder
  Feldname als Wort = Tag-Wert, z. B. `<Artist> - <Title>`), mit Live-Vorschau und Kollisions-Schutz — funktioniert auch während der Wiedergabe, auch für den gerade
  spielenden Titel (wird am neuen Namen nahtlos an derselben Stelle fortgesetzt)
- **Titel aus Dateiname übernehmen:** Rechtsklick → „Titel aus Dateiname übernehmen“ setzt den Titel-Tag
  aus dem Dateinamen (z. B. `02 - Artist - Titel.mp3` → Titel „Titel“) — für alle markierten Dateien auf
  einmal, inkl. Vorschau der Änderungen; praktisch zum Reparieren überschriebener Titel
- Mehrfachauswahl auch per **Maus-Ziehen** (Bereich markieren) zusätzlich zu Strg/Shift+Klick
- **Cover-Reiter** in den Eigenschaften: Cover anzeigen, ersetzen oder entfernen
- Automatischer Wechsel zum nächsten Titel am Track-Ende

## Bewertungsfelder (Rating)

Bewertungen werden in **allen bekannten Feldern** gelesen und geschrieben:

| Datei | Felder |
|---|---|
| MP3 (ID3) | `POPM` (POPULARIMETER — Traktor, MediaMonkey neu, Skala 0–255) und TXXX `RATING MM` (MediaMonkey alt, 0–100) |
| FLAC/OGG | `RATING` (MediaMonkey), `RATING WMP` (Traktor), `FMPS_RATING` |

Beim Lesen wird das erste gesetzte Feld verwendet (Skalen 0–5 / 0–100 / 0–255 werden automatisch
auf 0–5 Sterne normiert), beim Schreiben werden alle Felder des Formats beschrieben.

## Unterstützte Formate

Über SDL_mixer (in pygame enthalten): **MP3, FLAC, OGG/Vorbis, WAV, OPUS** (je nach System-Build).
FLAC und MP3 sind die priorisierten Formate und funktionieren überall.

Hinweis: M4A/AAC/WMA werden im Datei-Browser mit aufgeführt, können aber von SDL_mixer nicht
decodiert werden — beim Abspielen erscheint dann ein entsprechender Hinweis. Für diese Formate
wäre ein VLC-basierter Player nötig.

## Fertige Programmdateien (kein Python nötig)

Zum Starten wird **keine Python-Installation und keine PATH-Variable** gebraucht — es gibt
fertige Dateien pro System:

- **Windows:** `SePlayer-vX.Y.Z.exe` — Doppelklick genügt. Beim ersten Start meldet sich evtl. der
  Windows-SmartScreen (App ist nicht signiert) → „Weitere Informationen" → „Trotzdem ausführen".
  Die Version steht im **Dateinamen**, im **Fenstertitel** und unter *Hilfe → Über*.
- **macOS:** `SePlayer-vX.Y.Z.dmg` — DMG **einmalig** öffnen, `SePlayer.app` per Drag & Drop in den
  Programme-Ordner (Applications-Link liegt direkt im DMG), DMG auswerfen. Danach startet man
  SePlayer normal aus dem Programme-Ordner — die DMG wird nicht mehr gebraucht.
  Erster Start nach dem Download: Gatekeeper meldet sich einmalig → Rechtsklick auf die App →
  „Öffnen" (oder Systemeinstellungen → Sicherheit → „Trotzdem öffnen"). Ohne Apple-Developer-
  Signierung (kostenpflichtig) erscheint dieser eine Hinweis immer. (Die .app im DMG ist per ad-hoc-Signatur bereits signiert und wird in CI verifiziert.)
- **Linux:** `SePlayer-linux-vX.Y.Z` — `chmod +x SePlayer-linux-vX.Y.Z && ./SePlayer-linux-vX.Y.Z`
  (braucht glibc, auf den meisten Distributionen vorhanden)

Die Binaries werden automatisch per **GitHub Actions** gebaut: bei jedem Push auf `main` als
Workflow-Artefakte (Retention 3 Tage, Dateiname `dev-<commit>`) und bei jedem Tag `vX.Y.Z`
(z. B. `git tag v1.3.33 && git push origin v1.3.33`) als **Release** mit allen drei versionierten
Dateien (`SePlayer-vX.Y.Z.exe` / `.dmg` / `SePlayer-linux-vX.Y.Z`) unter
https://github.com/thesepix/SePlayer/releases — ältere Releases werden automatisch gelöscht
(nur das neueste bleibt). Die Version steht außerdem in `seplayer/__init__.py` (`__version__`)
und wird im **Fenstertitel** sowie unter *Hilfe → Über* angezeigt.

Ein manuelles „Run workflow“ im Actions-Tab ist **nicht nötig**: Der Workflow „Binaries bauen“ startet bei jedem Push auf `main` und bei jedem Tag `v*` von allein. Fertige Downloads liegen unter **Releases** → https://github.com/thesepix/SePlayer/releases (Dateiname enthält die Version, z. B. `SePlayer-v1.3.33.exe` / `.dmg`).

## Entwicklung: Voraussetzungen & Start mit Python

- Python 3.12 (`.python-version`; CI baut mit 3.12) — auf dem Mac am besten von https://www.python.org/downloads/
  (diese Installation bringt pip mit)
- Ein Ausgabegerät (Soundkarte) — logisch notwendig zum Abspielen

```bash
pip3 install -r requirements-qt.txt # unter Windows meist: pip
python3 se_player_qt.py             # unter Windows meist: python
```

### Mac: „zsh: command not found: pip / python"

macOS bringt `python` und `pip` nicht im PATH. Lösung mit `python3` und einem virtuellen Environment:

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements-qt.txt
python se_player_qt.py
```

Falls `python3` ebenfalls fehlt: Python 3 von python.org installieren und danach ein neues
Terminalfenster öffnen. Innerhalb des aktivierten venv funktionieren danach auch `python` und `pip`.

## Selbst bauen (auf dem jeweiligen System; Cross-Build geht nicht)

```bash
pip3 install -r requirements-qt.txt -r requirements-build.txt
pyinstaller se_player_qt.spec --noconfirm --clean
# Ergebnis in dist/:  SePlayer.exe (Windows) | SePlayer.app (macOS) | SePlayer (Linux)
# macOS .app -> .dmg:  hdiutil create -volname SePlayer -srcfolder dist/SePlayer.app -ov dist/SePlayer.dmg
```

## Bedienung

1. Links im Ordner-Baum einen Ordner aufklappen und anklicken (oder *Datei → Ordner öffnen …*)
2. In der Mitte per Doppelklick oder **Enter** einen Titel starten; mehrere Titel per Strg/Shift-Klick markieren
3. Unten über die Player-Leiste steuern; Fortschrittsbalken ziehen = Springen im Titel
4. Rechtsklick auf einen Titel → Sternebewertung (1–5 ★) setzen oder „Eigenschaften …“ zum
   Bearbeiten aller Tags; Bewertungen landen in allen bekannten Rating-Feldern (siehe oben)

## Projektstruktur

```
seplayer/  (Repo)
├── se_player.py                 # Startpunkt
├── se_player.spec               # PyInstaller-Spec (fertige Binaries: exe/app/linux)
├── requirements.txt             # Laufzeit-Dependencies, gepinnt (pygame, mutagen, Pillow, pystray, imageio-ffmpeg)
├── requirements-build.txt       # Build-Dependencies, gepinnt (PyInstaller)
├── .python-version              # Python 3.12
├── .editorconfig                # UTF-8, LF, 4 Spaces
├── .github/workflows/build.yml  # automatischer Binary-Build + Releases (exe / dmg / linux)
├── .github/PULL_REQUEST_TEMPLATE.md + .github/ISSUE_TEMPLATE/   # PR-/Issue-Vorlagen
├── README.md                    # Doku: Funktionen, Installation, Bedienung
├── AGENTS.md                    # Kurzregeln für KI-Agenten
├── CONTRIBUTING.md              # Setup, Entwicklung, PR-Prozess
├── HANDOVER.md                 # Projekt-Kontext für Übergabe (Zustand, offene Punkte, Fallen)
├── CHANGELOG.md                 # Versionshistorie
├── LICENSE                      # GPL-3.0
├── tools/check.py               # Ein-Kommando-Check vor jedem Commit (Syntax + AST + YAML + Tests)
├── tests/                       # Unit-Tests + headless GUI-Test (Xvfb-Rezept in tests/README.md)
└── seplayer/
    ├── __init__.py              # __version__
    ├── audio.py                 # Wiedergabe-Engine (pygame.mixer; SDL-Dummy in gepackten Builds; free_file-Guard)
    ├── tags.py                  # Tags/Ratings/Cover lesen+schreiben (POPM, RATING MM, RATING, RATING WMP, RIFF-INFO)
    ├── state.py                 # state.json (Fenster, letzter Ordner, Favoriten, Spalten, Theme …)
    ├── theme.py                 # Farbschema Hell/Dunkel
    ├── util.py                  # Dateinamen-Muster, title_from_filename, Format-Helfer
    ├── gui.py                   # tkinter-Oberfläche (Favoriten, Baum, Liste, Player, Type-Ahead, Kontextmenü)
    ├── search.py                # Suche (Strg+F)
    ├── properties.py            # Eigenschaften-Dialog (Mehrfachauswahl)
    ├── organize.py              # Auto-Organize (Umbenennen per Muster)
    ├── convert.py               # WAV→FLAC/MP3 (ffmpeg)
    ├── preferences.py           # Einstellungen
    ├── tray.py                  # Tray-Icon (pystray)
    └── assets/                  # S-Icon (png/ico)
```
