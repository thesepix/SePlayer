"""SePlayer mit Qt-Oberfläche (PySide6).

Gemeinsam mit der tkinter-Version: seplayer.tags (Tags/Ratings/Cover), seplayer.fileops, seplayer.util,
seplayer.state.config_dir. Eigener Zustand in state_qt.json; beim ersten Start werden Favoriten, Ordner
und Einstellungen aus state.json übernommen (nur gelesen).
"""
from seplayer import __version__ as BASE_VERSION

__version__ = f"{BASE_VERSION}-qt"
