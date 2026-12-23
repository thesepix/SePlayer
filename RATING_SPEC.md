# Rating-Spezifikation (SePlayer + SeNMLsync)

Gemeinsame Regel, wie Bewertungen in Audiodateien und in Traktors `collection.nml`
gelesen und geschrieben werden. **SePlayer und SeNMLsync müssen sich beide daran
halten**, sonst laufen die Werte wieder auseinander. Änderungen an dieser Datei
immer in beiden Repositories nachziehen.

Version: 1 (2026-12-14)

## Grundsatz

- Intern gibt es nur **ganze Sterne 0–5**. 0 = unbewertet. Keine halben Sterne.
- Beim **Schreiben** werden immer **alle** Rating-Felder des Formats gesetzt,
  jedes in seiner eigenen Skala. Veraltete Rating-Felder werden entfernt.
- **Alle anderen Tags bleiben unangetastet**, insbesondere Traktors
  `PRIV:TRAKTOR4` (Cue-Points, Beatgrid), Cover, Wiedergabezähler.

## Skalen

| Sterne | 0–255 „WMP“ | 0–255 „Traktor“ | 0–100 |
|---|---|---|---|
| 1 | 1 | 51 | 20 |
| 2 | 64 | 102 | 40 |
| 3 | 128 | 153 | 60 |
| 4 | 196 | 204 | 80 |
| 5 | 255 | 255 | 100 |

### Lesen 0–255 (alle POPM-Frames, `RATING WMP`, NML `RANKING`)

Eine einzige Bereichstabelle, die **beide** 0–255-Skalen richtig erkennt
(nötig, weil Traktor beim Import POPM-Werte roh übernimmt und die NML deshalb
beide Skalen gemischt enthält):

| Rohwert | Sterne |
|---|---|
| 0 | 0 |
| 1–54 | 1 |
| 55–115 | 2 |
| 116–175 | 3 |
| 176–229 | 4 |
| 230–255 | 5 |

Niemals die Skala aus der Größe des Werts raten (POPM 64 ist 2 Sterne, nicht 4).

### Lesen 0–100 (`RATING` Vorbis, `TXXX:RATING MM`)

| Rohwert | Sterne |
|---|---|
| 0 | 0 |
| 1–5 | Wert = Sterne (manche Programme schreiben 1–5) |
| 6–29 | 1 |
| 30–49 | 2 |
| 50–69 | 3 |
| 70–89 | 4 |
| 90–100 | 5 |

## MP3 / WAV / AIFF (ID3)

### Schreiben

| Feld | Skala |
|---|---|
| `POPM` E-Mail `Windows Media Player 9 Series` (Hauptfeld, Industriestandard) | WMP |
| `POPM` E-Mail `traktor@native-instruments.de` | Traktor |

- Alle anderen `POPM`-Frames (`no@email`, `MusicBee`, leere E-Mail, …) und
  `TXXX:RATING MM` werden entfernt.
- Der Wiedergabezähler (`count`) eines vorhandenen POPM-Frames bleibt erhalten
  (höchster vorhandener Zähler wird übernommen).
- 0 Sterne: beide POPM-Frames entfernen (bzw. Rating 0 mit Zähler, falls ein
  Zähler > 0 existiert).
- SePlayer schreibt das Datum der Bewertung zusätzlich nach `TXXX:SEPLAYER_RATED` (Vorbis `SEPLAYER_RATED`,
  `JJJJ-MM-TT`); andere Programme können es ignorieren.
- **ID3-Version erhalten**: Datei hatte v2.3 → als v2.3 speichern
  (`save(v2_version=3)`); v2.4 bleibt v2.4; ohne Tag → v2.3.
  mutagen speichert sonst immer v2.4.

### Lesen – Priorität (erstes vorhandene Feld mit Wert > 0 gewinnt)

1. `POPM` `Windows Media Player 9 Series`
2. `POPM` `traktor@native-instruments.de`
3. `POPM` `no@email` (MediaMonkey)
4. `POPM` `MusicBee`
5. `POPM` mit leerer E-Mail (alte SePlayer-Versionen)
6. alle übrigen `POPM`
7. `TXXX:RATING MM`

## FLAC / OGG (Vorbis-Kommentare)

### Schreiben

| Feld | Skala |
|---|---|
| `RATING` (Hauptfeld) | 0–100 |
| `RATING WMP` (wird von Traktor gelesen/geschrieben) | Traktor |

- `FMPS_RATING` wird entfernt.

### Lesen – Priorität

1. `RATING`
2. `RATING WMP` (0–255-Tabelle). Hinweis: alte SePlayer-Versionen haben hier
   fälschlich 20–100 geschrieben; deshalb nur Fallback.
3. `FMPS_RATING` (Wert mit Dezimalpunkt oder ≤ 1.0 → ×5 gerundet, sonst Sterne)

## M4A / MP4

Vorerst nicht unterstützt (wenige Dateien). Lesen ergibt 0, Schreiben wird übersprungen.

## Traktor `collection.nml`

- Feld: Attribut `RANKING` im `<INFO>`-Element eines `<ENTRY>`.
- Schreiben: Traktor-Skala (51/102/153/204/255). 0 Sterne → `RANKING="0"`.
- Lesen: 0–255-Tabelle oben.
- Die NML wird nur geschrieben, wenn Traktor **nicht** läuft (Traktor
  überschreibt sie beim Beenden).
