#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""SxS-Regression-Guard für die Windows-exe (CI): liest die RT_MANIFEST-Ressource (ID 1)
per pefile und stellt sicher, dass sie valides XML ist. Ein kaputtes eingebettetes Manifest
lässt die exe mit Win32-Fehler 14001 („side-by-side configuration is incorrect“) nicht starten.

Aufruf: python tools/check_manifest.py dist/SePlayer.exe
Exit 0 = OK, 1 = kaputt/fehlend. Braucht: pip install pefile
"""
import sys
import xml.dom.minidom


def main(path):
    import pefile
    pe = pefile.PE(path)
    img = pe.get_memory_mapped_image()
    found = False
    for e in getattr(pe, "DIRECTORY_ENTRY_RESOURCE", None) and pe.DIRECTORY_ENTRY_RESOURCE.entries or []:
        if e.id != 24:  # RT_MANIFEST
            continue
        for e2 in e.directory.entries:
            for e3 in e2.directory.entries:
                d = e3.data.struct
                blob = img[d.OffsetToData:d.OffsetToData + d.Size]
                xml.dom.minidom.parseString(blob)  # wirft bei kaputtem Manifest
                found = True
                print(f"RT_MANIFEST id={e2.id} lang={e3.id}: parst OK, {d.Size} Bytes, "
                      f"darkMode={'darkMode' in blob.decode(errors='replace')}")
    if not found:
        print("FEHLER: kein RT_MANIFEST in der exe!")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "dist/SePlayer.exe"))
