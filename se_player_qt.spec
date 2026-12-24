# -*- mode: python ; coding: utf-8 -*-
# PyInstaller-Spec für SePlayer (Qt-Oberfläche, seit 1.4.0 die veröffentlichte Version):
#   pip install -r requirements-qt.txt -r requirements-build.txt
#   pyinstaller se_player_qt.spec --noconfirm --clean
#   -> Windows dist/SePlayer.exe, macOS dist/SePlayer.app, Linux dist/SePlayer
# Bewusst KEIN eigenes app.manifest (siehe HANDOVER §3b, SxS-Fehler 14001).

import sys

import imageio_ffmpeg

EXCLUDES = [
    "tkinter", "pygame", "pystray", "PIL",
    "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.QtWebEngineQuick",
    "PySide6.Qt3DCore", "PySide6.Qt3DRender", "PySide6.Qt3DExtras", "PySide6.Qt3DInput",
    "PySide6.QtQuick", "PySide6.QtQuick3D", "PySide6.QtQml", "PySide6.QtQuickWidgets",
    "PySide6.QtCharts", "PySide6.QtDataVisualization", "PySide6.QtGraphs",
    "PySide6.QtPdf", "PySide6.QtPdfWidgets", "PySide6.QtSql", "PySide6.QtTest",
    "PySide6.QtDesigner", "PySide6.QtHelp", "PySide6.QtBluetooth", "PySide6.QtPositioning",
    "PySide6.QtLocation", "PySide6.QtSensors", "PySide6.QtSerialPort", "PySide6.QtRemoteObjects",
    "PySide6.QtScxml", "PySide6.QtTextToSpeech", "PySide6.QtSpatialAudio", "PySide6.QtHttpServer",
    "PySide6.QtWebSockets", "PySide6.QtWebChannel", "PySide6.QtOpenGL", "PySide6.QtOpenGLWidgets",
]

ICON = "seplayer/assets/icon.icns" if sys.platform == "darwin" else "seplayer/assets/icon.ico"

a = Analysis(
    ["se_player_qt.py"],
    pathex=[],
    binaries=[(imageio_ffmpeg.get_ffmpeg_exe(), ".")],  # zum Konvertieren
    datas=[("seplayer/assets/icon.png", "seplayer/assets"),
           ("seplayer/assets/icon_dark.png", "seplayer/assets")],
    hiddenimports=["PySide6.QtMultimedia", "imageio_ffmpeg"],
    excludes=EXCLUDES,
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="SePlayer",
    debug=False,
    strip=False,
    upx=False,
    console=False,
    icon=ICON,
)

if sys.platform == "darwin":
    app = BUNDLE(exe, name="SePlayer.app", icon=ICON, bundle_identifier="com.thesepix.seplayer")
