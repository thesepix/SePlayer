# SePlayer — Projekt-Zusammenfassung & Übergabe (Stand: v1.3.56)

Diese Datei ist die **Einstiegs-Dokumentation für eine andere KI**, die hier weiterarbeiten soll.
Details/aktuelle To-dos stehen in `HANDOVER.md`, Historie in `CHANGELOG.md`, Features in `README.md`.

## 1. Ziel des Projekts
**SePlayer** (`thesepix/SePlayer`, PUBLIC, GPL-3.0) ist ein privater Desktop-Musikplayer im Stil von
MediaMonkey für Windows/macOS/Linux. Verteilung als **versionierte Binaries** (exe/dmg/linux) über
GitHub Actions bei jedem Tag `v*` — Version steht im Dateinamen UND in der Titelleiste.
Zweites Repo: **SeAnimation** (`thesepix/SeAnimation`) — beat-syncter OpenGL-Visualizer für Windows 11
(ebenfalls übergabefähig: HANDOVER.md/CHANGELOG/tools/check.py dort; main enthält alle Review-Änderungen,
z. B. `seanimation/analysis/grid.py`).

Nutzerprofil (wichtig für Entscheidungen): testet auf Windows-PC + Mac, hasst CI-E-Mails, Stale-Builds,
manuelles Mergen und Bugs, die über Releases persistieren. GUI soll „sauber an den Kanten" abschließen
(dunkle Titelleiste im Dark Mode wie MediaMonkey).

## 2. Stack & Architektur
- Python 3.12 (`​.python-version`), tkinter/ttk GUI, pygame (mixer) Audio, mutagen Tags, Pillow (Cover),
  pystray (Tray), imageio-ffmpeg (ffmpeg-Binary gebündelt). Gepinnte `requirements*.txt`.
- PyInstaller onefile windowed (`se_player.spec`); `sys.frozen` → `SDL_VIDEODRIVER=dummy` vor pygame-Import.
- `seplayer/`: `gui.py` (App), `audio.py` (PlaybackEngine, `free_file` für Rename-while-playing),
  `tags.py` (Rating in ALLE Felder: POPM/TXXX RATING MM/FLAC+OGG RATING, RATING WMP, FMPS_RATING; Cover APIC/PICTURE),
  `state.py` (state.json unter XDG config), `theme.py` (Hell/Dunkel + Windows-Titelleiste via DWM),
  `organize.py`, `search.py`, `convert.py`, `util.py`, `preferences.py`, `tray.py`, `properties.py`.
- Tests: `tests/` + `tools/check.py` (py_compile + YAML + unittest; GUI-Tests laufen unter Windows/macOS direkt,
  unter Linux mit DISPLAY/Xvfb — Rezept in tests/README.md). Test-Isolation über `SEPLAYER_CONFIG_DIR` + `SEPLAYER_NO_TRAY`.
- CI: `.github/workflows/build.yml` — Jobs `build` (win+linux Matrix) + `build-macos` (nur Tags/Dispatch,
  `if` mit github-only!). Release via softprops/action-gh-release; Cleanup behält neueste 3 Releases.
  Windows-Job prüft RT_MANIFEST der exe (`tools/check_manifest.py`, pefile).

## 3. Was gemacht wurde (Auszug, Details in CHANGELOG.md)
- v1.3.28: Start-Crash in exe gefixt (SDL dummy), macOS sign+dmg in CI.
- v1.3.29–33: Type-Ahead im Ordnerbaum (bind_all + Dedupe + Log `%APPDATA%\SePlayer\typeahead.log`),
  Suche (Strg+F), „Titel aus Dateiname übernehmen“, Auto-Organize während Playback.
- v1.3.34–39: h-Scrollbars, Sterne-Toolbar (1-Klick + ✕ löschen), Menüleiste weg (☰-Button), Toolbar
  klappbar (Pfeil/Alt), Sternefeld verschiebbar+🔒, Kontextmenü alphabetisch, Fortschrittsbalken größer.
- v1.3.40–43: Listen-Sterne größer (Root Cause: `theme_use` wischt Styles → Style erst in `_restyle_tk`),
  Klick-Hitbox auf gemessener Stern-Textbreite, DWM-Titelleiste mit HRESULT-Check/Retry/Polling + Border-Attr 34.
- v1.3.41/42: Resume (letzter Track+Position+Sortierung in state.json; `_resume_last` bleibt im letzten Ordner).
- v1.3.44–48: CI-Robustheit (macOS-Job einzeln, keine Runner-Kollision mehr; Cleanup keep-3).
- v1.3.49–50: **HOTFIX** — custom `app.manifest` in exe hat SxS-Fehler 14001 verursacht (exe startet nicht) →
  Manifest entfernt, Default-Manifest, CI-Guard parst RT_MANIFEST. Dunkle Titelleiste nur noch **runtime**
  (uxtheme 133/135/139/104 + `SetWindowTheme("DarkMode_Explorer")` + DWM 20/19/34/35/36).
- v1.3.51: Stern-Grafik-Experiment (Spalte #0) + Resume-Retry — **v1.3.51 hatte Regressionen** →
- v1.3.52: **Revert** auf normale verschiebbare Bewertungs-Spalte (Text-Sterne, Standard-Schrift, Hitbox an
  gemessener Textbreite); Resume-Retry bleibt.
- v1.3.53: Titelleiste (Rahmen-Neuzeichnen + richtiges uxtheme-Ordinal, Dialoge mit), Tray-Stop beim Beenden,
  Resume am Track-Ende, Type-Ahead verschluckt keine schnellen Wiederholungen mehr; GUI-Tests laufen unter Windows
  und fassen die echte state.json nicht mehr an.
- v1.3.54–55: Bewertungen nach RATING_SPEC.md, ID3-Version und ID3v1 bleiben erhalten.
- v1.3.56: goldene, größere Sterne in der Liste (`star_column.py`), scharfe Darstellung bei Windows-Skalierung (`dpi.py`).
- Repo-Standards: HANDOVER.md, AGENTS.md, CONTRIBUTING.md, PR/Issue-Templates, .editorconfig, .gitignore,
  CHANGELOG.md, tools/check.py, tests/, gepinnte Requirements, README.

## 4. Bekannte Bugs / offene Punkte
- **Windows-Titelleiste im Dark Mode:** runtime-only (ohne Manifest, wg. SxS); v1.3.53 zeichnet den Rahmen
  aktiv neu (vom Nutzer bestätigt). Auf macOS folgt die Titelleiste dem Systemmodus.
- **Geplant:** Qt-Prototyp (PySide6) auf Branch `wip/qt`, weil Titelleiste/Sterne/Type-Ahead tkinter-Grenzen sind.
- **Sterne in der Liste** liegen seit v1.3.56 als Canvas über der Textspalte (Zell-Image in #0 war in v1.3.51 gescheitert).
- Release **v1.3.49** hat keine exe (CI-Pwsh-Hereredoc-Bug, in v1.3.50 gefixt) — ignorieren, neueste nehmen.
- SeAnimation: ggf. offene Dependabot-PRs in der Web-UI mergen; alte `vibe/*`-Branches aufräumen.
- User-seitig (nicht im Code): Actions-Artefakt-Retention auf 1 Tag stellen; Repo-Beschreibung/Topics setzen.
- SePlayer↔SeAnimation-Kopplung (OSC/UDP FFT) war mal im Gespräch, nie umgesetzt.

## 5. How-to Weiterentwickeln
- Lokal: `pip install -r requirements.txt -r requirements-build.txt`, `python -m se_player` bzw.
  `python se_player.py`; Checks: `python3 tools/check.py` (GUI-Tests brauchen Xvfb, Rezept in tests/README.md).
- Release: `python3 tools/check.py` grün → Commit auf `main` pushen → `git tag vX.Y.Z && git push origin vX.Y.Z`
  (Tags NIEMALS löschen/re-pushen!). CI baut exe/dmg/linux und erstellt das Release (Cleanup keep-3).
- Je nach Umgebung kann das gh-Token mutierende REST-Calls (PR/Merge/Re-run) blockieren — dann den Nutzer in der Web-UI fragen.
- Branches: direkt auf `main` pushen geht als Owner (Ruleset-Bypass-Warnung ist OK).

## 6. Gelernte Fallstricke (nicht wiederholen! — Details in HANDOVER.md §3b)
- **Kein custom app.manifest in die Windows-exe** einbetten (SxS-Fehler 14001, exe startet nicht). CI-Guard prüft das.
- `theme.apply()` ruft `style.theme_use()` auf → eigene ttk-Styles erst DANACH setzen (`_restyle_tk`).
- GitHub job-level `if` kennt KEINEN matrix-Kontext; pwsh auf Windows kann keine bash-Heredocs (`<<'PY'`).
- macOS-Runner ist knapp: nie main-push und tag-Run gleichzeitig auf macOS laufen lassen (Job wurde gecancelt → dmg fehlte).
- `tk.Scale` horizontal: Balkendicke heißt `-width`, nicht `-height`.
- Treeview-Spalte #0 (tree) meldet Region „tree“, nicht „cell“ — Klick-Handler müssen das abfangen (war der v1.3.51-Bug).
- Sandbox dieser Umgebung wird zwischen Nachrichten gewiped: immer re-clone + `git fetch/reset --hard origin/main`,
  Patch+Verify+Commit+Push in EINER bash-Session; pip-Pakete danach evtl. neu installieren.
- DWM-Titelleiste: nur bei HRESULT==S_OK als erfolgreich werten, sonst Retry; danach Rahmen neu zeichnen
  (`SWP_FRAMECHANGED` + `WM_NCACTIVATE`), sonst bleibt sie grau bis zum Fokuswechsel. uxtheme-Ordinal 135 =
  `SetPreferredAppMode`, 139 ist nur eine Abfrage.
- **GUI-Tests nie gegen das echte Konfig-Verzeichnis**: `XDG_CONFIG_HOME` wirkt unter Windows nicht → `SEPLAYER_CONFIG_DIR`.
