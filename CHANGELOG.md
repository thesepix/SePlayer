# CHANGELOG — SePlayer

Format: pro Version ein Abschnitt; neueste oben. Release-Regel: Version in `seplayer/__init__.py` bumpen,
Commit `vX.Y.Z: …`, push `main`, dann `git tag vX.Y.Z && git push origin vX.Y.Z` (CI baut + released;
Tags nie löschen/re-pushen). Nie unfertiges auf `main` — WIP auf Branch `wip/<thema>`.

## Unveröffentlicht (Branch `wip/umbau`)
- Albumpunkte: Der Online-Vergleich zählt 10 Punkte (Cover und Tags dafür je 15 statt 20). „Prüfen“ zeigt, wo er noch fehlt.
- „Online vergleichen“ erkennt andere Fassungen an den Titellängen, hakt dann nichts an und fragt auch Discogs.
- „Cover.jpg machen“: „Im Netz suchen“ holt Bilder von MusicBrainz und Discogs zur Auswahl (`coversearch.py`).
- „Fehlende Alben“ zeigt Cover, geladen nur für die sichtbaren Zeilen.
- Leiste unten: Klick auf den Interpreten öffnet seine Künstlerseite, Klick auf den Titel wie bisher das Album.
- Ordnerbaum: Bei sehr tief liegenden Ordnern verlor der Baum mit den Pfeiltasten die Auswahl, Enter tat dann nichts. Behoben.
- Umbenennen eines Titels, der gerade erst startet, scheiterte unter Windows an der eigenen Dateisperre. Behoben.
- Die alte tkinter-Oberfläche samt pygame, Pillow und pystray ist entfernt; letzter Stand mit ihr: v1.4.0.
- Umbenannte Titel und Ordner behalten Playlists, Herzen, Runde und Verlauf (`seplayer/follow.py`); nach dem Einlesen auf dem
  Server werden Playlists und Herzen repariert.
- ListenBrainz: Die Übertragung konnte beim Start abstürzen und lief dann bis zum nächsten Start nicht mehr. Behoben, Wartendes
  geht nach.
- Spalte BPM, änderbar; „BPM halbieren“ und „BPM verdoppeln“ im Kontextmenü. Klicken zum Bearbeiten reagiert schneller.
- Prüfen → „Überflüssige Einträge“: Kontrollliste für doppelte Albumkünstler und uralte Traktor-Felder, mit Rückweg (`tidy.py`).
- Ordner mit lauter Einzeltiteln werden am Inhalt erkannt: Nummern, Dateinamen und Cover sind dort keine Fehler. Ohne
  Titelnummer lässt „Auto-Organize“ die Nummer weg, statt durchzuzählen.
- DJ-Seite: Traktors eigene Listen zeigen und bearbeiten (hinzufügen, entfernen, umordnen, neu anlegen). Geschrieben wird erst,
  wenn Traktor zu ist, mit Sicherung; Änderungen auf beiden Seiten werden zusammengeführt (`traktorlists.py`, `traktorpane.py`).
- Bibliothek: Ein Klick auf einen Künstlerordner zeigt neben dem Baum seine Seite statt einer leeren Liste; Künstler mit einzelnen Titeln
  bekommen den großen Kopf. Albumkopf und Künstlerseite haben gleich große Bilder an derselben Stelle. Der Albumkopf ist immer gleich hoch, Bild und Knöpfe springen beim Durchklicken nicht mehr.
- Kopf über einzelnen Titeln: Der Künstlername steht nur noch einmal da, groß und als Link zur Künstlerseite.
- Deutlich schneller nach dem Start: „Was fehlt“ ist bei großen Sammlungen nach Sekunden statt über einer Minute ausgerechnet und
  bremst die Oberfläche nicht mehr. Auf der Künstlerseite entfällt „Was fehlt mir?“, wenn die Suche eingeschaltet ist.
- Reißt die Verbindung mitten in einer Antwort ab, laufen die Suche nach fehlenden Alben, Cover und Verlauf später weiter, statt bis
  zum nächsten Start stehenzubleiben. Keine Fehlermeldungen mehr im Protokoll beim Beenden.
- „Online nachschlagen“: gefundene Titel stehen oben, der Rest zugeklappt darunter. Platten, auf denen nur das Original eines anderen
  ist und nicht der eigene Remix, stehen getrennt; vor dem Übernehmen steht da, was in die Datei käme. Ohne Antwort: noch einmal fragen.
- Statistik: sagt, wie weit ListenBrainz gerade hinterherhinkt und wie viele Lieder von hier dort noch fehlen.
- Umbenennen: Wörter wie „Year“ oder „Album“ in einem Titel wurden durch das Jahr oder den Albumnamen ersetzt.
- Künstlerseite neu: Bild, Genres, Kurztext und Links von Discogs, Cover auch zu fehlenden Platten, dazu Alben anderer, auf denen er
  dabei ist. Für die 300 liebsten Künstler holt SePlayer das langsam im Hintergrund und merkt es sich (`artistinfo.py`).
- „Fehlende Alben“ sagt, wo gerade gesucht wird; eine geöffnete Künstlerseite kommt sofort dran, Discogs vor MusicBrainz.
- Der Künstler über einem Ordner mit einzelnen Titeln („Läuft gerade“) führt zu seiner Seite.
- Künstlerseite: zeigt unter den Alben, was von ihm fehlt, auch Singles, deren Titel nicht schon da sind. Der
  Künstlername über der Titelliste führt dorthin. „Fehlende Alben“ hat dafür
  den Schalter „Auch Singles“. Künstler, von denen nur Einzeltitel da sind, werden an ihren Singles erkannt.
- Online vergleichen findet mehr: auch ohne „EP“, „LP“ und Klammern im Namen und zuletzt über die Titel. Ist MusicBrainz überlastet,
  versucht es SePlayer länger. Der Genre-Vorschlag sucht ebenso.
- `Cover_Default.jpg` im Musikordner ist das Standardbild: überall gezeigt, wo es liegt, auf Klick in Ordner ohne Bild gelegt.
- „Online nachschlagen“ für einzelne Titel (`songs.py`) und „Groß- und Kleinschreibung“ (`spelling.py`), beide mit Häkchen.

## v1.4.0 — Neue Oberfläche mit Qt, Anbindung an den Musikserver gonic
- **Die veröffentlichte Version ist jetzt die Qt-Oberfläche** (`se_player_qt.py`, `se_player_qt.spec`); der Release-Bau
  für Windows, macOS und Linux baut sie, Dateinamen wie bisher (`SePlayer-vX.Y.Z.exe` usw.). Die tkinter-Version
  bleibt im Code, wird aber nicht mehr gebaut; v1.3.56 (letzter tkinter-Stand) wurde nie veröffentlicht.
- Beim ersten Start übernimmt die neue Oberfläche Favoriten, Ordner und Einstellungen der alten (`state.json` →
  `state_qt.json`).
- Oberfläche: eine obere Zeile statt Titelleiste, Mini-Player, ausblendbare Seitenleiste, Favoriten über dem Baum,
  Pfadzeile mit anklickbaren Ebenen, Sterne in der Player-Leiste, Doppelklick spielt ab, F2/Stillhalten bearbeitet,
  Änderungen auf der Platte erscheinen von selbst. Wiedergabe über QtMultimedia (auch M4A/WMA).
- **Musikserver gonic** (Einstellungen, standardmäßig aus): Weiterhören zwischen PC und Handy, Lieblingsalben (Herz),
  Playlists mit einem Klick, Sterne gehen zum Server; „Alle Sterne zum Server übertragen“ für vorhandene Bewertungen
  (wartet bei Hängern, sucht Titel großer Ordner einzeln). Zugang nur als Salt+Token, nie das Passwort.
- Erster Start auf kleinen Bildschirmen: Fenster höchstens 90 % des Bildschirms und mittig; eine gespeicherte Größe
  von einem größeren Bildschirm wird verkleinert und hereingeschoben.

## v1.3.56 — Goldene Sterne in der Liste, scharfe Darstellung bei Windows-Skalierung
- **Sterne in der Titelliste** sind jetzt gezeichnet: größer, gold, leere Sterne dunkelgrau gefüllt; die
  Zeilenhöhe bleibt. Neu: `seplayer/star_column.py` (`StarTreeview`) — die Spalte bleibt eine normale,
  verschiebbare Textspalte, darüber liegt ein Canvas mit den Sternen der sichtbaren Zeilen, der
  Mausereignisse an die Liste weiterreicht.
- **Scharfe Darstellung:** Der Prozess meldet sich bei Windows als skalierungsfähig an (`seplayer/dpi.py`,
  zur Laufzeit, ohne Manifest). Vorher zeichnete SePlayer z. B. bei 175 % nur mit 96 dpi und Windows zog
  das Bild unscharf hoch. Alle Pixelmaße laufen über `px()`; `state.json` speichert weiter unskaliert.
- **Liste schneller:** `_mark_playing` setzte alle 200 ms die Markierung aller Zeilen neu und erzwang
  damit ein komplettes Neuzeichnen — jetzt nur noch bei Titelwechsel.
- **Bewertung in der Liste löschen:** Klick auf den letzten goldenen Stern setzt 0 Sterne (vorher nur über ✕ oben
  oder Rechtsklick). Ein Doppelklick spielt weiterhin ab und löscht nicht.
- **Ordnerbaum und Tastatur:**
  - ←/→ wechseln nicht mehr den Titel (galt im ganzen Fenster, auch im Suchfeld). Titelwechsel jetzt Strg+←/→,
    auf dem Mac Cmd+←/→. Die Leertaste pausiert nicht mehr, während man ins Suchfeld tippt.
  - Enter im Baum spielt den Ordner und wechselt in die Liste (nur Unterordner: aufklappen). Rücktaste = eine Ebene
    höher, Tab wechselt zwischen Baum und Liste, ← in der Liste führt zurück zum Baum.
  - Klick auf einen übergeordneten Ordner klappt dessen Unterordner ein.
  - Der Bereich ohne Tastatur zeigt seine Auswahl grau statt blau.
  - Immer alphabetisch, ohne Groß-/Kleinschreibung; der zuletzt offene Ordner stand vorher ganz oben.
  - Beim Durchlaufen mit Tasten wird nur der Ordner geladen, bei dem man stehen bleibt; verlassene
    „Alle“-Suchen brechen ab statt im Hintergrund weiterzulaufen.
  - Beim Erststart war der Ordnerbaum nicht sichtbar (Favoriten belegten den ganzen Platz).
- Sternefeld in der Toolbar bleibt rechts, wenn man es dorthin zieht (sprang in die Mitte).
- Eigenschaften-, Einstellungs- und Spalten-Dialog etwas breiter (rechts war Text abgeschnitten).
- Tests: `tests/test_star_column.py` (Klick, Doppelklick, Shift, Ziehen, Kontextmenü, Mausrad, Spalten,
  Theme — jeweils bei 100 % und 175 %), `tests/test_tree_navigation.py`.

## v1.3.55 — ID3v1-Tags bleiben beim Schreiben unangetastet (MP3)
- mutagen lud beim Bearbeiten auch das ID3v1-Tag am Dateiende und übernahm dessen Felder
  (Kommentar, Jahr …) ins ID3v2-Tag, wo sie beim Speichern dauerhaft landeten. Jetzt
  `ID3(path, load_v1=False)`.
- mutagen erzeugte ein vorhandenes ID3v1-Tag beim Speichern aus den v2-Daten neu — dabei ging z. B.
  der v1-Kommentar verloren. Jetzt wird mit `v1=REMOVE` gespeichert und das Original-ID3v1
  (inkl. erweitertem TAG+-Block) Byte für Byte wieder angehängt.
- Gilt für alle MP3-Schreibwege: Bewertung, Tags (Eigenschaften/Inline-Edit/Titel aus Dateiname),
  Cover. Gefunden von der SeNMLsync-Sitzung an Kopien echter Dateien, Logik identisch übernommen.
- Tests: ID3v1 und TAG+ bleiben nach allen Schreibvorgängen byte-identisch, kein v1-Feld im v2-Tag,
  Datei nur mit ID3v1 bekommt v2.3. Gegenprobe: mit mutagen-Standardverhalten schlagen sie fehl.

## v1.3.54 — Bewertungen nach gemeinsamer RATING_SPEC.md (mit SeNMLsync/Traktor)
- **Neue Datei `RATING_SPEC.md`** (identische Kopie im SeNMLsync-Repo): verbindliche Regel für
  Lesen/Schreiben von Ratings in Dateien und Traktors collection.nml.
- **Lesefehler behoben:** Die Skala wurde aus der Größe des Werts geraten — MediaMonkey-POPM 64
  (= 2 Sterne, WMP-Skala) wurde als 4 Sterne gelesen, Traktor-POPM 51 (= 1 Stern) als 3 Sterne.
  Jetzt eine feste 0–255-Bereichstabelle für alle POPM/RATING WMP und eine 0–100-Tabelle für
  RATING/TXXX. Stichprobe auf der echten Sammlung: 61 von 400 Dateien wurden bisher falsch angezeigt.
- **Lese-Priorität:** POPM „Windows Media Player 9 Series“ > traktor@native-instruments.de >
  no@email (MediaMonkey) > MusicBee > leere E-Mail > übrige POPM > TXXX:RATING MM; Vorbis:
  RATING > RATING WMP > FMPS_RATING. Vorher wurde der erste POPM unabhängig von der E-Mail genommen.
- **Schreiben ID3 (MP3/WAV/AIFF):** POPM WMP9 (1/64/128/196/255) + POPM Traktor (51/102/153/204/255).
  Andere POPM und das unbekannte TXXX „RATING MM“ werden entfernt, der höchste Wiedergabezähler bleibt,
  alle anderen Frames (u. a. **PRIV:TRAKTOR4 = Cues/Beatgrid**) bleiben unangetastet.
  Vorher: alle POPM gelöscht (inkl. Traktor + Zähler), POPM mit leerer E-Mail + TXXX geschrieben.
- **ID3-Version bleibt erhalten** (v2.3 bleibt v2.3, ohne Tag → v2.3) — auch beim Schreiben von
  Tags und Cover. mutagen hatte bisher jede Datei auf v2.4 umgeschrieben.
- **Schreiben FLAC/OGG:** RATING (20–100) + RATING WMP in Traktor-Skala (51–255, vorher fälschlich
  20–100); FMPS_RATING wird entfernt. **M4A:** Bewertung vorerst nicht unterstützt (klare Meldung).
- Eigenschaften → „Bewertungsfelder“ zeigt jedes POPM mit E-Mail und Rohwert.
- Nebenbei behoben: `write_cover` schrieb bei WAV einen ID3-Kopf VOR den RIFF-Header (Datei
  potenziell unlesbar) — jetzt ID3 im RIFF-Container; `_save_tag` rief sich selbst auf (Endlosrekursion).
- Tests: `tests/test_rating_spec.py` (Skalen, Priorität, PRIV bleibt, v2.3 bleibt, Zähler, FLAC/OGG/M4A, WAV-RIFF).

## v1.3.53 — Titelleiste, Tray, Resume, Type-Ahead; Tests laufen jetzt auch unter Windows
- **Dunkle Titelleiste (Windows):** Hauptursache für „bleibt grau bis zum Fokuswechsel“: Windows
  zeichnet den Fensterrahmen nach `DwmSetWindowAttribute` nicht selbst neu → jetzt
  `SetWindowPos(SWP_FRAMECHANGED)` + `WM_NCACTIVATE`-Toggle. Außerdem: uxtheme-Ordinal 135 ist
  `SetPreferredAppMode` (2 = ForceDark, 3 = ForceLight) — v1.3.51 rief fälschlich 139
  (`IsDarkModeAllowedForApp`, nur Abfrage) auf. `DarkMode_Explorer` nur noch im Dunkel-Modus (wurde auch
  im Hell-Modus gesetzt). HWND über `GetParent(winfo_id())`. Dialoge (Eigenschaften, Suche, …) bekommen
  dieselbe Titelleiste (`theme.apply_titlebar_window`). `<Map>`-Binding nur noch einmal statt bei jedem Theme-Wechsel.
- **Tray:** Beenden stoppt das Tray-Icon (vorher blieb unter Windows ein Geister-Icon im Infobereich).
- **Resume:** gespeicherte Position am/über dem Track-Ende → Track startet von vorn statt sofort zum
  nächsten Titel zu springen.
- **Type-Ahead:** Doppel-Erkennung über den Zeitstempel des Tastendrucks statt 150-ms-Sperre pro Zeichen —
  schnell getippte gleiche Buchstaben („r, r“ = zum nächsten R-Ordner) gehen nicht mehr verloren.
- **Tests:** GUI-Tests laufen jetzt auch unter Windows/macOS ohne DISPLAY (vorher immer übersprungen).
  Eigenes Konfig-Verzeichnis per `SEPLAYER_CONFIG_DIR` (vorher schrieben GUI-Tests unter Windows in die
  echte `%APPDATA%\SePlayer\state.json`!), frisches Verzeichnis pro Test, kein Tray (`SEPLAYER_NO_TRAY`),
  kein hörbares Audio. Neue Tests für Resume-am-Ende, Tasten-Dedupe, Tray-Stop, echte DWM-Titelleiste.
- Doku aufgeräumt: HANDOVER.md/PROJECT_SUMMARY.md widerspruchsfrei auf aktuellem Stand.
- Tests: 32/32 grün unter Windows (inkl. 27 GUI-Tests).

## v1.3.52 — Revert des Stern-Grafik-Experiments (v1.3.51 hat Bugs eingebaut)
- **Bewertung ist wieder eine normale, verschiebbare Text-Spalte** (wie vor v1.3.51): im Spalten-Dialog
  sichtbar, per Drag verschiebbar, nicht mehr fix an Position 1. Standard-Schrift in der Liste
  (kein 12 pt/rowheight 30 mehr). Spalte mind. 130 px, Text zentriert, Klick-Hitbox über die mit der
  Listen-Schrift **gemessene** Stern-Textbreite (`_stars_from_x`) — Klick setzt wieder exakt die
  angeklickten Sterne (1–5). v1.3.51 hatte die Bewertung als Baumspalte #0 mit Bild gemacht — das hat
  Klick-Setzen (Region „tree“ statt „cell“), Spalten-Verschiebung und den Spalten-Dialog kaputt gemacht.
- Beibehalten aus v1.3.51: Resume-Retry (`_resume_last_retry`) + Startup-Flow-Test; Titelleiste
  runtime-only inkl. `SetWindowTheme("DarkMode_Explorer")` + `SetPreferredAppMode`(139).
- Neue Übergabe-Dokumentation für andere KI: **`PROJECT_SUMMARY.md`** (Ziel, Historie, aktueller Stand,
  offene Punkte, bekannte Bugs, How-to-Weiterentwickeln).
- Tests: 29/29 headless grün.

## v1.3.51
- **Nur die Star-Ratings in der Liste größer — Rest der GUI unverändert:** globale Listen-Schrift
  (12 pt/rowheight 30 aus v1.3.42) zurück auf Standard. Bewertung ist jetzt Baumspalte **#0 mit eigener
  Stern-Grafik** (PIL-Vektorsterne, 6 Bilder 0–5, Gold/Grau, transparent, font-unabhängig). Klick-Hitbox
  an fester Bildbreite (`_stars_from_x`). Sortieren/Spalten-Dialog angepasst.
- **Resume (weiter an derselben Stelle) gefixt:** `_resume_last` läuft jetzt mit Retry
  (`_resume_last_retry`, bis 20×500 ms), falls autoload_last den Ordner erst nach dem ersten Versuch
  lädt. Startup-Flow per Test abgedeckt (autoload 250 ms + resume 700 ms → Track ausgewählt).
- **Titelleiste:** zusätzlich `SetWindowTheme("DarkMode_Explorer")` + `SetPreferredAppMode`(139) zur
  Laufzeit in `theme._apply_titlebar` (Win11 22H2+: dunkler Rahmen auch ohne Manifest-darkMode).
- Tests: 29/29 headless grün (u. a. Stern-Grafiken/#0-Spalte/Hitbox/Zeilen-Bild, Resume-Startup-Flow).

## v1.3.50 (CI-fix)
- Windows-CI: Manifest-Guard als portables Skript `tools/check_manifest.py` (pwsh kann das
  bash-Hereredoc `<<'PY'` nicht — v1.3.49-Windows-Job ist daran gecancelt, Release v1.3.49 hat keine exe).
  Aufruf jetzt: `python tools/check_manifest.py dist/SePlayer.exe`.
- Sonst unverändert zu v1.3.49 (Default-Manifest, runtime Dark-Mode).

## v1.3.49 — HOTFIX: v1.3.44–v1.3.48-exe startet nicht (Win32-Fehler 14001 „side-by-side configuration is incorrect“)
- **Root Cause:** das eigene `app.manifest` (mit `<darkMode>true</darkMode>`), das ab v1.3.44 via
  `manifest=` im spec in die exe eingebettet wurde, macht die SxS-Aktivierungskontext-Erzeugung kaputt —
  die exe startet gar nicht mehr. **Custom Manifest entfernt** (`app.manifest` gelöscht, spec zurück auf
  PyInstaller-Default-Manifest, das bei allen funktionierenden Versionen lief).
- Dunkle Titelleiste läuft jetzt **ausschließlich zur Laufzeit**: uxtheme `AllowDarkModeForApp`(135) /
  `AllowDarkModeForWindow`(133) / `RefreshImmersiveColorPolicyState`(104) + DWM-Attrs 20/19/34/35/36 in
  `theme._apply_titlebar` (dokumentierter Weg ohne Manifest-darkMode auf Win10 2004+/Win11).
- **CI-Regression-Guard:** Windows-Job parst jetzt die RT_MANIFEST-Ressource der exe per pefile+minidom
  (kaputtes Manifest fällt im Build auf, bevor ein Release rausgeht).
- App-Code sonst unverändert.

## v1.3.45 (nur CI/Workflow, kein App-Code)
- **macOS-Build fehlte in manchen Releases:** Bei Tag-Push liefen main- und Tag-Run gleichzeitig und
  kollidierten um den knappen macOS-Runner -> macOS-Job wurde gecancelt, das Release bekam keine `.dmg`
  (z. B. v1.3.41, v1.3.44). Jetzt wird der macOS-Leg bei `push` auf `main` uebersprungen
  (`skip_on_main_push` + Job-`if`); Releases entstehen sowieso nur bei Tags. Tag-Runs bauen jetzt
  zuverlaessig alle 3 Binaries.
- **Release-Cleanup behaelt die neuesten 3 Releases** (statt nur das aktuelle) — alte Releases mit dmg
  verschwinden nicht sofort wieder.
- App-Code unveraendert zu v1.3.44.

## v1.3.45–v1.3.48 (nur CI/Workflow + Doku, kein App-Code)
- **macOS-Build fehlte in manchen Releases (v1.3.41, v1.3.44):** Bei Tag-Push kollidierten main- und Tag-Run
  um den knappen macOS-Runner -> macOS-Job gecancelt -> Release ohne `.dmg`. Fix in build.yml: macOS ist
  eigene Job `build-macos` mit job-level `if` (github-only; matrix-Kontext ist in job-if NICHT erlaubt —
  v1.3.45/v1.3.46 hatten deshalb kaputte Workflows) und läuft NICHT bei push auf main. Tag-Runs bauen
  jetzt zuverlässig exe + dmg + linux.
- **Release-Cleanup behält die neuesten 3 Releases** (statt nur das aktuelle).
- `__version__` nachgezogen auf 1.3.48 (war durch Skriptfehler bei 1.3.45 stehen geblieben).

## v1.3.44
- **Titelleiste in der Windows-exe zuverlässig dunkel — Root Cause Manifest:** PyInstallers Default-Manifest
  hat zwar die supportedOS-GUIDs, aber **kein `<darkMode>true</darkMode>`** — ohne das ignoriert Windows 11
  das DWM-Attribut 20 (USE_IMMERSIVE_DARK_MODE), deshalb blieb die Titelleiste in der exe grau (im Skript
  bzw. nach manuellem Theme-Wechsel ging es teils). Jetzt: eigenes `app.manifest` (darkMode=true +
  supportedOS Win7–11 + longPathAware) wird auf Windows in die exe eingebettet (`manifest=` im spec), UND
  zur Laufzeit `uxtheme` AllowDarkModeForApp(135)/AllowDarkModeForWindow(133)/RefreshImmersiveColorPolicyState(104)
  vor den DWM-Attributen (20/19/34/35/36) in `theme._apply_titlebar`.
- Tests: 28/28 headless grün (Nicht-Windows bleibt No-Op).

## v1.3.43
- **Hellgraue 1-px-Linie unter der Titelleiste entfernt** (Nutzer-Screenshot v1.3.42): das war der
  Windows-Fensterrahmen (DWM **Attribut 34 = DWMWA_BORDER_COLOR**, Win11 22H2+) — wird im Dark Mode jetzt
  auf #2b2b2b gesetzt, im Hell-Modus auf System-Default (0xFFFFFFFF) zurückgesetzt; Caption (35) und Text
  (36) ebenso. Zusätzlich `root.configure(bd=0, highlightthickness=0)` (kein eigener Tk-Rand).
- Tests: 28/28 headless grün (theme.py-Änderung ist auf Nicht-Windows No-Op).

## v1.3.42
- **Titelleiste beim Start zuverlässig dunkel:** DWM-Aufruf wird nur bei HRESULT==S_OK als erfolgreich
  gewertet, sonst Retry (auch wenn `wm_frame()` schon früh einen Wert liefert) + Polling aus `_tick`
  (erste 100 Ticks) + `<Map>`-Binding. Vorher wurde das Flag trotz Fehlschlag gesetzt → Titelleiste
  blieb nach dem Start grau, erst manueller Theme-Wechsel färbte sie. Einmaliges Log in typeahead.log:
  `titlebar applied=...`.
- **Resume landet im zuletzt geöffneten Ordner:** `_resume_last` wechselt NICHT mehr in den Ordner des
  letzten Tracks, wenn ein Ordner geladen ist (last_folder/autoload gewinnt). Track+Position werden nur
  wiederhergestellt, wenn der Track im aktuellen Ordner liegt (sonst nur Ordner laden, wenn autoload aus).
- **Sterne in der Bewertungs-Spalte deutlich größer — Root Cause gefunden:** `theme.apply()` ruft
  `style.theme_use()` auf, das ALLE Style-Änderungen zurücksetzt — das Listen-Style wurde bisher in
  `_build_widgets` (VOR theme.apply) gesetzt und war wirkungslos. Jetzt wird `Tracklist.Treeview`
  (Font 12 pt, rowheight 30 px) in `_restyle_tk` NACH `theme.apply` konfiguriert. Spalte mind. 130 px.
- Tests: 28/28 headless grün (u. a. Resume bleibt im aktuellen Ordner, rowheight/Spaltenbreite, Titelleiste-No-Op).

## v1.3.41
- **Equalizer wieder ausgebaut** (Nutzer: zu groß, zu langsam, frisst Performance) — `seplayer/eq.py`
  entfernt, Canvas + Hooks raus, Tests raus. (In HANDOVER §3b als „versucht und gescheitert" notiert.)
- **Titelleiste hat direkt beim Start die richtige Farbe:** DWM-Aufruf jetzt zusätzlich per
  `<Map>`-Binding + Retry (60×250 ms) und wird bei Hell↔Dunkel-Wechsel aktiv umgeschaltet
  (vorher blieb sie nach dem Start grau, erst der Theme-Wechsel färbte sie — Root Cause: `wm_frame()`
  ist vor dem Mapping leer).
- **Resume beim Start:** letzter Track + Position (Sek.) + Play/Pause-Status + Sortierspalte/-richtung
  werden in `state.json` persistiert (alle ~5 s während Wiedergabe + beim Beenden). Beim Start wird der
  Track im Baum gesucht, ausgewählt, an der Position geladen (pausiert wenn er pausiert war, sonst
  weiterspielen). Abschaltbar: Einstellungen → „Beim Start letzte Wiedergabe wieder aufnehmen".
- Tests: 26/26 headless grün (Resume stellt Track/Auswahl wieder her, Sortierung persistiert, EQ komplett weg).

## v1.3.40
- **Sterne in der Titelliste („Bewertung"-Spalte) größer:** eigene Listen-Schrift (11 pt, Stil
  `Tracklist.Treeview`), Spalte mindestens 110 px breit.
- **Hitbox der Klick-Sterne in der Liste gefixt:** Stern-Textbreite wird gemessen und der Text ist
  zentriert — Klick landet jetzt exakt auf dem angeklickten Stern (auch 4/5, nicht mehr „ins nächste Feld").
  `_stars_from_x` per Test abgedeckt.
- **Kleiner grafischer Equalizer** im Player über dem Fortschrittsbalken (44 px Canvas, 12 Balken):
  `seplayer/eq.py` dekodiert den spielenden Track per ffmpeg (imageio-ffmpeg, bereits gebündelt) zu
  22050 Hz Mono und liefert Goertzel-Band-Magnituden um die aktuelle Position; zeichnen in `_tick`.
  Fehler (z. B. nicht dekodierbares Format) → Nulllinie, nie Absturz. Start bei Play, Stop bei Stop.
- Titelleiste im Dark Mode dunkel: funktioniert seit v1.3.38 (DWM-Retry; Nutzer-Screenshot v1.3.39 bestätigt).
  Auf macOS folgt die Titelleiste dem macOS-Systemmodus (von der App nicht färbbar).
- Tests: 26/26 headless grün (EQ-Goertzel-Bandpeak, EQ dekodiert WAV, Hitbox-Grenzen, Listen-Font/Spaltenbreite).

## v1.3.39
- **Fortschritts-/Seekbalken deutlich größer** (Nutzerwunsch „besser treffen mit der Maus"): Trough 20 px hoch,
  Griff (sliderlength) 22 px, flach, Theme-Troughfarbe; Zeile etwas mehr Padding.
- Test: Höhe/Griff des Balkens geprüft (headless, 21/21 grün).

## v1.3.38
- **Windows-Titelleiste wird im Dark Mode jetzt wirklich dunkel** (Root Cause: `wm_frame()` ist beim
  Theme-Apply noch leer → DWM-Aufruf schlug fehl, Titelleiste blieb hellgrau). Jetzt Retry per `after()`
  bis das HWND da ist, plus DWM-Attribute 20/19 (USE_IMMERSIVE_DARK_MODE) und 35/36 (Caption-/Textfarbe
  #2b2b2b/#e8e8e8 auf Win11). Gilt für exe und Skript; nur Dark Mode.
- **Sternefeld springt nach dem Verschieben nicht mehr zurück:** statt Reihenfolge gibt es jetzt drei
  Zonen — **links / mitte / rechts** (Mitte = Spacer dehnen sich) — per Griff ⋮⋮ dorthin ziehen; Zone wird
  in `state.json` (`toolbar_star_zone`) gespeichert. 🔒 fixiert weiterhin.
- **Sterne deutlicher:** Schrift 16 pt **fett**, aktiv gold `#f5a300`, inaktiv dezentes Grau.
- **Bewertung löschen per ✕:** 6. Kästchen rechts der 5 Sterne („✕“, rot wenn aktiv) setzt **0 Sterne** —
  löscht alle Rating-Felder der Datei (wie „Bewertung entfernen“ im Rechtsklick-Menü).
- Tests: 20/20 headless grün (Zonen-Packing, Drag→Zone persistiert, ✕ löscht Rating in Datei, Linux-No-Op
  für Titelleiste).

## v1.3.37
- **Menüleiste entfernt** (grauer Balken oben): Menüs (Datei/Bearbeiten/Ansicht/Hilfe) hängen am neuen
  **☰-Button** in der Toolbar — die GUI schließt damit sauber an den Kanten ab (MediaMonkey-Look;
  Dark Mode färbt unter Windows zusätzlich die Titelleiste dunkel).
- **Toolbar ein-/ausklappbar**: Pfeil ▴ rechts in der Toolbar ODER **Alt allein drücken**; eingeklappt
  bleibt ein schmaler Strip mit ▾ zur Wiederherstellung. Sichtbarkeit wird in state.json gespeichert.
- **Sternefeld verschiebbar + fixierbar**: Griff „⋮⋮“ links am Bewertungsfeld ziehen → Position in der
  Toolbar ändern (Reihenfolge wird gespeichert); **🔒** daneben fixiert es gegen unbeabsichtigtes Verschieben.
- **Kontextmenü (Rechtsklick auf Titel) alphabetisch sortiert** (Abspielen, Auto-Organize …, Eigenschaften …,
  Im Explorer/Finder öffnen, Konvertieren …, Sternebewertung setzen …, Titel aus Dateiname übernehmen …).
- **Alt-Kombos weiterhin sicher**: echtes Alt+<Taste> wird über Alt_L/R-Press/Release erkannt
  (`_alt_held`) und nicht als Type-Ahead gewertet — unabhängig vom dauerhaft gesetzten 0x8-Bit
  (v1.3.35-Fix bleibt bestehen); Alt losgelassen außerhalb des Fensters wird über Leave/FocusOut resettet.
- Tests: 18/18 headless grün (u. a. keine Menüleiste, Toolbar-Toggle, Alt allein vs. Alt-Kombo,
  Drag bei 🔒 abgelehnt, Menüeinträge sortiert).

## v1.3.36
- **Type-Ahead klappt nicht mehr automatisch auf:** Springen im Baum nur noch Auswahl+Fokus+Scroll,
  Ordner selbst aufklappen (vorher öffnete sich beim Tippen jedes Zwischenziel f → fu → fun …).
- **Horizontale Scrollleisten** für Titelliste UND Ordnerbaum; Listenspalten stretchen nicht mehr
  (`stretch=False`), damit lange Spalten wie „Pfad“ per Scrollbalken komplett lesbar sind.
- **Sterne-Bewertung als immer sichtbares Feld in der Toolbar oben** („Bewertung: ★★★★★“): **1 Klick**
  setzt die Sterne für die Auswahl (ohne Auswahl: spielender/erster Titel), Hover zeigt Vorschau,
  Anzeige spiegelt Auswahl/Playing. Wirkt auf alle markierten Dateien; Tag wird wie bisher in alle
  Rating-Felder geschrieben. Rechtsklick-Menü und Klick-in-die-Bewertungsspalte bleiben erhalten.
- Tests: 12/12 headless grün (u. a. h-Scrollbar vorhanden, Type-Ahead klappt nicht auf, 1-Klick-Sterne
  schreibt Tag + aktualisiert Anzeige).

## v1.3.35
- **Type-Ahead-Fix (Windows, Root Cause aus Nutzer-`typeahead.log`):** Auf dem PC des Nutzers kam JEDER
  Buchstabe mit `state=0x8` (Mod1/Alt) an — das Alt-Bit war in Tk dauerhaft gesetzt (Alt gedrückt,
  außerhalb des Fensters losgelassen) und der alte Filter `state & 0x8` hat deshalb jeden Tastendruck
  als „Strg/Alt" verworfen (`key='t' state=0x8 ignoriert`). Jetzt werden nur noch **Strg (0x4)** und
  **Win (0x40000)** abgefangen; Alt zählt nicht mehr (unsere Menüs haben keine Alt-Accelerators).
  Regressionstest: KeyPress mit `state=0x8` muss springen. „Alle" + Suchfeld funktionierten laut Nutzer
  bereits (Log: `Alle geladen: 248 Titel`, `Textfeld Entry hat Fokus` wird korrekt ignoriert).

## v1.3.34
- **"Alle"-Knoten im Ordnerbaum (MediaMonkey-Vorbild):** jeder Ordner-Knoten hat einen fetten "Alle"-Eintrag
  (rekursiv alle Tracks darunter, Laden im Hintergrund-Thread mit Token gegen Rennaennen, Cap 50.000 Dateien),
  zusätzlich ein globaler "Alle"-Knoten ganz oben (alle Favoriten, sonst letzter Ordner). Platzhalter-Logik
  angepasst (`_placeholder_child`, damit der "Alle"-Knoten nicht als Platzhalter gelöscht wird).
- **Toolbar oben + Statusleiste unten (MediaMonkey-Layout):** Suchfeld rechts oben filtert die aktuelle Liste live
  (Treffer-Anzeige im Rahmen, Esc leert, "Erweitert …" = bisherige Suche Strg+F); Statusleiste zeigt links
  Playing/Auswahl (n von m + Σ Dauer), rechts pos/gesamt. Menü um "Bearbeiten" ergänzt (MM-Reihenfolge).
- **Sortier-Pfeil (▲/▼) im aktiven Spaltenkopf**; spielende Zeile dezenter hinterlegt.
- **Type-Ahead robuster (Windows):** Doppelverarbeitung jetzt per Serial UND per Zeichen+Keysym innerhalb 150 ms
  (Serial ist plattformabhängig pro Binding); Panel-Routing über zuletzt benutztes Panel (`_last_panel`), falls der
  Fokus nicht auf Baum/Liste/Favoriten sitzt; Prefix-Fallback (Puffer "rr" → "r"); Fokus wird beim Auswählen im Baum
  gesetzt; mehr Logging ins typeahead.log. Headless (Xvfb) verifiziert: Klick Funckarma → "r" → RJELEVEN, plus neue
  GUI-Tests für "Alle" (rekursiv) und Live-Filter.

## v1.3.33
- `_on_global_key` komplett in try/except — Fehler landen als Traceback im `typeahead.log` statt als Popup.

## v1.3.32
- Type-Ahead-Diagnose-Log: jede Taste nach `<Config>/SePlayer/typeahead.log` (Windows: `%APPDATA%\SePlayer\typeahead.log`);
  dritte KeyPress-Ebene (Toplevel), keysym-Fallback.

## v1.3.31
- Type-Ahead repariert + headless (Xvfb) getestet: `_ensure_populated` (programmatic `open=True` feuert kein
  `<<TreeviewOpen>>`), Reihenfolge: Kinder des Knotens → Geschwister → alle geladenen Knoten (BFS) → Dateisystem;
  KeyPress doppelt gebunden mit Serial-Dedupe; keine doppelten Kinder in `_populate_node`.

## v1.3.30
- Auto-Organize während Wiedergabe: `free_file(path, new_path)` spielt umbenannten spielenden Track am neuen
  Namen nahtlos weiter; `on_done` in `finally`; klare „Datei nicht gefunden"-Meldung.

## v1.3.29
- Type-Ahead umgebaut (bind_all, fokusabhängig: Baum/Titelliste/Favoriten); Suche (Strg+F, `seplayer/search.py`);
  „Titel aus Dateiname übernehmen" im Kontextmenü (`util.title_from_filename`).

## v1.3.28
- Start-Crash in gepackten Builds behoben: `sys.frozen` → `SDL_VIDEODRIVER=dummy`; Audio-Init fängt alle
  Exceptions; macOS-CI verifiziert ad-hoc-Signatur + signiert DMG; Builds laufen automatisch (kein manuelles Run workflow).

## v1.3.27
- Sterne per Klick in der Bewertungs-Spalte nur bei Einfachauswahl (Mehrfachauswahl nur via Rechtsklick-Menü).

## v1.3.26
- Stale END_EVENT nach Resume verwerfen (sonst Sprung auf nächsten Track); Stille-WAV auf 20 ms.

## v1.3.24–v1.3.25
- `free_file` gehärtet: echte Temp-WAV, Retry bei WinError 32/183, 3× Retry + chmod bei PermissionError.

## v1.3.23
- Drag-Select-Fix (Zeiger über erster Zeile → Zeile 0).

## v1.3.22
- Tray-Icon (pystray): Klick = Play/Pause, Menü prev/next/stop/Fenster/Beenden.

## v1.3.21
- Type-Ahead-Puffer im Rahmen-Titel („Ordner „v“").

## v1.3.20
- Multi-Edit schreibt nur geänderte Felder (`plan_save`) — Titel werden nicht mehr überschrieben.

## v1.3.18–v1.3.19
- Type-Ahead auf Widget-Ebene; WAV-RIFF-INFO-Fallback; Konvertieren (WAV→FLAC/MP3 via gebündeltem ffmpeg).

## v1.3.14–v1.3.17
- CI-Release-Cleanup (bash, `gh api releases?id`); nur neuestes Release bleibt; Artefakt-Retention 3 Tage + continue-on-error.

## v1.3.13
- S-Logo (icon.png/icon_dark.png/icon.ico) als exe-/Fenster-/Tray-Icon; Type-Ahead-FS-Fallback.

## v1.3.12
- Play-Queue unabhängig vom angezeigten Ordner; Loop-Button (aus/alle/einer, persistiert).

## v1.3.9–v1.3.11
- Type-Ahead im Ordnerbaum (v1.3.9 ging durch Sandbox-Wipe verloren, v1.3.11 mit grep-Verify neu eingebracht).

## v1.3.5–v1.3.8
- WAV/AIFF-ID3-Rating; spielende Zeile orange; Strg+A; 1-Klick-Sterne in der Bewertungs-Spalte; CI-Quota-Fix; YAML-Kolonnen-Bug.

## v1.3.0–v1.3.4
- Multi-Select, Enter=Play, Preferences (Theme/Autoload/Volume), Spalten-Menü + Drag-Reorder, Auto-Organize
  (`## - artist - title`), Klick-Seek, Inline-Zell-Edit, globaler Fehler-Popup, Reload nach Rename.

## v1.2.x
- „Im Explorer/Finder öffnen" im Kontextmenü; Cover-Tab in den Eigenschaften.

## v1.1.0
- Favoriten, persistierter Zustand (state.json: Geometrie/Sashes/letzter Ordner/Spalten), konfigurierbare Spalten,
  Eigenschaften-Dialog (Tags/Details/Bewertungsfelder), Multi-Rating-Felder (POPM + TXXX RATING MM; FLAC/OGG RATING,
  RATING WMP, FMPS_RATING).

## v1.0.0–v1.0.2
- Erste Version + CI (exe/dmg/linux); Start-Crash „video system not initialized" gefixt (Display vor Mixer).
