"""Restrained toolbar materials over native Qt controls."""
from PySide6.QtCore import QEasingCurve, QEvent, QObject, QPointF, QRectF, QSize, Qt, QVariantAnimation
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPalette, QPen
from PySide6.QtWidgets import (
    QPushButton, QStyle, QStyleFactory, QStyleOptionButton, QStyleOptionTab, QTabBar, QWidget,
)


def _dark(palette):
    return palette.color(QPalette.Window).lightness() < 128


def _color(value, alpha=255):
    color = QColor(value)
    color.setAlpha(alpha)
    return color


def keyboard_focus_visible(widget):
    return widget.hasFocus() and bool(widget.window().property("showKeyboardFocus"))


def _glass(painter, bounds, dark, *, raised=False, radius=None):
    radius = radius if radius is not None else (9 if raised else 12)
    path = QPainterPath()
    path.addRoundedRect(bounds, radius, radius)
    if raised:
        painter.setPen(Qt.NoPen)
        painter.setBrush(_color("#000000", 47 if dark else 21))
        painter.drawRoundedRect(bounds.translated(0, 1.5), radius, radius)
    fill = QLinearGradient(bounds.topLeft(), bounds.bottomLeft())
    if raised:
        top, bottom = ("#565961", "#34373E") if dark else ("#FFFFFF", "#E8EDF3")
    else:
        top, bottom = ("#343439", "#2A2A2F") if dark else ("#EDEDF0", "#E6E6EB")
    fill.setColorAt(0, _color(top, 223))
    fill.setColorAt(.53, _color(top, 158))
    fill.setColorAt(1, _color(bottom, 227))
    painter.fillPath(path, fill)
    rim = QLinearGradient(bounds.topLeft(), bounds.bottomLeft())
    rim.setColorAt(0, _color("#FFFFFF", (62 if raised else 33) if dark else 204))
    rim.setColorAt(1, _color("#FFFFFF" if dark else "#303040", 18 if dark else 25))
    painter.setPen(QPen(rim, 1))
    painter.drawPath(path)
    if raised:
        shine = QLinearGradient(bounds.topLeft(), bounds.bottomLeft())
        shine.setColorAt(0, _color("#FFFFFF", 22 if dark else 120))
        shine.setColorAt(.38, _color("#FFFFFF", 0))
        shine.setColorAt(1, _color("#FFFFFF", 0))
        painter.fillPath(path, shine)
    return path


class ToolbarGroup(QWidget):
    def paintEvent(self, event):
        super().paintEvent(event)
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.Antialiasing)
            _glass(painter, QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), _dark(self.palette()), radius=8)


class GlassTabBar(QTabBar):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setDrawBase(False)
        self.setExpanding(False)
        self.setMouseTracking(True)
        self._label_style = QStyleFactory.create("Fusion")
        self._label_style.setParent(self)
        self._selected_tab = -1
        self._slide = self._animation(205)
        self._light = self._animation(110)
        self._light.setEndValue(QPointF())
        self.currentChanged.connect(self._move_lens)

    def _animation(self, duration):
        animation = QVariantAnimation(self)
        animation.setDuration(duration)
        animation.setEasingCurve(QEasingCurve.OutCubic)
        animation.valueChanged.connect(lambda _: self.update())
        return animation

    def _retarget(self, animation, start, end):
        animation.stop()
        animation.setStartValue(start)
        animation.setEndValue(end)
        if self.style().styleHint(QStyle.SH_Widget_Animation_Duration, widget=self) > 0:
            animation.start()
        else:
            animation.setCurrentTime(animation.duration())
            self.update()

    def tabSizeHint(self, index):
        return QSize(self.fontMetrics().horizontalAdvance(self.tabText(index)) + 38, 44)

    def _lens(self, index):
        return QRectF(self.tabRect(index)).adjusted(4, 8, -4, -8)

    def _move_lens(self, index):
        previous, self._selected_tab = self._selected_tab, index
        if previous >= 0 and index >= 0 and self.isVisible():
            start = self._slide.currentValue() if self._slide.state() == QVariantAnimation.Running else (
                self._lens(previous)
            )
            self._retarget(self._slide, start, self._lens(index))

    def mouseMoveEvent(self, event):
        super().mouseMoveEvent(event)
        x = event.position().x()
        target = self._light.endValue()
        if target.y() == 0 or abs(x - target.x()) >= 2:
            start = self._light.currentValue() or QPointF(x, 0)
            if start.y() <= 0:
                start = QPointF(x, 0)
            self._retarget(self._light, start, QPointF(x, 1))

    def leaveEvent(self, event):
        super().leaveEvent(event)
        if (start := self._light.currentValue()) is not None:
            self._retarget(self._light, start, QPointF(start.x(), 0))

    def paintEvent(self, event):
        if self.currentIndex() < 0:
            return super().paintEvent(event)
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.Antialiasing)
            dark = _dark(self.palette())
            rail = QRectF(self.rect()).adjusted(0.5, 4.5, -0.5, -4.5)
            rail_path = _glass(painter, rail, dark)
            light = self._light.currentValue() or QPointF()
            if light.y() > 0:
                self._edge_light(painter, rail, rail_path, light, dark)
            lens = self._slide.currentValue() if self._slide.state() == QVariantAnimation.Running else (
                self._lens(self.currentIndex())
            )
            lens_path = _glass(painter, lens, dark, raised=True)
            if light.y() > 0:
                self._edge_light(painter, lens, lens_path, light, dark)
            for i in range(self.count()):
                if self.isTabVisible(i) and event.region().intersects(self.tabRect(i)):
                    option = QStyleOptionTab()
                    self.initStyleOption(option, i)
                    self._paint_label(painter, option)
        finally:
            painter.end()

    @staticmethod
    def _edge_light(painter, bounds, path, light, dark):
        # Only the top edge catches the moving reflection; the text plane stays still.
        x = light.x()
        reflection = QLinearGradient(x - 67, 0, x + 67, 0)
        reflection.setColorAt(0, _color("#FFFFFF", 0))
        reflection.setColorAt(0.5, _color("#FFFFFF", round(light.y() * (80 if dark else 137))))
        reflection.setColorAt(1, _color("#FFFFFF", 0))
        painter.save()
        painter.setClipPath(path)
        painter.fillRect(QRectF(bounds.left(), bounds.top(), bounds.width(), 2.5), reflection)
        painter.restore()

    def _paint_label(self, painter, option):
        active = bool(option.state & QStyle.State_Selected)
        if active and keyboard_focus_visible(self):
            painter.setPen(QPen(self.palette().color(QPalette.Link), 1, Qt.DotLine))
            painter.setBrush(Qt.NoBrush)
            painter.drawRoundedRect(QRectF(option.rect).adjusted(6, 10, -6, -10), 7, 7)
        palette = option.palette
        ink = palette.color(QPalette.WindowText if active else QPalette.PlaceholderText)
        palette.setColor(QPalette.WindowText, ink)
        palette.setColor(QPalette.ButtonText, ink)
        option.palette = palette
        self._label_style.drawControl(QStyle.CE_TabBarTabLabel, option, painter, self)


class GlassButtons(QObject):
    def __init__(self, app):
        super().__init__(app)
        self._label_style = QStyleFactory.create("Fusion")
        self._label_style.setParent(self)
        app.installEventFilter(self)

    @staticmethod
    def _reaction(button, target):
        if button.style().styleHint(QStyle.SH_Widget_Animation_Duration, widget=button) <= 0:
            return target
        motion = getattr(button, "_glass_reaction", None)
        if motion is None:
            if not target:
                return 0.0
            motion = QVariantAnimation(button)
            motion.setEasingCurve(QEasingCurve.OutCubic)
            motion.setStartValue(0.0)
            motion.setEndValue(0.0)
            motion.valueChanged.connect(lambda _: button.update())
            button._glass_reaction = motion
        if motion.endValue() != target:
            start = motion.currentValue()
            motion.stop()
            motion.setDuration(80 if target > 1 else 145)
            motion.setStartValue(start)
            motion.setEndValue(target)
            motion.start()
        return motion.currentValue()

    def eventFilter(self, obj, event):
        kind = event.type()
        if isinstance(obj, QWidget):
            keyboard = None
            if kind == QEvent.MouseButtonPress:
                keyboard = False
            elif kind == QEvent.KeyPress and event.key() in (
                Qt.Key_Tab, Qt.Key_Backtab, Qt.Key_Left, Qt.Key_Right, Qt.Key_Up, Qt.Key_Down,
                Qt.Key_Space, Qt.Key_Return, Qt.Key_Enter,
            ):
                keyboard = True
            elif kind == QEvent.FocusIn:
                if event.reason() in (Qt.TabFocusReason, Qt.BacktabFocusReason, Qt.ShortcutFocusReason):
                    keyboard = True
                elif event.reason() == Qt.MouseFocusReason:
                    keyboard = False
            if keyboard is not None:
                window = obj.window()
                if bool(window.property("showKeyboardFocus")) != keyboard:
                    window.setProperty("showKeyboardFocus", keyboard)
                    if focused := window.focusWidget():
                        focused.update()
                    obj.update()
        if kind == QEvent.Paint and isinstance(obj, QPushButton) and not obj.isFlat():
            self._paint_button(obj)
            return True
        return False

    def _paint_button(self, button):
        palette = button.palette()
        dark = _dark(palette)
        opts = QStyleOptionButton()
        button.initStyleOption(opts)
        role = button.property("actionRole")
        grouped = button.property("toolbarItem")
        hovered = bool(opts.state & QStyle.State_MouseOver)
        selected = button.isChecked()
        target = (2.0 if button.isDown() else 1.0 if hovered else 0.0) if button.isEnabled() else 0.0
        reaction = self._reaction(button, target) if grouped else target
        hover = min(1.0, reaction)
        press = max(0.0, reaction - 1.0)
        primary = button.isEnabled() and role == "primary" and not selected and (
            not grouped or button.property("toolbarProminent")
        )
        ink = palette.color(QPalette.ButtonText)
        fill = QColor("#303035" if dark else "#FBFBFC")
        edge = _color("#FFFFFF" if dark else "#202034", 29 if dark else 35)
        if primary:
            fill = QColor("#3569C8" if dark else "#235DC4")
            ink = QColor("#FFFFFF")
            edge = _color("#FFFFFF", 35)
        elif button.isEnabled() and role == "danger":
            ink = QColor("#FFA7AC" if dark else "#A32D39")
        if selected:
            fill = QColor("#414149" if dark else "#F9F9FB")
        if not button.isEnabled():
            fill = palette.color(QPalette.Button)
            edge.setAlpha(14)
        elif press:
            fill = fill.darker(round(100 + press * 17))
        elif hover:
            fill = fill.lighter(round(100 + hover * 16)) if dark or primary else fill.darker(round(100 + hover * 4))

        inset = .75 + (.85 * press if grouped else 0)
        bounds = QRectF(button.rect()).adjusted(inset, inset, -inset, -inset)
        if bounds.isEmpty():
            return
        painter = QPainter(button)
        try:
            painter.setRenderHint(QPainter.Antialiasing)
            if primary or selected or hover or not grouped:
                if grouped and not (primary or selected):
                    fill.setAlpha(round(255 * hover))
                    edge.setAlpha(round(edge.alpha() * hover))
                painter.setPen(QPen(edge, 1))
                if grouped and (selected or hover):
                    face = QLinearGradient(bounds.topLeft(), bounds.bottomLeft())
                    polished = fill.lighter(109 if dark else 104)
                    face.setColorAt(0, polished)
                    face.setColorAt(1, fill)
                    painter.setBrush(face)
                else:
                    painter.setBrush(fill)
                painter.drawRoundedRect(bounds, 7, 7)
            focused = keyboard_focus_visible(button)
            if focused or button.isDefault():
                pen = QPen(QColor("#FFFFFF") if primary else palette.color(QPalette.Link), 1)
                if focused:
                    pen.setStyle(Qt.DotLine)
                painter.setPen(pen)
                painter.setBrush(Qt.NoBrush)
                painter.drawRoundedRect(bounds.adjusted(2, 2, -2, -2), 5, 5)
            opts.palette.setColor(QPalette.ButtonText, ink)
            opts.palette.setColor(QPalette.Text, ink)
            opts.rect = button.style().subElementRect(QStyle.SE_PushButtonContents, opts, button)
            if button.property("glassAlignLeft") and opts.icon.isNull():
                painter.setPen(ink)
                painter.drawText(opts.rect, Qt.AlignVCenter | Qt.AlignLeft | Qt.TextShowMnemonic, opts.text)
            else:
                self._label_style.drawControl(QStyle.CE_PushButtonLabel, opts, painter, button)
        finally:
            painter.end()
