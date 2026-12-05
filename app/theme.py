"""Switch colors without rebuilding native desktop control styles."""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QColor, QPalette, QPen
from PySide6.QtWidgets import QApplication, QProxyStyle, QPushButton, QStyle

from .ui.glass_buttons import GlassButtons


class _DesktopStyle(QProxyStyle):
    def sizeFromContents(self, kind, option, size, widget=None):
        if kind == QStyle.CT_PushButton and isinstance(widget, QPushButton):
            return size + QSize(26, max(10, 27 - size.height()))
        native_size = super().sizeFromContents(kind, option, size, widget)
        if kind == QStyle.CT_HeaderSection and option.orientation == Qt.Horizontal:
            native_size.setHeight(max(28, native_size.height()))
        return native_size

    def drawPrimitive(self, element, option, painter, widget=None):
        if element != QStyle.PE_FrameTabWidget:
            super().drawPrimitive(element, option, painter, widget)
            return
        painter.save()
        painter.fillRect(option.rect, option.palette.window())
        painter.setPen(QPen(option.palette.color(QPalette.Mid)))
        painter.drawLine(option.rect.topLeft(), option.rect.topRight())
        painter.restore()

    def drawControl(self, element, option, painter, widget=None):
        if element != QStyle.CE_HeaderSection or option.orientation != Qt.Horizontal:
            super().drawControl(element, option, painter, widget)
            return
        painter.save()
        painter.fillRect(option.rect, option.palette.alternateBase())
        painter.setPen(QPen(option.palette.color(QPalette.Mid)))
        painter.drawLine(option.rect.bottomLeft(), option.rect.bottomRight())
        painter.restore()


_COLORS = {
    QPalette.Window: ("#F5F5F8", "#1E1E22"),
    QPalette.WindowText: ("#222228", "#F0F0F3"),
    QPalette.Base: ("#FFFFFF", "#242428"),
    QPalette.AlternateBase: ("#F3F3F6", "#2B2B30"),
    QPalette.Text: ("#222228", "#F0F0F3"),
    QPalette.Button: ("#F0F0F4", "#303035"),
    QPalette.ButtonText: ("#24242B", "#F0F0F3"),
    QPalette.Highlight: ("#DCE7FB", "#32476B"),
    QPalette.HighlightedText: ("#182747", "#F5F7FF"),
    QPalette.ToolTipBase: ("#FBFBFC", "#303035"),
    QPalette.ToolTipText: ("#222228", "#F0F0F3"),
    QPalette.PlaceholderText: ("#5E5E69", "#B0B0B9"),
    QPalette.Light: ("#FFFFFF", "#4C4C55"),
    QPalette.Midlight: ("#E9E9EE", "#39393F"),
    QPalette.Mid: ("#D4D4DC", "#38383F"),
    QPalette.Dark: ("#A2A2AE", "#19191D"),
    QPalette.Shadow: ("#686876", "#101013"),
    QPalette.Link: ("#2A57A6", "#A3C3FF"),
}


def _palette(dark: bool) -> QPalette:
    result = QPalette()
    for role, colors in _COLORS.items():
        result.setColor(role, QColor(colors[dark]))
    for role in (QPalette.Text, QPalette.ButtonText, QPalette.WindowText):
        result.setColor(QPalette.Disabled, role, QColor("#95959F" if dark else "#757581"))
    return result


def apply_theme(app: QApplication, dark: bool = False) -> None:
    if not hasattr(app, "_glass_buttons"):
        app.setStyle(_DesktopStyle("Fusion"))
        app._glass_buttons = GlassButtons(app)
        app._appearance_palettes = (_palette(False), _palette(True))
    elif app.property("darkAppearance") == dark:
        return
    app.setProperty("darkAppearance", dark)
    app.setPalette(app._appearance_palettes[dark])
