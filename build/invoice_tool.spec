# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller 打包配置：onedir 绿色免安装。"""
import os
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files
from PySide6.QtCore import QLibraryInfo

ROOT = Path(SPECPATH).resolve().parent  # noqa: F821  SPECPATH 由 PyInstaller 注入
QT_TRANSLATIONS = Path(QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath))
brand_dir = os.environ.get("INVOICE_ASSISTANT_BRAND_ASSETS")
brand = tuple(Path(brand_dir) / name for name in ("logo.png", "logo.ico")) if brand_dir else ()
if any(not path.is_file() for path in brand):
    raise SystemExit("INVOICE_ASSISTANT_BRAND_ASSETS must contain logo.png and logo.ico.")
intro = Path(brand_dir) / "startup-original-clean.mp4" if brand_dir else None
with_intro = intro is not None and intro.is_file()

a = Analysis(
    [str(ROOT / "run.py")],
    pathex=[str(ROOT)],
    binaries=[],
    datas=[
        *((str(path), "assets") for path in brand),
        *([(str(intro), "assets")] if with_intro else []),
        (str(QT_TRANSLATIONS / "qtbase_zh_CN.qm"), "PySide6/translations"),
        *collect_data_files("rapidocr_onnxruntime"),  # 离线 OCR 模型与配置
    ],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "tkinter", "matplotlib", "PyQt5", "PyQt6",
        *([] if with_intro else ["app.ui.startup", "PySide6.QtMultimedia", "PySide6.QtMultimediaWidgets"]),
    ],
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
    icon=str(brand[1]) if brand else None,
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
