"""程序根目录与资源路径解析（兼容 PyInstaller 绿色打包）。"""
from __future__ import annotations

import sys
from pathlib import Path


def app_root() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def default_data_dir() -> Path:
    return app_root() / "data"


def default_template_path() -> Path:
    cands = [app_root() / "assets" / "发票模板.xlsx"]
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        cands.append(Path(meipass) / "assets" / "发票模板.xlsx")
    for c in cands:
        if c.exists():
            return c
    return cands[0]


def default_export_dir() -> Path:
    return app_root() / "导出"


def logo_path() -> Path:
    cands = [app_root() / "assets" / "logo.png"]
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        cands.append(Path(meipass) / "assets" / "logo.png")
    for c in cands:
        if c.exists():
            return c
    return cands[0]


def logo_ico_path() -> Path:
    cands = [app_root() / "assets" / "logo.ico"]
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        cands.append(Path(meipass) / "assets" / "logo.ico")
    for c in cands:
        if c.exists():
            return c
    return cands[0]
