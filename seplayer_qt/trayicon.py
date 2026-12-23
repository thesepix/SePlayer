"""Windows 11 versteckt das Tray-Icon jeder neuen Programmdatei hinter dem Pfeil und merkt sich „in der Taskleiste
zeigen“ je Dateipfad. Weil jede SePlayer-Version eine neue Datei ist, zeigt sich der Player dort selbst. Hat der Nutzer
für diese Datei schon entschieden (herausgezogen oder wieder versteckt), bleibt es dabei."""
import os
import sys

KEY = r"Control Panel\NotifyIconSettings"


def show_in_taskbar(exe=None, key=KEY):
    """True: erledigt oder schon entschieden. False: Windows hat das Icon noch nicht eingetragen, später noch einmal."""
    if sys.platform != "win32":
        return True
    import winreg
    exe = os.path.normcase(os.path.abspath(exe or sys.executable))
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as root:
            names = [winreg.EnumKey(root, n) for n in range(winreg.QueryInfoKey(root)[0])]
            for name in names:
                try:
                    with winreg.OpenKey(root, name, 0, winreg.KEY_READ | winreg.KEY_SET_VALUE) as entry:
                        if os.path.normcase(str(winreg.QueryValueEx(entry, "ExecutablePath")[0])) != exe:
                            continue
                        try:
                            winreg.QueryValueEx(entry, "IsPromoted")
                        except FileNotFoundError:
                            winreg.SetValueEx(entry, "IsPromoted", 0, winreg.REG_DWORD, 1)
                        return True
                except OSError:
                    continue
    except OSError:
        return True  # Windows 10 kennt den Schlüssel nicht
    return False
