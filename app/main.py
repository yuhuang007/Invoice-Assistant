"""发票整理器入口（纯本地离线，无网络请求）。"""
from __future__ import annotations

import sys


def main() -> int:
    from PySide6.QtGui import QIcon
    from PySide6.QtWidgets import QApplication, QMessageBox

    from .config import load_config
    from .db import Database
    from .paths import logo_ico_path, logo_path
    from .theme import apply_theme
    from .ui.main_window import MainWindow
    from .ui.chinese import install_chinese

    app = QApplication(sys.argv)
    install_chinese(app)
    app.setApplicationName("发票整理器")
    apply_theme(app)
    logo = logo_path()
    if not logo.exists():
        logo = logo_ico_path()
    if logo.exists():
        app.setWindowIcon(QIcon(str(logo)))
    cfg = load_config()
    data_dir = cfg.resolved_data_dir()
    try:
        db = Database(data_dir / "app.db")
    except Exception:
        QMessageBox.critical(None, "启动失败", "无法打开本地数据库。请检查数据目录是否可访问。")
        return 1
    win = MainWindow(db, cfg)
    win.show()
    code = app.exec()
    db.close()
    return code


if __name__ == "__main__":
    sys.exit(main())
