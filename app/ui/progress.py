"""带进度条的弹窗，用于导入/导出等耗时操作。"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel, QProgressDialog, QVBoxLayout, QWidget


class ProgressDialog(QProgressDialog):
    def __init__(self, title: str, total: int, parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setWindowModality(Qt.WindowModal)
        self.setMinimumDuration(0)
        self.setAutoClose(False)
        self.setAutoReset(False)
        self.setCancelButtonText("取消")
        self.setMinimum(0)
        self.setMaximum(max(total, 1))
        self.setValue(0)
        self._total = total
        self._label = QLabel("准备中…")
        self._label.setWordWrap(True)
        lay = self.layout()
        if lay is not None:
            lay.addWidget(self._label)
        self.setLabelText("")

    def update_progress(self, current: int, total: int | None = None, message: str = ""):
        if total is not None:
            self._total = total
            self.setMaximum(max(total, 1))
        self.setValue(min(current, self.maximum()))
        if message:
            self._label.setText(message)
        pct = int(current * 100 / max(self._total, 1))
        self.setLabelText(f"{current}/{self._total}（{pct}%）")

    def finish(self):
        self.setValue(self.maximum())
        self.close()
