# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller 打包配置：onedir 绿色免安装。"""
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files
from PySide6.QtCore import QLibraryInfo

ROOT = Path(SPECPATH).resolve().parent  # noqa: F821  SPECPATH 由 PyInstaller 注入
QT_TRANSLATIONS = Path(QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath))

a = Analysis(
    [str(ROOT / "run.py")],
    pathex=[str(ROOT)],
    binaries=[],
    datas=[
        (str(QT_TRANSLATIONS / "qtbase_zh_CN.qm"), "PySide6/translations"),
        *collect_data_files("rapidocr_onnxruntime"),  # 离线 OCR 模型与配置
    ],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter", "matplotlib", "PyQt5", "PyQt6"],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="发票整理器",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="发票整理器",
)
