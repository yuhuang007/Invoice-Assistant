"""右下角 Logo 背景水印：悬浮不占位、半透明虚化、位于控件下层。"""
from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QAbstractScrollArea,
    QGraphicsOpacityEffect,
    QLabel,
    QWidget,
)

from ..paths import logo_path

LOGO_SIZE = 540
MARGIN_RIGHT = 12
MARGIN_BOTTOM = 0  # 贴紧软件最下边界
OPACITY = 0.28  # 半透明，作背景不挡表格


class _LogoFilter(QObject):
    def __init__(self, logo: QLabel):
        super().__init__(logo)
        self._logo = logo

    def eventFilter(self, obj, ev):
        if ev.type() in (QEvent.Resize, QEvent.Show):
            self._reposition(obj)
        return False

    def _reposition(self, parent: QWidget):
        w = self._logo.width()
        h = self._logo.height()
        self._logo.move(
            max(0, parent.width() - w - MARGIN_RIGHT),
            max(0, parent.height() - h - MARGIN_BOTTOM),
        )
        # 置于其它控件之下，表格/按钮覆盖在上面
        self._logo.lower()


def install_logo_overlay(parent: QWidget) -> QLabel:
    """在 parent 右下角放置半透明 logo 背景水印。"""
    lbl = QLabel(parent)
    pix = QPixmap(str(logo_path()))
    if not pix.isNull():
        lbl.setPixmap(
            pix.scaled(LOGO_SIZE, LOGO_SIZE, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        )
    lbl.setFixedSize(LOGO_SIZE, LOGO_SIZE)
    lbl.setAttribute(Qt.WA_TransparentForMouseEvents)
    lbl.setStyleSheet("background: transparent;")
    effect = QGraphicsOpacityEffect(lbl)
    effect.setOpacity(OPACITY)
    lbl.setGraphicsEffect(effect)
    filt = _LogoFilter(lbl)
    lbl._filter = filt
    parent._logo_filter = filt
    parent.installEventFilter(filt)
    lbl.move(
        max(0, parent.width() - LOGO_SIZE - MARGIN_RIGHT),
        max(0, parent.height() - LOGO_SIZE - MARGIN_BOTTOM),
    )
    lbl.show()
    lbl.lower()
    _make_tables_transparent(parent)
    return lbl


def _make_tables_transparent(parent: QWidget) -> None:
    """表格背景透明，空行区域能透出下层 logo 水印；有数据的行仍有白底不被挡住。"""
    for sv in parent.findChildren(QAbstractScrollArea):
        sv.setAutoFillBackground(False)
        if sv.viewport() is not None:
            sv.viewport().setAutoFillBackground(False)
        sv.setStyleSheet(
            "QTableWidget, QTableView { background: transparent; }"
            "QTableWidget::item, QTableView::item { background: #FFFFFF; }"
            "QHeaderView::section { background: #E8EBF0; }"
        )
