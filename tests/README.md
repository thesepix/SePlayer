# Tests

Vor jedem Commit reicht: **`python3 tools/check.py`** (Syntax + AST + Workflow-YAML + alle Unit-Tests).

## Unit-Tests (ohne Display)

- `test_util.py` — Dateinamen-Parsing (`title_from_filename`, `apply_filename_pattern`)
- `test_tags.py` — Tag/Rating-Roundtrip auf temporaerer WAV-Datei (mutagen)

- `test_rating_spec.py` — Bewertungen nach RATING_SPEC.md
- `test_gonic.py` — Weiterhören mit gonic gegen einen nachgebauten Server (`fake_gonic.py`), ohne Netz und Display

## Oberfläche

`test_qt.py` — Qt-Oberfläche (Baum, Liste, Fenster, Dialoge, Abgleich mit dem Server) mit echten Klicks, unsichtbar
(`QT_QPA_PLATFORM=offscreen`) unter Windows, macOS und Linux. Jeder Test hat ein eigenes, frisches Konfig-Verzeichnis
(`SEPLAYER_CONFIG_DIR`); die echten Einstellungen des Nutzers werden nie angefasst.
Bibliotheken für Linux: siehe `.github/workflows/qt-tests.yml`.
