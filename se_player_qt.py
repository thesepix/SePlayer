"""Startpunkt der Qt-Version (PySide6): python se_player_qt.py"""
import os
import shutil
import sys


def use_test_config(name):
    """Testversion: eigener Einstellungsordner neben dem echten, beim ersten Start mit einer Kopie gefüllt."""
    from seplayer import state
    real = state.config_dir()
    own = os.path.join(os.path.dirname(real), name)
    if not os.path.isdir(own):
        os.makedirs(own)
        for f in ("state.json", "state_qt.json", "gonic.json"):
            if os.path.isfile(os.path.join(real, f)):
                shutil.copy2(os.path.join(real, f), os.path.join(own, f))
    os.environ["SEPLAYER_CONFIG_DIR"] = own


def main():
    from PySide6.QtWidgets import QApplication, QMessageBox

    app = QApplication(sys.argv)
    app.setApplicationName("SePlayer")
    app.setOrganizationName("SePlayer")

    from seplayer_qt import TEST_EDITION
    if TEST_EDITION and not os.environ.get("SEPLAYER_CONFIG_DIR"):
        use_test_config(TEST_EDITION)

    from seplayer import errorlog
    errorlog.install(lambda text: QMessageBox.critical(None, "SePlayer – Fehler", text[-3000:]))

    from seplayer_qt.window import MainWindow
    win = MainWindow(app)
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
