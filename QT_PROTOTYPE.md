# SePlayer mit Qt-Oberfläche (Branch `wip/qt`)

Start: `pip install -r requirements-qt.txt`, dann `python se_player_qt.py`.
exe: `pip install -r requirements-build.txt`, dann `pyinstaller se_player_qt.spec --noconfirm` → `dist/SePlayer(.exe)` (seit 1.4.0 auch der Release-Bau).
Tests: `python -m unittest tests.test_qt` (offscreen, eigenes Konfig-Verzeichnis).

Eigener Zustand in `state_qt.json`. Beim ersten Start werden Favoriten, Ordner und Einstellungen aus
`state.json` gelesen; die tkinter-Version bleibt unverändert benutzbar.

## Anders als in der tkinter-Version
- Eine obere Zeile, die unter Windows/macOS zugleich Titelleiste ist; Mini-Player; Seitenleiste ausblendbar.
- Umbau (test2): links nur Start/Suche/Bibliothek/Gemerkt und Playlists; ein Herz für Künstler und Alben (gonic `star`),
  alte Ordner-Favoriten wandern einmalig dorthin, übrige Ordner bleiben als gemerkte Ordner nur in SePlayer.
- Startseite (test12): oben groß, was am Handy zuletzt lief (`ContinueCard`; auf anderen Seiten die schmale `OfferBar`),
  dazu Lieblingskünstler und „Zuletzt hinzugefügt“ (nach Anlegezeit der Ordner, ohne den Ordner für Neues).
- Ist ein Album im Ordner für Neues fertig bewertet und im Schnitt mindestens 4 Sterne gut, bietet eine Leiste (`DoneBar`)
  das Herz an, je Album einmal pro Programmstart. Verschoben wird nichts, „Ordner zeigen“ öffnet nur den Dateimanager.
- Prüfen und Ampel (test13): Regeln in `seplayer/check.py` (Nummern, Dateinamen, Tags, Werbung, Sterne, fremde Dateien,
  Cover.jpg 500×500 bis 100 KB und in jeder Datei eingebettet; fehlende DJ-Tags sind nur ein Hinweis). Leiste über der
  Titelliste (Klick auf einen Hinweis behebt ihn, rechte Maustaste: „Passt so“, gemerkt je Album), Seite „Prüfen“ für die ganze Sammlung (Zwischenspeicher `check_index.sqlite`). Grün/Rot setzt
  nur der Nutzer (Punkt im Baum, Strg+G/Strg+R); gespeichert in `folder_marks.json`, umbenannte oder verschobene Ordner
  werden an den Titellängen wiedererkannt. Cover entstehen in `covermaker.py`, Ersetztes kommt in den Papierkorb.
- Album-Punkte (test18): `check.POINTS` verteilt 100 Punkte auf Cover, Sterne, Tags, Nummern, Dateinamen, Genre, Werbung und
  andere Dateien; Anzeige als Kreis in der Prüfleiste und auf „Prüfen“. Sterne, die vor mehr als
  zwei Jahren vergeben wurden (`SEPLAYER_RATED` in der Datei oder Tag der grünen Markierung), sind nur ein Hinweis und kosten nichts.
- `seplayer/inbox.py`, `seplayer_qt/phoneinbox.py`: Sterne und Genres vom Handy. Die App legt Titel in Playlists wie
  „Handy Sterne 4“ oder „Handy Genre Braindance, Glitch“, SePlayer schreibt sie in die Dateien und leert die Playlists.
- Einzeltitel (test34): Ordner, die kein Album sind (`check.is_loose`: darunter liegen Alben, oder „Intros“ im Pfad; der Nutzer
  kann es je Ordner festlegen, `marks.set_loose`). Eigener Reiter auf „Prüfen“, eigene Punkte (`LOOSE_POINTS`), kein Vergleich mit MusicBrainz.
- Bibliothek (test34): bei einem Album steht der große Albumkopf neben dem Baum (`MainWindow._show_head`), sonst die schmale Zeile.
- DJ und Genre (test35): Ein Klick in diese Spalten öffnet das Menü, F2 bei Genre ebenso (`TrackTable._ask_cell`, `dialogs.fill_genres`).
  `djtags.tidy` schreibt Mix-Nummern zweistellig („Roundup 01“); ältere Schreibweisen gelten beim Lesen als dasselbe.
- Titelnummern (test36) stehen immer zweistellig in der Datei (`tags.tidy_track`, gilt bei jedem Schreiben). Einstellige meldet die
  Prüfung; ein Klick richtet das Album, `seplayer_qt/numbers.py` die ganze Sammlung (nur auf Klick des Nutzers).
- Entf löscht Kommentar, DJ-Tags oder Genre der markierten Titel (`MainWindow._clear_field`). Steht ein DJ-Tag nur im alten
  Kommentar, kommt er vorher ins eigene Feld.
- Abspielleiste: `widgets.SeekBar`, 38 Punkte hohe Trefferfläche. Eine Bewegung beim Spielen (test37) wollte der Nutzer nicht.
- Albumkopf rechts (test41): `seplayer/artistpic.py`, `seplayer_qt/headside.py`. Künstlerbild (Artist.jpg im Künstlerordner, sonst
  Discogs, gemerkt unter `artist_pics`), weitere Alben, Stil laut Discogs (`album_styles.json`, nie in die Dateien).
- „✓ Online verglichen“ (test42): `seplayer/compared.py`, gemerkt in `online_compared.json` oder an der MusicBrainz-Kennung erkannt.
- „Online vergleichen“ (test39): `seplayer/online.py`, `seplayer_qt/onlineview.py`. Erkennt die Ausgabe an Titeln und Längen
  (MusicBrainz, sonst Discogs) und schreibt nur Angehaktes. Felder wie bei Picard (`tags.EXTRA_FIELDS`). In der Datei darf ein
  genaues Datum stehen, im Player zählt das Jahr (`tags._keep_date`).
- `seplayer/rounds.py`, `seplayer_qt/roundview.py`, am Handy `Round.kt`: „Neu bewerten“. Der gemeinsame Stand liegt in
  Playlists wie „Neu bewerten, früher 4“ und „Neu bewertet am 2026-12-23“; die alten Sterne werden nur ausgeblendet.
- `seplayer/genres.py`: Genres zum Antippen, Hauptgenre plus Unterart; dieselbe Liste steht in der App (`Genres.kt`).
- Tray-Icon: Klick = Wiedergabe/Pause; die exe holt es unter Windows 11 selbst aus dem versteckten Bereich (`trayicon.py`).
- Pfadzeile mit anklickbaren Ebenen, Sterne des laufenden Titels in der Player-Leiste.
- Wiedergabe über QtMultimedia statt pygame (auch M4A/WMA).
- Große Ordner laden in Portionen, Konvertieren und Suchen laufen im Hintergrund.
- Systemordner und versteckte Ordner (`$…`, `.…`) erscheinen nicht im Baum.

- Klicken in der Liste wählt nur aus, Doppelklick spielt ab (eigene Erkennung, verträgt leichtes Verrutschen und kurze
  Hänger). Bearbeitet wird mit F2, Rechtsklick oder durch Anklicken und Stillhalten
  (`EDIT_DELAY`, in einer noch nicht markierten Zeile etwas länger: `EDIT_DELAY_NEW`).
- Markieren durch Ziehen ist selbst gemacht (`TrackTable._drag`): geht auch aus der freien Fläche und von einem Stern aus
  und rollt am Rand mit.
- Änderungen auf der Platte erscheinen von selbst (`watch.py`): alle 2 s ein Blick auf die Änderungszeiten, im Hintergrund.
  Bewusst kein `QFileSystemWatcher`, der hält Ordner offen und blockiert unter Windows das Umbenennen im Explorer.
  In „Alle“ fallen nur neue/gelöschte Dateien auf, geänderte Tags erst mit F5.
- Rechtsklick-Menüs sind alphabetisch (Nutzerwunsch), neue Einträge also einfach dazulegen.
- Windows: `WM_NCHITTEST` beantwortet das Fenster selbst (`_hit`). Qt schickt sonst bei dieser Frage schon einen
  Mausklick voraus, jeder echte Klick zählt doppelt. Nur mit echten Klicks sichtbar, nicht mit QTest/PostMessage.
- Windows malt beim Aktivieren/Verschieben seine eigene Titelleiste über die obere Zeile; `MainWindow.nativeEvent`
  fängt diese Malaufträge ab.

## Musikserver gonic: Weiterhören, Lieblingsalben, Playlists (Branch `wip/gonic`)

Einstellungen → „Musikserver gonic“, standardmäßig aus. Logik in `seplayer/gonic.py` (nur Standardbibliothek, ein
Hintergrund-Thread), Anbindung an den Player in `seplayer_qt/gonic_link.py`, Leiste `OfferBar` unter der Liste.

- Zugang in `gonic.json` im Konfig-Verzeichnis: nur Salt+Token, nie das Passwort. Das Paar genügt aber zum Anmelden.
- Meldet bei Pause, Titelwechsel, Sprung, Beenden und alle 30 s höchstens 200 Titel Queue (`savePlayQueue`), nach dem letzten
  Titel ohne `current`: dann gibt es nichts weiterzuhören. Anfragen gehen als POST, damit die Zugangsdaten nicht in Adressen und Protokollen stehen.
- Lesezeichen setzt SePlayer seit test11 keine mehr: Tempus machte aus jedem eine Karte, die nie verschwand. Eigene aus
  früheren Versionen werden einmal gelöscht, fremde nie.
- `Sync.armed`: nach dem Start wird erst gemeldet, wenn kein neuerer Stand eines anderen Geräts wartet oder der Nutzer
  selbst abspielt. Pausiert wird vor dem Melden nachgesehen, ob ein anderes Gerät inzwischen weitergespielt hat.
- Zuordnung nur über den Pfad unterhalb des Musikordners; mehrdeutig oder unbekannt = überspringen. Dateien direkt im
  Musikordner führt `getIndexes` nicht auf.
- Lieblingsalben und Playlists liegen nur am Server (`gonic.Shelf`, Aufrufe im selben Hintergrund-Thread über `Sync.submit`).
  Neu gelesen wird beim Start, beim Zurückkehren ins Fenster (höchstens alle 20 s), bei F5 und nach eigenen Änderungen.
- Ein Album ist für gonic genau ein Ordner mit Titeln: Das Herz schickt die Ordner-ID als `albumId`. Getrennt von den
  Ordner-Favoriten, die nur in SePlayer existieren. Ansicht mit Covern in `seplayer_qt/albums.py`.
- `updatePlaylist` entfernt nach Nummer. Vorher wird neu gelesen: hat sich die Playlist geändert oder zählt der Server
  Einträge mit, deren Datei er nicht mehr findet, wird nicht entfernt, sonst träfe es falsche Titel.
- Herz: auf dem Cover und per Doppelklick darauf (Ordner des Titels im Cover), jeder Ordner per Rechtsklick im Baum.
  Bewusst nicht zusätzlich in der Titelleiste, das war dem Nutzer zu viel.
- Wiedergabe-Knopf auf jedem Cover der Album-Ansicht: spielt/pausiert, die Ansicht bleibt. Doppelklick öffnet das Album.
- Tempus 4.34 (Quellcode gelesen): Lieblingsalben stehen auf der Startseite unter „★ Starred albums“ und werden dort nur
  einmal je App-Start geladen. Nach dem Start zeigt der Mini-Player 5 s lang ein Lesezeichen, das die Warteschlange lädt.
- Playlists mit einem Klick: „Sammeln“ (Knopf oben, Strg+P) zeigt in jeder Zeile Plus/Häkchen für die gewählte Playlist;
  das Plus beim laufenden Titel öffnet alle Playlists mit Häkchen. Häkchen wechseln sofort (`GonicLink.mark`), bis
  alle Änderungen beantwortet sind, dann gilt der Stand vom Server.
- Sterne, nur in eine Richtung (Datei -> Server), denn gonic liest Bewertungen nicht aus den Dateien: Jede neue Bewertung
  geht sofort per `setRating` hinaus (`Sync.rate`). Was nicht ankommt (Server weg, Titel noch nicht eingelesen), steht
  unter `ratings` in `gonic.json` und wird alle 30 s nachgeholt. Vorhandene Sterne überträgt der Knopf in den
  Einstellungen (`gonic.Upload`, eigener Thread); andere Sterne am Server bleiben dabei stehen.
- Noch offen: Sterne vom Handy zurück in die Dateien (eigener Dienst geplant). Nach dem Umbenennen einer Datei führt gonic
  sie als neuen Titel ohne Sterne, dann den Knopf noch einmal benutzen. Titel in einer Playlist umsortieren.

## Offen
- Test durch den Nutzer unter Windows; macOS und Linux bisher nur automatisch getestet, nie von Hand.
- Release-Build (`build.yml`) baut weiterhin die tkinter-Version.
- Seltene Hänger in der CI: Deadlock zwischen Qt-Audio-Thread und GUI-Thread, behoben in `Player._avoid_deadlock`.
  Hängt ein Test, geben die Tests alle Threads aus, unter macOS zusätzlich die vollständigen Aufrufstapel.
- Linux braucht zum Abspielen u. a. `libva2`, `libva-drm2`, `libva-x11-2`, `libpulse0` (Liste in `.github/workflows/qt-tests.yml`).
