"""Kleine Hilfe für Arbeit im Hintergrund."""


def send(signals, name, *args):
    """Meldet ein Ergebnis an die Oberfläche. Beim Beenden ist sie manchmal schon weg, dann hört niemand mehr zu."""
    try:
        getattr(signals, name).emit(*args)
    except RuntimeError:
        pass
