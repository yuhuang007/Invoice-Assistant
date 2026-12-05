"""程序根目录与资源路径解析（兼容 PyInstaller 绿色打包）。"""
from __future__ import annotations

import os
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


def _brand_asset(name: str) -> Path:
    cands = [app_root() / "assets" / name]
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        cands.append(Path(meipass) / "assets" / name)
    elif folder := os.environ.get("INVOICE_ASSISTANT_BRAND_ASSETS"):
        cands.insert(0, Path(folder) / name)
    for c in cands:
        if c.is_file():
            return c
    return cands[0]


def logo_path() -> Path:
    return _brand_asset("logo.png")


def logo_ico_path() -> Path:
    return _brand_asset("logo.ico")


def startup_animation_path() -> Path:
    return _brand_asset("startup-original-clean.mp4")
