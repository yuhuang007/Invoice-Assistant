import tempfile
import unittest
from pathlib import Path

import cv2
import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtMultimedia import QMediaPlayer
from PySide6.QtGui import QColor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget

from app.ui.startup import present_window


class StartupTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.asset = Path(folder.name) / "startup-original-clean.mp4"
        self.window = QWidget()
        self.window.resize(640, 480)
        self.addCleanup(self.window.close)

    def make_clip(self):
        writer = cv2.VideoWriter(str(self.asset), cv2.VideoWriter_fourcc(*"mp4v"), 20, (64, 48))
        self.assertTrue(writer.isOpened())
        try:
            for offset in range(12):
                frame = np.zeros((48, 64, 3), dtype=np.uint8)
                frame[10:38, 10 + offset:30 + offset] = (65, 160, 230)
                writer.write(frame)
        finally:
            writer.release()

    def settle(self, predicate):
        for _ in range(180):
            if predicate():
                return
            QTest.qWait(10)
        self.fail("Playback state did not settle.")

    def test_missing_animation_opens_immediately_and_corrupt_movie_falls_back(self):
        self.assertIsNone(present_window(self.window, self.asset, animate=True))
        self.assertTrue(self.window.isVisible())
        self.window.hide()
        self.asset.write_bytes(b"not a clip")
        intro = present_window(self.window, self.asset, animate=True)
        self.addCleanup(intro.dismiss, show_main=False)
        self.settle(self.window.isVisible)
        self.assertFalse(intro.isVisible())

    def test_reduced_motion_skips_clip(self):
        self.make_clip()
        self.assertIsNone(present_window(self.window, self.asset, animate=False))
        self.assertTrue(self.window.isVisible())

    def test_startup_blends_pixels_without_making_the_native_window_transparent(self):
        self.window.resize(640, 540)
        self.window.setStyleSheet("background-color: #e6d0bc;")
        self.make_clip()
        intro = present_window(self.window, self.asset, animate=True)
        self.addCleanup(intro.dismiss, show_main=False)
        self.settle(intro.isVisible)

        self.assertFalse(intro.isWindow())
        self.assertEqual(self.window.grab().toImage().pixelColor(4, 4), QColor("black"))
        self.settle(lambda: 0.2 < intro._opacity < 0.6)
        self.assertEqual(self.window.windowOpacity(), 1.0)
        mid = self.window.grab().toImage().pixelColor(4, 4)
        self.assertGreater(mid.red(), 0)
        self.assertLess(mid.red(), 230)
        self.settle(intro.isHidden)
        self.assertEqual(self.window.grab().toImage().pixelColor(4, 4), QColor("#e6d0bc"))

    def test_intro_covers_home_until_the_crossfade(self):
        self.make_clip()
        intro = present_window(self.window, self.asset, animate=True)
        self.assertIsNotNone(intro)
        self.addCleanup(intro.dismiss, show_main=False)
        self.assertFalse(self.window.isVisible())
        self.settle(intro.isVisible)
        self.assertTrue(self.window.isVisible())
        self.assertEqual(intro._opacity, 1)
        frame = intro.grab().toImage()
        corner = frame.pixelColor(0, 0)
        self.assertEqual(corner.alpha(), 255)
        self.assertLessEqual(corner.value(), 5)
        self.assertGreater(max(frame.pixelColor(x, frame.height() // 2).red() for x in range(frame.width())), 180)
        self.settle(lambda: 0.05 < intro._opacity < 0.95)
        self.settle(intro.isHidden)
        self.assertTrue(self.window.isVisible())
        self.settle(lambda: intro._player.source().isEmpty())

    def test_end_of_media_leaves_the_crossfade_in_control(self):
        self.make_clip()
        intro = present_window(self.window, self.asset, animate=True)
        self.addCleanup(intro.dismiss, show_main=False)
        self.settle(lambda: 0.5 < intro._opacity < 0.95)
        opacity = intro._opacity

        intro._status_changed(QMediaPlayer.MediaStatus.EndOfMedia)

        self.assertTrue(intro.isVisible())
        self.assertEqual(intro._opacity, opacity)
        self.settle(intro.isHidden)
        self.settle(lambda: intro._player.source().isEmpty())

    def test_click_or_escape_skips(self):
        self.make_clip()
        for skip in (lambda intro: QTest.mouseClick(intro, Qt.LeftButton),
                     lambda intro: QTest.keyClick(intro, Qt.Key_Escape)):
            self.window.hide()
            intro = present_window(self.window, self.asset, animate=True)
            self.assertIsNotNone(intro)
            self.addCleanup(intro.dismiss, show_main=False)
            self.assertFalse(self.window.isVisible())
            self.settle(intro.isVisible)
            skip(intro)
            self.assertFalse(intro.isVisible())
            self.assertTrue(self.window.isVisible())
            self.assertEqual(self.window.windowOpacity(), 1.0)

    def test_escape_during_crossfade_completes_without_a_second_show(self):
        self.make_clip()
        intro = present_window(self.window, self.asset, animate=True)
        self.addCleanup(intro.dismiss, show_main=False)
        self.settle(lambda: 0 < intro._opacity < 1)
        QTest.keyClick(intro, Qt.Key_Escape)
        self.assertTrue(intro.isHidden())
        self.assertTrue(self.window.isVisible())
        self.assertEqual(self.window.windowOpacity(), 1.0)
