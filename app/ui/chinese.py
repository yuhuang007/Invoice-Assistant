"""Chinese Qt controls and user-facing error summaries."""
import re

from PySide6.QtCore import QLibraryInfo, QLocale, QTranslator


class _ChineseTranslator(QTranslator):
    def translate(self, context, sourceText, disambiguation=None, n=-1):
        labels = {
            "&Look in:": "查找位置：",
            "Look in:": "查找位置：",
            "Files of &type:": "文件类型：",
            "Files of type:": "文件类型：",
            "Show Details...": "显示详情",
            "Hide Details...": "隐藏详情",
        }
        if sourceText in labels and context in ("QFileDialog", "QMessageBox"):
            return labels[sourceText]
        text = super().translate(context, sourceText, disambiguation, n)
        return re.sub(r"\s*[（(]&[A-Za-z0-9][)）]", "", text) if text else text


def install_chinese(app):
    QLocale.setDefault(QLocale("zh_CN"))
    if getattr(app, "_chinese_translator", None) is not None:
        return
    translator = _ChineseTranslator(app)
    folder = QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)
    if translator.load("qtbase_zh_CN", folder):
        app.installTranslator(translator)
        app._chinese_translator = translator
    else:
        raise RuntimeError("找不到简体中文界面文件。")


def error_text(error, fallback):
    text = str(error).strip()
    # Keep app-authored Chinese validation messages; do not expose library diagnostics.
    if isinstance(error, ValueError) and re.search(r"[\u4e00-\u9fff]", text) and not re.search(r"[A-Za-z]", text):
        return text
    if isinstance(error, PermissionError):
        return "无法访问文件。请检查权限，或关闭占用文件的程序后重试。"
    if isinstance(error, FileNotFoundError):
        return "找不到所需文件，请检查文件是否已移动或删除。"
    return fallback
