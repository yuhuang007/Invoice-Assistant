import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import QEvent, QObject, QPoint, QRect, Qt
from PySide6.QtGui import QColor, QPalette, QPixmap
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox, QPushButton, QToolButton

from app.config import Config
from app.db import Database
from app.theme import apply_theme
from app.ui.main_window import MainWindow


class AppearanceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        db = Database(Path(folder.name) / "app.db")
        self.addCleanup(db.close)
        self.invoice = db.add_invoice()
        self.db = db
        self.addCleanup(apply_theme, self.app)
        apply_theme(self.app)
        self.window = MainWindow(db, Config())
        self.addCleanup(self.window.close)
        self.window.resize(1400, 700)
        self.window.show()
        self.app.processEvents()

    def test_switching_theme_preserves_invoice_selection_and_layout(self):
        switch = self.window.findChild(QToolButton, "appearanceToggle")
        self.assertIsNotNone(switch)
        tab = self.window.invoices_tab
        tab.table.item(0, 0).setCheckState(Qt.Checked)
        old = tab.table.geometry()
        switch.click()
        self.app.processEvents()
        self.assertLess(tab.palette().color(QPalette.Window).lightness(), 80)
        cell = tab.table.visualItemRect(tab.table.item(0, 1))
        sample = cell.topLeft() + QPoint(8, 5)
        self.assertLess(tab.table.viewport().grab().toImage().pixelColor(sample).lightness(), 110)
        self.assertEqual(tab.table.geometry(), old)
        self.assertEqual(tab._checked_ids(), [self.invoice])
        self.assertEqual(self.db.invoice_stats()["total"], 1)
        switch.click()
        self.app.processEvents()
        self.assertGreater(tab.palette().color(QPalette.Window).lightness(), 200)
        self.assertGreater(tab.table.viewport().grab().toImage().pixelColor(sample).lightness(), 155)

    def test_returning_to_unchanged_invoice_page_reuses_rows_and_selection(self):
        tab = self.window.invoices_tab
        checked = tab.table.item(0, 0)
        checked.setCheckState(Qt.Checked)
        self.window.tabs.setCurrentIndex(1)
        self.window.tabs.setCurrentIndex(0)
        self.assertIs(tab.table.item(0, 0), checked)
        self.assertEqual(tab._checked_ids(), [self.invoice])

    def test_returning_to_invoice_page_refreshes_changed_data_and_preserves_checks(self):
        tab = self.window.invoices_tab
        tab.table.item(0, 0).setCheckState(Qt.Checked)
        self.window.tabs.setCurrentIndex(1)
        self.db.add_invoice()
        self.window.tabs.setCurrentIndex(0)
        self.assertEqual(tab.table.rowCount(), 2)
        self.assertEqual(tab._checked_ids(), [self.invoice])

    def test_switching_pages_keeps_checked_people_and_categories_even_after_a_refresh(self):
        person = self.db.add_person("Sample", "01234", "00001234", "A")
        category = self.db.add_category("Sample category")
        for index, tab, expected, add_row in (
            (1, self.window.persons_tab, person, lambda: self.db.add_person("Other", "02", "", "")),
            (2, self.window.categories_tab, category, lambda: self.db.add_category("Other category")),
        ):
            with self.subTest(page=index):
                self.window.tabs.setCurrentIndex(index)
                tab.table.item(0, 0).setCheckState(Qt.Checked)
                self.window.tabs.setCurrentIndex(0)
                self.window.tabs.setCurrentIndex(index)
                self.assertEqual([row["id"] for row in tab._checked()], [expected])
                self.window.tabs.setCurrentIndex(0)
                add_row()
                self.window.tabs.setCurrentIndex(index)
                self.assertEqual(tab.table.rowCount(), 2)
                self.assertEqual([row["id"] for row in tab._checked()], [expected])

    def test_find_shortcut_focuses_the_active_list_search(self):
        for index, field in (
            (0, self.window.invoices_tab.ed_kw),
            (1, self.window.persons_tab.ed_search),
            (2, self.window.categories_tab.ed_search),
        ):
            self.window.tabs.setCurrentIndex(index)
            self.window.tabs.tabBar().setFocus()
            field.setText("sample")
            QTest.keyClick(self.window.tabs.tabBar(), Qt.Key_F, Qt.ControlModifier)
            self.assertTrue(field.hasFocus())
            self.assertEqual(field.selectedText(), "sample")

    def test_count_reflects_checking_and_unchecking_an_invoice(self):
        tab = self.window.invoices_tab
        self.assertTrue(tab.status_lbl.isVisible())
        self.assertIn("1", tab.status_lbl.text())
        tab.table.item(0, 0).setCheckState(Qt.Checked)
        self.app.processEvents()
        self.assertIn("已勾选 1", tab.status_lbl.text())
        tab.table.item(0, 0).setCheckState(Qt.Unchecked)
        self.app.processEvents()
        self.assertIn("已勾选 0", tab.status_lbl.text())

    def test_toolbar_button_release_eases_back_without_changing_hit_area(self):
        tab = self.window.invoices_tab
        button = next(b for b in tab.findChildren(QPushButton) if b.text() == "全选")
        center = button.rect().center()
        geometry = button.geometry()
        clicks = []
        button.clicked.connect(lambda: clicks.append(True))
        QTest.mouseMove(button, center)
        QTest.qWait(180)
        hovered = button.grab().toImage()
        QTest.mousePress(button, Qt.LeftButton, pos=center)
        QTest.qWait(100)
        pressed = button.grab().toImage()
        self.assertNotEqual(hovered, pressed)
        QTest.mouseRelease(button, Qt.LeftButton, pos=center)
        released = button.grab().toImage()
        QTest.qWait(185)
        self.assertNotEqual(released, button.grab().toImage())
        self.assertEqual(button.geometry(), geometry)
        self.assertEqual(clicks, [True])

    def test_theme_switch_does_not_repolish_the_widget_tree(self):
        class StyleChanges(QObject):
            count = 0

            def eventFilter(self, obj, event):
                if event.type() == QEvent.Type.StyleChange:
                    self.count += 1
                return False

        changes = StyleChanges()
        self.app.installEventFilter(changes)
        self.addCleanup(self.app.removeEventFilter, changes)
        sheet = self.app.styleSheet()
        for _ in range(3):
            self.window.appearance_toggle.click()
            self.app.processEvents()
        self.assertEqual(changes.count, 0)
        self.assertEqual(self.app.styleSheet(), sheet)

    def test_distant_pointer_does_not_flash_toolbar_or_navigation(self):
        tab = self.window.invoices_tab
        button = next(b for b in tab.findChildren(QPushButton) if b.property("actionRole") == "primary")
        rail = self.window.tabs.tabBar()
        viewport = tab.table.viewport()
        self.assertGreater(viewport.height(), 300)
        first = QPoint(12, viewport.height() - 25)
        second = QPoint(viewport.width() - 20, viewport.height() - 25)
        for dark in (False, True):
            with self.subTest(dark=dark):
                self.window.appearance_toggle.setChecked(dark)
                QTest.mouseMove(viewport, first)
                QTest.qWait(155)
                left = (button.grab().toImage(), rail.grab().toImage())
                QTest.mouseMove(viewport, second)
                QTest.qWait(155)
                right = (button.grab().toImage(), rail.grab().toImage())
                self.assertEqual(left, right, "moving over records should not relight the chrome")

    def test_top_tabs_reflect_local_pointer_and_keep_native_navigation(self):
        bar = self.window.tabs.tabBar()
        first_tab = bar.tabRect(0)
        for dark in (False, True):
            with self.subTest(dark=dark):
                self.window.appearance_toggle.setChecked(dark)
                QTest.mouseMove(bar, QPoint(first_tab.left() + 10, first_tab.center().y()))
                QTest.qWait(155)
                left = bar.grab(first_tab).toImage()
                QTest.mouseMove(bar, QPoint(first_tab.right() - 10, first_tab.center().y()))
                QTest.qWait(155)
                self.assertNotEqual(left, bar.grab(first_tab).toImage())
                self.assertEqual(bar.tabRect(0), first_tab)
        QTest.mouseClick(bar, Qt.LeftButton, pos=bar.tabRect(1).center())
        self.assertEqual(self.window.tabs.currentIndex(), 1)
        bar.setFocus()
        QTest.keyClick(bar, Qt.Key_Right)
        self.assertEqual(self.window.tabs.currentIndex(), 2)

    def test_mouse_focus_does_not_draw_tab_outline_but_keyboard_focus_does(self):
        bar = self.window.tabs.tabBar()
        bar.setFocus(Qt.TabFocusReason)
        QTest.keyClick(bar, Qt.Key_Right)
        QTest.mouseClick(bar, Qt.LeftButton, pos=bar.tabRect(2).center())
        QTest.mouseMove(self.window.categories_tab.table.viewport(), QPoint(10, 60))
        QTest.qWait(260)
        self.assertEqual(self.window.tabs.currentIndex(), 2)
        mouse = bar.grab().toImage()
        bar.clearFocus()
        self.assertEqual(mouse, bar.grab().toImage())
        bar.setFocus(Qt.TabFocusReason)
        self.assertNotEqual(mouse, bar.grab().toImage())
        QTest.keyClick(bar, Qt.Key_Right)
        self.assertEqual(self.window.tabs.currentIndex(), 3)

    def test_invoice_table_rows_are_not_surrounded_by_saturated_borders(self):
        table = self.window.invoices_tab.table
        cell = table.visualItemRect(table.item(0, 3))
        image = table.viewport().grab().toImage()
        colors = [image.pixelColor(cell.center().x(), cell.top() + y) for y in (0, 1, 2)]
        self.assertTrue(all(max(c.red(), c.green(), c.blue()) - min(c.red(), c.green(), c.blue()) < 42 for c in colors))

    def test_narrow_ledger_reserves_invoice_number_and_right_aligns_amount(self):
        self.db.update_invoice(self.invoice, invoice_no="26442000001234567890", amount=41.5)
        self.window.resize(1024, 660)
        self.window.invoices_tab.refresh()
        self.app.processEvents()
        table = self.window.invoices_tab.table
        number = table.item(0, 6)
        required = table.fontMetrics().horizontalAdvance(number.text()) + 18
        self.assertGreaterEqual(table.columnWidth(6), required)
        amount = table.item(0, 5)
        self.assertEqual(amount.text(), "41.50")
        self.assertTrue(amount.textAlignment() & Qt.AlignRight)

    def test_brand_fits_below_visible_rows_and_hides_when_table_is_full(self):
        with tempfile.TemporaryDirectory() as folder:
            pixmap = QPixmap(128, 128)
            pixmap.fill(QColor("#F02092"))
            self.assertTrue(pixmap.save(str(Path(folder) / "logo.png")))
            with patch.dict("os.environ", {"INVOICE_ASSISTANT_BRAND_ASSETS": folder}):
                branded = MainWindow(self.db, Config())
            self.addCleanup(branded.close)
            branded.resize(1024, 660)
            branded.show()
            self.app.processEvents()
            tab = branded.invoices_tab
            table = tab.table
            for _ in range(4):
                self.db.add_invoice()
            tab.refresh()
            self.app.processEvents()
            self.assertTrue(tab._logo.isVisible())
            last = table.rowViewportPosition(table.rowCount() - 1) + table.rowHeight(table.rowCount() - 1)
            viewport = table.viewport()
            self.assertGreaterEqual(tab._logo.y(), viewport.mapTo(tab, QPoint(0, last)).y())
            self.assertLessEqual(tab._logo.geometry().bottom(), viewport.mapTo(tab, QPoint(0, viewport.height() - 1)).y())
            for _ in range(40):
                self.db.add_invoice()
            tab.refresh()
            self.app.processEvents()
            self.assertFalse(tab._logo.isVisible())
            self.db.delete_invoices([r["id"] for r in self.db.list_invoices()])
            tab.refresh()
            self.app.processEvents()
            self.assertTrue(tab._logo.isVisible())

    def test_local_brand_is_visible_in_window_icon_and_empty_table_in_both_themes(self):
        with tempfile.TemporaryDirectory() as folder:
            pixmap = QPixmap(128, 128)
            pixmap.fill(QColor("#F02092"))
            self.assertTrue(pixmap.save(str(Path(folder) / "logo.png")))
            with patch.dict("os.environ", {"INVOICE_ASSISTANT_BRAND_ASSETS": folder}):
                branded = MainWindow(self.db, Config())
            self.addCleanup(branded.close)
            branded.resize(1400, 700)
            branded.show()
            self.app.processEvents()
            self.assertFalse(branded.windowIcon().isNull())
            table = branded.invoices_tab.table
            viewport = table.viewport()
            y = viewport.height() - 70
            for dark in (False, True):
                with self.subTest(dark=dark):
                    branded.appearance_toggle.setChecked(dark)
                    self.app.processEvents()
                    viewport_rect = QRect(viewport.mapTo(branded, QPoint()), viewport.size())
                    image = branded.grab(viewport_rect).toImage()
                    plain = image.pixelColor(25, y)
                    watermark = image.pixelColor(viewport.width() - 75, y)
                    self.assertGreater(watermark.red() - watermark.green(), plain.red() - plain.green() + 20)
                    row = image.pixelColor(table.visualItemRect(table.item(0, 1)).topLeft() + QPoint(8, 5))
                    self.assertLess(abs(row.red() - row.green()), 35)

    def test_native_confirmation_buttons_keep_mouse_and_keyboard_actions(self):
        self.window.appearance_toggle.click()
        for key, expected in ((Qt.Key_Return, QMessageBox.Ok), (Qt.Key_Escape, QMessageBox.Cancel),
                              (None, QMessageBox.Ok)):
            with self.subTest(key=key):
                dialog = QMessageBox(self.window)
                dialog.setText("确认操作")
                dialog.setStandardButtons(QMessageBox.Ok | QMessageBox.Cancel)
                dialog.setDefaultButton(QMessageBox.Ok)
                dialog.setEscapeButton(QMessageBox.Cancel)
                dialog.show()
                self.app.processEvents()
                if key is None:
                    QTest.mouseClick(dialog.button(expected), Qt.LeftButton)
                else:
                    QTest.keyClick(dialog, key)
                self.assertEqual(dialog.standardButton(dialog.clickedButton()), expected)
                self.assertFalse(dialog.isVisible())
