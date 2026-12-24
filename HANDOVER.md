# SePlayer — Handover / Kontext für die nächste KI

**Repo:** `thesepix/SePlayer` (**PUBLIC** — alles inkl. dieser Datei ist öffentlich sichtbar) · **Aktueller Stand:** `v1.3.56` (Version steht maßgeblich in `seplayer/__init__.py`)
**Projekt:** privater Desktop-Musikplayer (MediaMonkey-artig) für Windows/macOS/Linux.
**Nutzer:** deutschsprachig, testet primär auf einem Windows-PC, auch Mac. Mag robuste Datei-Sperr-Behandlung
(Umbenennen/Beschreiben während der Wiedergabe), versionierte Binaries (nie „welche Version teste ich gerade?"),ärgert sich über CI-Benachrichtigungs-Mails und über das Testen staler Exes.

---

## 1. Stack & Build

- Python 3.12, Qt (PySide6), mutagen (Tags), imageio-ffmpeg (Konvertierung, Lautheit).
- PyInstaller **onefile, windowed**: `se_player_qt.spec`.
- CI `.github/workflows/build.yml`: `on: push branches:[main], tags:["v*"], workflow_dispatch`; Matrix windows-latest / macos-latest / ubuntu-22.04; `permissions: contents: write`.
  - Artefakt-Upload nur bei main-Pushes (`retention-days: 3`, `continue-on-error: true`).
  - Release bei Tags `v*` via softprops/action-gh-release mit versionierten Dateinamen (`SePlayer-vX.Y.Z.exe/.dmg`, `SePlayer-linux-vX.Y.Z`; auf main: `dev-<sha>`).
  - Cleanup-Step löscht alle älteren Releases (nur neuestes bleibt) — `shell: bash`, `continue-on-error: true`, `gh api .../releases?per_page=100 --jq ... .id` + DELETE (NICHT `gh release list --json databaseId`, das ist ungültig; keine `gh api --arg`).
  - macOS: `codesign --force --deep --sign - dist/SePlayer.app` + `codesign --verify --deep --strict`, DMG mit Applications-Symlink (`hdiutil ... -format UDZO`), `xattr -cr` + DMG ad-hoc signieren.
- Version steht in `seplayer/__init__.py` (`__version__`) und erscheint im **Fenstertitel** + Hilfe→Über. Artefakt-Dateinamen enthalten die Version.
- **Binaries bauen automatisch** bei jedem Push auf main und jedem Tag `v*` — der Nutzer muss nichts manuell im Actions-Tab starten („Run workflow" nur für Ausnahmen). Downloads: https://github.com/thesepix/SePlayer/releases
- macOS: DMG einmalig öffnen, `SePlayer.app` per Drag&Drop in den Programme-Ordner ziehen, danach normal starten. Ad-hoc signiert; der einmalige Gatekeeper-Hinweis (Rechtsklick→Öffnen bzw. „Trotzdem öffnen") ist ohne kostenpflichtige Apple-Notarisierung nicht vermeidbar. Windows: SmartScreen → „Weitere Informationen" → „Trotzdem ausführen".

## 2. Dateiaufbau

- `se_player_qt.py` — Einstieg. `seplayer_qt/` — Oberfläche (Übersicht in §3a und `QT_PROTOTYPE.md`). `handy/` — Android-App.
- `seplayer/` — Logik ohne Oberfläche und ohne Qt, u. a. `tags.py` (Tags/Sterne/Cover, siehe `RATING_SPEC.md`; Wiederholung bei
  gesperrten Dateien in `_patient`), `state.py` (Einstellungen, `config_dir()`), `fileops.py` (Umbenennen, Konvertieren),
  `gonic.py` (Musikserver), `errorlog.py` (`fehler.log`), `traktor.py`, `check.py` (Albumregeln).
- Die alte tkinter-Oberfläche (`gui.py`, `audio.py` …) ist entfernt; letzter Stand mit ihr: Tag `v1.4.0`.

## 3. Versionshistorie

→ siehe [CHANGELOG.md](CHANGELOG.md) (neueste oben). Release-Regel: Version bumpen → Commit `vX.Y.Z: …` → push main → Tag `vX.Y.Z` pushen (nie löschen/re-pushen).

## 3a. Aktueller Arbeitsstand (vor jeder Aufgabe ausfüllen, nach jedem Teilschritt aktualisieren)

**Stand v1.3.53 (erledigt):** Titelleiste (Rahmen-Neuzeichnen via `SWP_FRAMECHANGED` + `WM_NCACTIVATE`,
richtiges Ordinal 135 = `SetPreferredAppMode`, Dialoge mit), Tray-Stop beim Beenden, Resume am Track-Ende,
Type-Ahead-Dedupe über `event.time`, Tests laufen unter Windows (32/32). Details: CHANGELOG.

**Nächste Aufgabe:** Qt-Version auf Branch `wip/qt` fertigstellen. Das Layout (eine obere Zeile, Seitenleiste,
Player-Leiste, Mini-Player) hat der Nutzer als Entwurf gesehen und freigegeben. (Erledigt; weiterer Umbau auf `wip/umbau`.)

- Start: `python se_player_qt.py` (`requirements-qt.txt`), exe: `se_player_qt.spec`, Tests: `tests/test_qt.py`
  (laufen per `.github/workflows/qt-tests.yml` auf allen drei Systemen).
- `theme.py` Farben/Icons/Stylesheet · `widgets.py` obere Zeile, Regler, Cover · `library.py` Baum, A–Z, Playlists · `pages.py` Bibliothek/Gemerkt/Künstler/Suche · `collection.py` Verzeichnis der Sammlung (Suche, CD1/CD2) ·
  `models.py` Daten, Filter/Sortierung, Laden · `tracklist.py` Liste + Sterne · `dialogs.py` · `window.py` Hauptfenster.
- `TrackView` ist bewusst kein QSortFilterProxyModel: das brauchte bei 60.000 Titeln rund 30 s pro Sortierung.
- Windows-Titelleiste: `_own_title_bar()` — Qt malt sonst Logo/Titel/Knöpfe über die obere Zeile.
- Signale aus Hintergrund-Threads nur mit Methoden verbinden, nicht mit lambdas (GUI-Thread).

Weiterhin verbindlich:
- Baum-Bedienung (Nutzerwunsch): Navigieren darf nie die Wiedergabe ändern; Enter spielt den Ordner; immer alphabetisch;
  verzögert laden.
- Test-Isolation: `SEPLAYER_CONFIG_DIR` (überschreibt das Konfig-Verzeichnis).

## 3b. Versucht und gescheitert (nicht wiederholen; vieles davon betraf die entfernte tkinter-Oberfläche)

- Root-weites KeyPress-Binding: wird von der Treeview-Klassen-Binding gebrochen → deshalb bind_all + root + Widgets mit Serial-Dedupe.
- Nur Widget-Bindings (v1.3.18–28): auf manchen Systemen unzuverlässig.
- Sibling-first-Suchreihenfolge (v1.3.29): falsches Ziel → jetzt Kinder des Knotens zuerst.
- Programmatisches `open=True` feuert KEIN `<<TreeviewOpen>>` → `_ensure_populated` lädt Kinder nach.
- „video system not initialized“ in gepackten Builds → `SDL_VIDEODRIVER=dummy` bei `sys.frozen` (v1.3.28).
- `gh release list --json databaseId` und `gh api --arg` sind ungültig; CI-Cleanup braucht `shell: bash` + `gh api …/releases?id`.
- Multi-Edit vor v1.3.20 überschrieb die Titel aller markierten Tracks → `plan_save` schreibt nur geänderte Felder.
- Custom app.manifest in die Windows-exe einbetten (v1.3.44, `manifest=` im spec): exe startet NICHT mehr — Win32-Fehler 14001 „side-by-side configuration is incorrect“ (SxS/Activation Context kaputt). Seit v1.3.49 wieder Default-Manifest; CI-Windows-Job parst RT_MANIFEST als Guard. Dark-Mode-Titelleiste nur noch Laufzeit (uxtheme 133/135/104 + DWM 20/19/34/35/36).
- EQ-Visualizer (v1.3.40, ffmpeg→Goertzel auf Canvas): zu groß/langsam, Performance-Killer → in v1.3.41 wieder entfernt. Nicht wieder so umsetzen; falls gewünscht: klein (≤30 px), throttled, optional per Schalter.
- v1.3.9-Type-Ahead ging durch Sandbox-Wipe verloren → immer in einem Schritt committen.
- Stern-Grafik als Baumspalte #0 (v1.3.51): brach Klick-Setzen (Region „tree“ statt „cell“), Spalten-Drag und Spalten-Dialog → v1.3.52 revertiert.
- 150-ms-Zeichensperre gegen doppelte Tastenverarbeitung (bis v1.3.52): verschluckte echte schnelle Wiederholungen → v1.3.53 Dedupe über `event.time`.
- GUI-Tests nur über `XDG_CONFIG_HOME` isoliert: wirkt unter Windows nicht → Tests überschrieben die echte `state.json` des Nutzers. Seit v1.3.53 `SEPLAYER_CONFIG_DIR`. **Nie Tests gegen das echte Konfig-Verzeichnis laufen lassen.**

## 3c. Letzter bekannt guter Stand

- **v1.3.52** (Tag + Release mit exe/dmg/linux, CI grün). Zurückgehen: `git checkout v1.3.52`.
- Release v1.3.49 hat keine exe (CI-Bug, in v1.3.50 gefixt) — ignorieren.

## 4. Prozess-Regeln (allgemeingültig — funktionieren mit jedem Werkzeug)

1. Kleine, häufige Commits; **main bleibt immer lauffähig** — Unfertiges auf Branch `wip/<thema>`.
2. Vor jedem Commit nur: **`python3 tools/check.py`** (py_compile + AST + Workflow-YAML + Unit-Tests).
3. Patch per grep im File verifizieren (nicht blind vertrauen).
4. Version bumpen in `seplayer/__init__.py`; Commit `vX.Y.Z: …` auf Deutsch; push `main`; `git tag vX.Y.Z && git push origin vX.Y.Z`. **Nie Tags löschen/re-pushen.** Nie neue Repos anlegen.
5. CI baut automatisch bei jedem Push auf `main` und jedem Tag `v*`; prüfen mit den Befehlen in §8.
6. Offene Punkte/Bugs zusätzlich als **GitHub-Issues** tracken (brauchen Schreibzugriff) — in HANDOVER.md nur verlinken.
7. Requirements sind gepinnt (`requirements-qt.txt`, `requirements-build.txt`), Python-Version in `.python-version`.

### Umgebungsnotizen (keine Credentials in öffentlichen Dateien)

- Frühere Bearbeitung lief in einer Linux-Sandbox, die das Arbeitsverzeichnis zwischen Nachrichten löschte und keine mutierenden REST-Aufrufe erlaubte. Falls man wieder in so einer Umgebung arbeitet: vor jedem Schritt `git fetch && git reset --hard origin/main`, Patch + Check + Commit + Push in einem Kommando.
- Seit v1.3.53 wird auch direkt auf dem Windows-PC des Nutzers entwickelt und getestet (Python 3.12).

## 7. Offene Punkte

- [x] **Qt-Oberfläche** nach Entwurf auf Branch `wip/qt`, Funktionsumfang wie tkinter-Version.
- [ ] Echter Test unter macOS und Linux; bisher nur automatisch getestet.
- Nutzer-seitig (Web-UI): Actions-Artefakt-Retention auf 1 Tag stellen (Repo → Settings → Actions → General).
- „Titel aus Dateiname übernehmen" (v1.3.29) ist genau dafür gedacht, die durch den Pre-v1.3.20-Multi-Edit-Bug überschriebenen Titel zu reparieren: alle Tracks markieren → Rechtsklick → „Titel aus Dateiname übernehmen".
- macOS: erster Start nach Download einmalig Rechtsklick→Öffnen (ad-hoc signiert, nicht notarisiert). Linux: Tray braucht AppIndicator.
- Immer dem Nutzer sagen: Version im **Dateinamen UND Fenstertitel** prüfen (z. B. „SePlayer 1.3.53“), nie alte Exe testen.

## 8. CI-/Release-Check (Copy&Paste)

```bash
gh run list --repo thesepix/SePlayer --limit 2 --json databaseId,headBranch,status,conclusion
gh api repos/thesepix/SePlayer/releases/tags/v1.3.53 --jq '"release \(.tag_name): " + ([.assets[].name]|join(", "))'
```
Release-URL-Muster: https://github.com/thesepix/SePlayer/releases/tag/vX.Y.Z
