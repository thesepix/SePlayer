"""SePlayer Qt-Prototyp (PySide6) — Branch wip/qt.

Wiederverwendet aus dem tkinter-SePlayer: seplayer.tags (Tags/Ratings/Cover), seplayer.util,
seplayer.state.config_dir. Eigener Zustand in state_qt.json, damit sich Prototyp und
tkinter-Version nicht gegenseitig verstellen.
"""
from seplayer import __version__ as BASE_VERSION

__version__ = f"{BASE_VERSION}-qt-proto"
