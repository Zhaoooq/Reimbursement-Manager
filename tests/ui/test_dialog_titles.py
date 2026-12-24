"""Caption behavior, including the non-client Windows boundary."""
from __future__ import annotations

import ctypes
from ctypes import wintypes

from PySide6.QtCore import QPoint, QTimer, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QInputDialog, QLabel, QMessageBox

from reimbursement_manager.ui.windows.main_window import NewBatchDialog, NewItemDialog, NewMaterialTypeDialog
from reimbursement_manager.ui.workbench import windows_frame
from reimbursement_manager.ui.workbench.dialog_title import DialogTitleBar, install_standard_titles


def _check_native(dialog: QDialog, bar: DialogTitleBar) -> None:
    if QApplication.platformName() != "windows":
        return
    api = windows_frame.user32
    hwnd = wintypes.HWND(dialog.winId())
    origin, rect = wintypes.POINT(), wintypes.RECT()
    assert api.ClientToScreen(hwnd, ctypes.byref(origin))
    assert api.GetWindowRect(hwnd, ctypes.byref(rect))
    assert origin.y == rect.top
    title = ctypes.create_unicode_buffer(128)
    api.GetWindowTextW(hwnd, title, len(title))
    assert title.value == dialog.windowTitle()
    for point, expected in (
        (QPoint(65, 20), windows_frame.HTCAPTION),
        (bar.close_button.geometry().center(), windows_frame.HTCLIENT),
    ):
        x = origin.x + round(point.x() * dialog.devicePixelRatioF())
        y = origin.y + round(point.y() * dialog.devicePixelRatioF())
        coords = ((y & 0xffff) << 16) | (x & 0xffff)
        assert api.SendMessageW(hwnd, windows_frame.WM_NCHITTEST, 0, coords) == expected


def test_forms_have_one_title_and_respect_close_veto() -> None:
    app = QApplication.instance() or QApplication([])

    class Guarded(NewBatchDialog):
        blocked = True

        def reject(self) -> None:
            if not self.blocked:
                super().reject()

    original = app.applicationDisplayName()
    app.setApplicationDisplayName("BaoGo")
    try:
        for dialog in (Guarded(), NewMaterialTypeDialog(), NewItemDialog("示例批次", [])):
            dialog.open()
            app.processEvents()
            bar = dialog.layout().menuBar()
            assert isinstance(bar, DialogTitleBar)
            assert [l for l in dialog.findChildren(QLabel) if l.text() == dialog.windowTitle()] == [bar.title]
            assert bar.geometry().topLeft() == QPoint()
            assert bar.width() == dialog.width()
            _check_native(dialog, bar)
            dialog.resize(dialog.width() + 75, dialog.height() + 42)
            app.processEvents()
            assert bar.width() == dialog.width()
            _check_native(dialog, bar)
            if isinstance(dialog, Guarded):
                dialog.name_input.setFocus()
                dialog.name_input.setText("未保存")
                QTest.mouseClick(bar.close_button, Qt.MouseButton.LeftButton)
                assert dialog.isVisible() and dialog.name_input.text() == "未保存"
                assert dialog.focusWidget() is dialog.name_input
                dialog.blocked = False
            bar.close_button.click()
            assert not dialog.isVisible() and dialog.result() == QDialog.DialogCode.Rejected
            dialog.deleteLater()
    finally:
        app.setApplicationDisplayName(original)


def test_standard_question_and_choice_keep_cancellation_semantics() -> None:
    app = QApplication.instance() or QApplication([])
    if app.platformName() != "windows":
        return
    install_standard_titles(app)
    owner = NewBatchDialog()
    owner.show()
    seen: list[str] = []

    def inspect() -> None:
        modal = app.activeModalWidget()
        try:
            bar = modal.layout().menuBar()
            assert isinstance(bar, DialogTitleBar)
            _check_native(modal, bar)
            assert bar.title.width() >= bar.title.sizeHint().width()
            seen.append(bar.title.text())
            bar.close_button.click()
        finally:
            if modal and modal.isVisible():
                modal.reject()

    try:
        QTimer.singleShot(30, inspect)
        answer = QMessageBox.question(owner, "删除空批次", "确认删除？",
                                      QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                      QMessageBox.StandardButton.No)
        assert answer == QMessageBox.StandardButton.No
        QTimer.singleShot(30, inspect)
        _, accepted = QInputDialog.getItem(owner, "移动到其他批次", "选择批次", ["A", "B"], 0, False)
        assert not accepted
        assert seen == ["删除空批次", "移动到其他批次"]
    finally:
        owner.close()
