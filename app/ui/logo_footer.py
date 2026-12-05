"""右下角 Logo 背景水印：悬浮不占位、半透明虚化、位于控件下层。"""
from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, QPoint, QRect, Qt, QTimer
from PySide6.QtGui import QPainter, QPalette, QPixmap
from PySide6.QtWidgets import (
    QLabel,
    QStyledItemDelegate,
    QTableView,
    QWidget,
)

from ..paths import logo_path

LOGO_SIZE = 430
MARGIN = 16
OPACITY = 0.22


class _OpaqueRows(QStyledItemDelegate):
    def paint(self, painter, option, index):
        role = QPalette.AlternateBase if option.widget.alternatingRowColors() and index.row() % 2 else QPalette.Base
        color = option.palette.color(role)
        painter.fillRect(option.rect, color)
        super().paint(painter, option, index)


class _LogoFilter(QObject):
    def __init__(self, logo: QLabel, pixmap: QPixmap, table: QTableView | None):
        super().__init__(logo)
        self._logo = logo
        self._page = logo.parentWidget()
        self._pixmap = pixmap
        self._table = table
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._reposition)
        self._page.installEventFilter(self)
        if table is not None:
            table.viewport().installEventFilter(self)
            table.verticalScrollBar().valueChanged.connect(self._schedule)
            table.verticalHeader().sectionResized.connect(self._schedule)
            for signal in (table.model().rowsInserted, table.model().rowsRemoved,
                           table.model().modelReset, table.model().layoutChanged):
                signal.connect(self._schedule)

    def eventFilter(self, obj, ev):
        if ev.type() in (QEvent.Resize, QEvent.Show):
            self._schedule()
        return False

    def _schedule(self, *_):
        if not self._timer.isActive():
            self._timer.start(0)

    def _empty_area(self) -> QRect:
        if self._table is None:
            return self._page.rect().adjusted(0, self._page.height() // 2, 0, -32)
        viewport = self._table.viewport()
        area = QRect(viewport.mapTo(self._page, QPoint()), viewport.size())
        last = self._table.model().rowCount() - 1
        if last >= 0:
            end = self._table.rowViewportPosition(last) + self._table.rowHeight(last)
            area.setTop(area.top() + max(0, end))
        return area

    def _reposition(self):
        area = self._empty_area().adjusted(MARGIN, MARGIN, -MARGIN, -MARGIN)
        if area.height() < 110 or area.width() < 160:
            self._logo.hide()
            return
        max_width = min(LOGO_SIZE, area.width() * 49 // 100)
        size = self._pixmap.size().scaled(max_width, area.height(), Qt.KeepAspectRatio)
        if self._logo.pixmap().size() != size:
            scaled = self._pixmap.scaled(size, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            watermark = QPixmap(size)
            watermark.fill(Qt.transparent)
            with QPainter(watermark) as painter:
                painter.setOpacity(OPACITY)
                painter.drawPixmap(0, 0, scaled)
            self._logo.setPixmap(watermark)
        self._logo.setGeometry(area.right() - size.width() + 1, area.bottom() - size.height() + 1,
                               size.width(), size.height())
        self._logo.lower()
        self._logo.show()


def install_logo_overlay(parent: QWidget) -> QLabel:
    """在 parent 右下角放置半透明 logo 背景水印。"""
    lbl = QLabel(parent)
    lbl.hide()
    pix = QPixmap(str(logo_path()))
    if pix.isNull():
        return lbl
    lbl.setAttribute(Qt.WA_TransparentForMouseEvents)
    lbl._filter = _LogoFilter(lbl, pix, parent.findChild(QTableView))
    _make_tables_transparent(parent)
    return lbl


def _make_tables_transparent(parent: QWidget) -> None:
    """空行区域透出水印，有数据的行保留当前主题的底色。"""
    for sv in parent.findChildren(QTableView):
        sv.setAutoFillBackground(False)
        sv.viewport().setAutoFillBackground(False)
        sv.viewport().setAttribute(Qt.WA_OpaquePaintEvent, False)
        if not hasattr(sv, "invoice_tab"):
            sv.setItemDelegate(_OpaqueRows(sv))
