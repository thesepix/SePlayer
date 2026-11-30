"""Kleiner grafischer Equalizer (Visualizer) für den spielenden Track.

Dekodiert die Datei per ffmpeg (imageio-ffmpeg ist bereits gebündelt) zu 22050 Hz Mono s16le
und liefert Band-Magnituden (Goertzel) um die aktuelle Position. Läuft in einem Daemon-Thread;
alle Fehler werden geschluckt — ohne Daten zeichnet die GUI einfach eine Nulllinie.
"""
import array
import math
import subprocess
import threading

SR = 22050          # Sample-Rate der Dekodierung (mono)
N_BANDS = 12        # Anzahl EQ-Balken
WINDOW = 2048       # Samples pro Messung
MAX_BYTES = 30_000_000  # ~11 min Audio — Deckel für den Speicher


class EqAnalyzer:
    """Dekodiert einen Track im Hintergrund und liefert Frequenzband-Magnituden."""

    def __init__(self):
        self._proc = None
        self._buf = array.array("h")
        self._lock = threading.Lock()
        self._peak = 1.0
        self.sr = SR

    def start(self, path):
        """Dekodierung von `path` starten (ersetzt laufende)."""
        self.stop()
        try:
            import imageio_ffmpeg
            self._proc = subprocess.Popen(
                [imageio_ffmpeg.get_ffmpeg_exe(), "-loglevel", "error", "-i", path,
                 "-vn", "-ac", "1", "-ar", str(SR), "-f", "s16le", "pipe:1"],
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        except Exception:
            self._proc = None
            return
        with self._lock:
            self._buf = array.array("h")
            self._peak = 1.0

        def work():
            proc = self._proc
            try:
                while proc is not None:
                    chunk = proc.stdout.read(65536)
                    if not chunk:
                        break
                    with self._lock:
                        if len(self._buf) * 2 >= MAX_BYTES:
                            break
                        self._buf.frombytes(chunk[: len(chunk) // 2 * 2])
            except Exception:
                pass

        threading.Thread(target=work, daemon=True).start()

    def stop(self):
        proc, self._proc = self._proc, None
        if proc is not None:
            try:
                proc.kill()
            except Exception:
                pass
        with self._lock:
            self._buf = array.array("h")
            self._peak = 1.0

    def bands(self, position, n_bands=N_BANDS, window=WINDOW):
        """Magnituden 0..1 für `n_bands` logarithmisch verteilte Bänder um `position` (Sekunden)."""
        with self._lock:
            buf = self._buf
            n = len(buf)
        if n < window:
            return [0.0] * n_bands
        center = max(0, int(position * self.sr))
        start = max(0, center - window)
        samples = buf[start:start + window]
        if len(samples) < window:
            samples = buf[max(0, n - window):]
        lo, hi = 40.0, self.sr / 2 * 0.9
        out = []
        for b in range(n_bands):
            f = lo * (hi / lo) ** (b / max(1, n_bands - 1))
            k = max(1, int(round(window * f / self.sr)))
            coeff = 2.0 * math.cos(2.0 * math.pi * k / window)
            s1 = s2 = 0.0
            for x in samples:
                s0 = x + coeff * s1 - s2
                s2 = s1
                s1 = s0
            mag = math.sqrt(max(0.0, s1 * s1 + s2 * s2 - coeff * s1 * s2)) / (window / 2.0)
            out.append(mag)
        with self._lock:
            self._peak = max(self._peak * 0.95, max(out) if out else 1.0)
            peak = self._peak
        return [min(1.0, v / (peak * 0.5 + 1e-9)) for v in out]
