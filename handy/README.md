# SePlayer fürs Handy

Kleine Android-App (Kotlin, Compose, Media3) für denselben Musikserver wie SePlayer am PC (gonic, Subsonic-API).
Stand 0.3: Start, Suche, Bibliothek (Ordner, neue Musik, ohne Genre), Genres, DJ (Tags und Mix-Plan), Gemerkt, Albumseite, Künstler, Player, Sterne, Herzen,
Offline-Musik.

- `Server.kt` Aufrufe und Anmeldung (gespeichert werden nur Salt und Token)
- `Lib.kt` der ganze Bestand: bekannte Alben, Sterne, Herzen und was der Server noch erfahren muss
- `Offline.kt` lädt im WLAN gewählte Alben und Neues, das noch zu bewerten ist; räumt fertig Bewertetes weg
- `Player.kt` Wiedergabe im Hintergrund, Gehörtes, Stelle für „Weiterhören“
- `Loudness.kt`, `Meter.kt` alle Titel gleich laut: messen, merken, Lautstärke anpassen; Zwischenspeicher für Gestreamtes
- `Lists.kt` Playlists: je DJ-Tag eine (Gegenstück am PC: `seplayer/djlists.py`), alle übrigen sind Mix-Pläne
- `Genres.kt` Genres zum Antippen (Gegenstück am PC: `seplayer/genres.py`). Sterne und Genres gehen über Playlists
  („Handy Sterne 4“, „Handy Genre Techno, Acid“) zum PC, der sie in die Dateien schreibt (`seplayer/inbox.py`)
- `Round.kt`, `RoundView.kt` „Neu bewerten“: alte Alben noch einmal hören, Stand gemeinsam mit dem PC (`seplayer/rounds.py`)
- `Parts.kt`, `MainActivity.kt`, `DjView.kt` Oberfläche

Regeln: Ein Album spielt nur sich selbst und hört dann auf. Es gibt genau ein „Weiterhören“. Änderungen gelten sofort
und werden nachgereicht, sobald der Server erreichbar ist. Titel werden unverändert übertragen (`format=raw`).

Bauen: JDK 21, Android SDK (Platform 37.2, Build-Tools 37), Gradle 9.9: `gradle assembleRelease`. Zum Unterschreiben zeigt
`SEPLAYER_SIGNING` auf eine Datei mit `file`, `password`, `alias`; sie und der Schlüssel gehören nie ins Repo. Ein Update
lässt sich nur installieren, wenn es mit demselben Schlüssel unterschrieben ist.

Ausprobieren ohne echte Sammlung: `python handy/tools/testserver.py`.
