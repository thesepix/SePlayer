"""Unerwartete Fehler festhalten: in „fehler.log“ neben den Einstellungen, und im Fenster zeigen. In der fertigen exe gibt es
kein `sys.stderr`; ohne diese Datei verschwänden Fehler spurlos. Ohne Oberfläche."""
import os
import sys
import threading
import time
import traceback

from . import state as statelib

FILE = "fehler.log"
LIMIT = 500_000   # Bytes, dann beginnt eine neue Datei, die vorige bleibt als „.alt“


def path():
    return os.path.join(statelib.config_dir(), FILE)


def write(text):
    try:
        if os.path.exists(path()) and os.path.getsize(path()) > LIMIT:
            os.replace(path(), path() + ".alt")
        with open(path(), "a", encoding="utf-8") as fh:
            fh.write(f"--- {time.strftime('%Y-%m-%d %H:%M:%S')}\n{text}\n")
    except OSError:
        pass
    if sys.stderr:
        sys.stderr.write(text)


def install(show):
    """`show(Text)` zeigt den Fehler. Jeder nur einmal und nie zwei zugleich: Ein Fehler beim Zeichnen käme sonst endlos.
    Aus Hintergrund-Threads wird nur mitgeschrieben, dort darf kein Fenster aufgehen."""
    seen, showing = set(), []

    def hook(kind, exc, tb):
        text = "".join(traceback.format_exception(kind, exc, tb))
        if text in seen:
            return
        seen.add(text)
        write(text)
        if threading.current_thread() is threading.main_thread() and not showing:
            showing.append(True)
            try:
                show(text)
            finally:
                showing.clear()

    sys.excepthook = hook
    threading.excepthook = lambda args: hook(args.exc_type, args.exc_value, args.exc_traceback)
