"""Play the intro, then crossfade into the application window."""
from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import QEvent, QEasingCurve, QRect, QSize, Qt, QTimer, QUrl, QVariantAnimation
from PySide6.QtGui import QImage, QPainter
from PySide6.QtMultimedia import QMediaPlayer, QVideoSink
from PySide6.QtWidgets import QApplication, QStyle, QWidget


_CROSSFADE_MS = 520


def _animations_enabled() -> bool:
    if sys.platform == "win32":
        from ctypes import WinDLL, byref
        from ctypes.wintypes import BOOL

        enabled = BOOL()
        if WinDLL("user32").SystemParametersInfoW(0x1042, 0, byref(enabled), 0):
            return bool(enabled.value)
    return QApplication.style().styleHint(QStyle.SH_Widget_Animation_Duration) > 0


class StartupIntro(QWidget):
    def __init__(self, window: QWidget):
        super().__init__(window)
        self.hide()
        self._done = False
        self._revealed = False
        self._opacity = 1.0
        self._window = window
        self._frame = QImage()
        self._fade = QVariantAnimation(self)
        self._fade.setEndValue(1.0)
        self._fade.setEasingCurve(QEasingCurve.Type.InOutSine)
        self._fade.valueChanged.connect(self._blend)
        self._fade.finished.connect(self.dismiss)
        self.setFocusPolicy(Qt.StrongFocus)
        self._player = QMediaPlayer(self)
        self._video = QVideoSink(self)
        self._player.setVideoSink(self._video)
        self._video.videoFrameChanged.connect(self._receive_frame)
        self._player.mediaStatusChanged.connect(self._status_changed)
        self._player.errorOccurred.connect(lambda *_: self.dismiss())
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.dismiss)
        self._release = QTimer(self)
        self._release.setSingleShot(True)
        self._release.timeout.connect(self._release_player)

    def start(self, asset: Path):
        self._timer.start(2200)
        self._player.setSource(QUrl.fromLocalFile(str(asset.resolve())))
        if not self._done:
            self._player.play()

    def _receive_frame(self, frame):
        if self._done or not frame.isValid():
            return
        image = frame.toImage()
        if image.isNull():
            return
        first = self._frame.isNull()
        self._frame = image
        if first:
            self.setGeometry(self._window.rect())
            self._window.installEventFilter(self)
            self.show()
            self._window.show()
            self.raise_()
            self.setFocus()
            self._timer.start(6500)
        if not self._revealed:
            self._maybe_crossfade(frame.startTime())
        self.update()

    def _maybe_crossfade(self, frame_us: int):
        duration = self._player.duration()
        fade_ms = min(_CROSSFADE_MS, duration // 2)
        position = frame_us // 1000 if frame_us >= 0 else self._player.position()
        if not fade_ms or position < duration - fade_ms:
            return

        self._revealed = True
        remaining = max(1, duration - position)
        self._fade.setDuration(remaining)
        self._fade.setStartValue(0.0)
        self._fade.start()

    def _blend(self, progress):
        if self._revealed and not self._done:
            self._opacity = 1 - progress
            self.update()

    def eventFilter(self, watched, event):
        if watched is self._window and event.type() == QEvent.Type.Resize:
            self.setGeometry(self._window.rect())
        return super().eventFilter(watched, event)

    def _status_changed(self, status):
        if status == QMediaPlayer.MediaStatus.InvalidMedia:
            self.dismiss()
        elif status == QMediaPlayer.MediaStatus.EndOfMedia and not self._revealed:
            self.dismiss()

    def dismiss(self, *, show_main: bool = True):
        if self._done:
            if not show_main:
                self._release_player()
            return
        self._done = True
        self._timer.stop()
        self._fade.stop()
        self._window.removeEventFilter(self)
        self.hide()
        if show_main:
            if self._frame.isNull():
                self._window.show()
            # Decoder teardown can block; let the main window paint first.
            self._release.start(100)
        else:
            self._release_player()

    def _release_player(self):
        self._release.stop()
        self._player.stop()
        self._player.setSource(QUrl())

    def closeEvent(self, event):
        self.dismiss()
        super().closeEvent(event)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Escape, Qt.Key_Space, Qt.Key_Return, Qt.Key_Enter):
            self.dismiss()
            event.accept()
        else:
            super().keyPressEvent(event)

    def focusNextPrevChild(self, _next):
        return True

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.dismiss()
            event.accept()
        else:
            super().mousePressEvent(event)

    def paintEvent(self, event):
        with QPainter(self) as painter:
            # Draw black only around the frame so its pixels are blended once.
            size = self._frame.size().scaled(QSize(min(self.width(), 800), min(self.height(), 480)), Qt.KeepAspectRatio)
            bounds = QRect(0, 0, size.width(), size.height())
            bounds.moveCenter(self.rect().center())
            painter.setOpacity(self._opacity)
            painter.save()
            painter.setClipRegion(event.region().subtracted(bounds))
            painter.fillRect(event.rect(), Qt.black)
            painter.restore()
            painter.setRenderHint(QPainter.SmoothPixmapTransform)
            painter.drawImage(bounds, self._frame)


def present_window(window: QWidget, asset: Path, *, animate: bool | None = None) -> StartupIntro | None:
    if animate is None:
        animate = _animations_enabled()
    if not animate or not asset.is_file():
        window.show()
        return None
    intro = StartupIntro(window)
    intro.start(asset)
    return intro
