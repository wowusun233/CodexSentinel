"""Exercise Qt wheel dispatch through the real settings page, without a user profile."""
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QComboBox, QSpinBox

from design import STYLE, scroll
from ledger import DEFAULT
from pages import Settings


class SettingsWheel(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(['test', '-platform', 'offscreen'])
        cls.app.setStyle('Fusion')
        cls.app.setStyleSheet(STYLE)

    def setUp(self):
        owner = SimpleNamespace(db=SimpleNamespace(cfg=dict(DEFAULT, mode='定时指纹')),
                                bank=SimpleNamespace(models=['a', 'b'], version='demo'),
                                api=lambda: None)
        with patch('pages.autostart', return_value=''), patch('pages.client.find_cli', return_value=''):
            self.form = Settings(owner)
        self.view = scroll(self.form)
        self.view.resize(470, 390)
        self.view.show()
        self.view.activateWindow()
        self.app.processEvents()
        self.bar = self.view.verticalScrollBar()

    def tearDown(self):
        self.view.close()
        self.view.deleteLater()
        self.app.processEvents()

    def center(self, widget):
        self.bar.setValue(widget.mapTo(self.form, widget.rect().center()).y() - 180)
        self.app.processEvents()

    def wheel(self, widget):
        pos = widget.mapTo(self.view, widget.rect().center())
        QTest.wheelEvent(self.view.windowHandle(), pos, QPoint(0, -120))
        self.app.processEvents()

    def test_hover_scrolls_page_over_every_setting(self):
        boxes = self.form.findChildren(QSpinBox) + self.form.findChildren(QComboBox)
        for box in boxes:
            with self.subTest(field=next(name for name, value in vars(self.form).items() if value is box)):
                self.center(box)
                read = box.value if isinstance(box, QSpinBox) else box.currentText
                before, top = read(), self.bar.value()
                self.wheel(box)
                self.assertEqual(read(), before)
                self.assertGreater(self.bar.value(), top)

    def test_click_editor_then_click_label(self):
        box = self.form.limit
        self.center(box)
        QTest.mouseClick(box.lineEdit(), Qt.LeftButton)
        before, top = box.value(), self.bar.value()
        self.wheel(box)
        self.assertEqual(box.value(), before - 1)
        self.assertEqual(self.bar.value(), top)
        QTest.mouseClick(self.form.modehint, Qt.LeftButton)
        self.wheel(box)
        self.assertEqual(box.value(), before - 1)
        self.assertGreater(self.bar.value(), top)

    def test_keyboard_focus_is_not_a_click(self):
        box = self.form.limit
        self.center(box)
        box.setFocus(Qt.TabFocusReason)
        before = box.value()
        self.wheel(box)
        self.assertEqual(box.value(), before)
        QTest.keyClick(box, Qt.Key_Up)
        self.assertEqual(box.value(), before + 1)
        QTest.mouseClick(box.lineEdit(), Qt.LeftButton)
        self.wheel(box)
        self.assertEqual(box.value(), before)
        self.form.start.setFocus()
        box.setFocus()
        self.wheel(box)
        self.assertEqual(box.value(), before)

    def test_editable_model_and_dropdown_respond_after_click(self):
        model = self.form.model
        QTest.mouseClick(model.lineEdit(), Qt.LeftButton)
        self.wheel(model)
        self.assertEqual(model.currentIndex(), 1)
        box = self.form.effort
        self.wheel(box)
        self.assertEqual(box.currentIndex(), 0)
        QTest.mouseClick(box, Qt.LeftButton)
        self.app.processEvents()
        self.assertTrue(box.view().isVisible())
        box.hidePopup()
        self.app.processEvents()
        self.wheel(box)
        self.assertEqual(box.currentIndex(), 1)

    def test_hiding_settings_cancels_wheel_adjustment(self):
        box = self.form.start
        self.center(box)
        QTest.mouseClick(box.lineEdit(), Qt.LeftButton)
        self.view.hide()
        self.view.show()
        self.view.activateWindow()
        box.setFocus()
        self.app.processEvents()
        before, top = box.value(), self.bar.value()
        self.wheel(box)
        self.assertEqual(box.value(), before)
        self.assertGreater(self.bar.value(), top)

    def test_disabled_interval_still_scrolls(self):
        self.form.mode.setCurrentIndex(0)
        box = self.form.interval
        self.assertFalse(box.isEnabled())
        self.center(box)
        before, top = box.currentIndex(), self.bar.value()
        self.wheel(box)
        self.assertEqual(box.currentIndex(), before)
        self.assertGreater(self.bar.value(), top)
