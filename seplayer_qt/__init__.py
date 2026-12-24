"""SePlayer mit Qt-Oberfläche (PySide6).

Die Logik ohne Oberfläche liegt daneben: seplayer.tags (Tags/Ratings/Cover), seplayer.fileops, seplayer.util,
seplayer.state.config_dir. Eigener Zustand in state_qt.json; beim ersten Start werden Favoriten, Ordner
und Einstellungen aus state.json übernommen (nur gelesen).
"""
from seplayer import __version__ as BASE_VERSION

__version__ = BASE_VERSION

# Testversion des Umbaus: eigener Einstellungsordner neben dem echten (beim ersten Start eine Kopie davon),
# damit die veröffentlichte Version unberührt bleibt. Vor dem Veröffentlichen auf None setzen.
TEST_EDITION = "SePlayer-Umbau"
