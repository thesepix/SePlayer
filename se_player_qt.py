"""Startpunkt des Qt-Prototyps (PySide6): python se_player_qt.py"""
import sys
import traceback


def main():
    from PySide6.QtWidgets import QApplication, QMessageBox

    app = QApplication(sys.argv)
    app.setApplicationName("SePlayer")
    app.setOrganizationName("SePlayer")

    def excepthook(exc_type, exc, tb):
        text = "".join(traceback.format_exception(exc_type, exc, tb))
        sys.stderr.write(text)
        QMessageBox.critical(None, "SePlayer – Fehler", text[-3000:])

    sys.excepthook = excepthook

    from seplayer_qt.window import MainWindow
    win = MainWindow(app)
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
