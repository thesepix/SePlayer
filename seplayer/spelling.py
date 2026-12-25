"""Groß- und Kleinschreibung in Titeln und Namen angleichen: „nightmares on wax“ wird „Nightmares On Wax“. Wörter, in denen
schon ein Großbuchstabe steht (BBH, AFX, µ-Ziq), bleiben, wie sie sind, ebenso das „of“ in „Boards of Canada“. Ohne Oberfläche, schreibt nichts."""
import re
from collections import Counter

FIELDS = {"title": "Titel", "artist": "Interpret", "album": "Album", "albumartist": "Albumkünstler"}
_SMALL = {"feat", "ft", "vs", "aka"}   # so schreibt man es in Klammern üblicherweise
# kleine Wörter: nur falsch, wenn alles klein geschrieben ist
_LITTLE = set("""a an and as at but by for from in into is it no nor of on or the to with
                 am an auf aus bei das dem den der des die ein eine für im in ins ist mit nach oder und vom von zu zum zur
                 de del di da du des el en et la las le les los un une y""".split())
_WORD = re.compile(r"[^\W\d_]+(?:['’´`][^\W\d_]+)*")


def tidy(text):
    text = str(text or "")
    letters = [c for c in text if c.isalpha()]
    loud = len(_WORD.findall(text)) > 1 and len(letters) > 7 and all(c.isupper() for c in letters if c.lower() != c.upper())
    if loud:  # „EAST HASTINGS“; ein einzelnes „BBH“ ist ein Name
        text = text.lower()
    whole = text == text.lower()

    def word(m):
        w, before = m[0], text[m.start() - 1:m.start()]
        inside = before in tuple("._@") and text[m.start() - 2:m.start() - 1].strip()   # „inorbit.com“
        version = w == "v" and text[m.end():m.end() + 1].isdigit()                      # „v2“
        if before.isdigit() or inside or version or w != w.lower() or m.start() and (w in _SMALL or not whole and w in _LITTLE):
            return w   # auch „3rd“ und „7am“
        return w if w[0] == "µ" else w[0].upper() + w[1:]   # „µ-Ziq“: groß wäre es ein griechisches M
    return _WORD.sub(word, text)


def is_small(text):
    """Durchgehend klein geschrieben?"""
    return any(c.isalpha() for c in str(text or "")) and text == text.lower() != text.upper()


def plan(tracks):
    """[(Titel, Feld, alt, neu)]. Derselbe Name wird überall gleich geschrieben, so wie er am häufigsten schon dasteht."""
    forms = {}
    for t in tracks:
        for key in ("artist", "albumartist"):
            name = str(t.get(key) or "").strip()
            if name and not is_small(name):
                forms.setdefault(name.casefold(), Counter())[tidy(name)] += 1
    out = []
    for t in tracks:
        for key in FIELDS:
            old = str(t.get(key) or "")
            new = tidy(old)
            if key in ("artist", "albumartist") and old.strip().casefold() in forms:
                new = forms[old.strip().casefold()].most_common(1)[0][0]
            if old and new != old:
                out.append((t, key, old, new))
    return out
