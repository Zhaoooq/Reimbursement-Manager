from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtCore import QEventLoop, QPoint, QTimer, Qt
from PySide6.QtGui import QColor, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QLabel, QPushButton, QWidget

from reimbursement_manager.domain.payment_merge import MergeGroup
from reimbursement_manager.services.image_merge_service import ImageMergeError, ImageMergeService
from reimbursement_manager.services.payment_screenshot_merge_service import MergeInputs, MergeSource
from reimbursement_manager.ui.windows.payment_merge_dialog import PaymentMergeDialog
from reimbursement_manager.ui.workbench import windows_frame
from reimbursement_manager.ui.workbench.chrome import FontSize


@pytest.fixture
def inputs(tmp_path: Path) -> MergeInputs:
    def source(key: str, color: str, height: int) -> MergeSource:
        path = tmp_path / (key + "_订单或支付原图_一个很长的文件名称_20261218.png")
        image = QImage(120, height, QImage.Format.Format_RGB32)
        image.fill(QColor(color))
        assert image.save(str(path))
        return MergeSource(key, path.name, path)

    return MergeInputs((source("a", "red", 240), source("b", "green", 270)),
                       (source("x", "blue", 220), source("y", "yellow", 180)), ())


def wait_preview(dialog: PaymentMergeDialog) -> QImage:
    loop = QEventLoop()
    dialog.preview.rendered.connect(loop.quit)
    QTimer.singleShot(3500, loop, loop.quit)
    loop.exec()
    image = dialog.preview.image
    assert not image.isNull()
    return image


def test_ordered_stack_preview_zoom_generation_and_undo(inputs: MergeInputs, tmp_path: Path) -> None:
    app = QApplication.instance() or QApplication([])
    dialog = PaymentMergeDialog(inputs)
    dialog.show()
    try:
        app.processEvents()
        assert dialog.tabs.isHidden()
        assert dialog.generate_button.text() == "生成 1 张凭证"
        assert dialog.cards["a"].toolTip() == inputs.orders[0].filename
        assert not dialog.cards["a"]._can_drop(dialog.cards["x"])
        assert dialog.cards["a"]._can_drop(dialog.cards["b"])
        down = next(b for b in dialog.cards["a"].findChildren(QPushButton) if b.toolTip() == "下移")
        down.click()
        image = wait_preview(dialog)
        assert dialog.selected_groups() == [MergeGroup(("b", "a"), ("x", "y"))]
        assert image.pixelColor(5, 2) == QColor("green")
        assert image.pixelColor(5, 275) == QColor("red")
        assert image.pixelColor(125, 221) == QColor("yellow")
        path = ImageMergeService().merge_columns(
            [s.path for s in reversed(inputs.orders)], [s.path for s in inputs.payments], tmp_path / "out.png"
        )
        generated = QImage(str(path)).convertToFormat(image.format())
        assert generated == image
        view = dialog.preview
        assert view.verticalScrollBar().maximum() > view.verticalScrollBar().minimum()
        QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, pos=view.viewport().rect().center())
        assert view.zoom > 1
        dialog.plus.click()
        assert dialog.percent.text() == "200%"
        dialog.minus.click()
        assert dialog.percent.text() == "180%"
        dialog.fit.click()
        app.processEvents()
        assert view.verticalScrollBar().maximum() == view.verticalScrollBar().minimum()
        dialog.undo_button.click()
        assert dialog.selected_groups() == [inputs.combined_group()]
        assert not dialog.undo_button.isEnabled()
    finally:
        dialog.close()


def test_unmatched_uploads_can_be_located_and_repaired(inputs: MergeInputs) -> None:
    app = QApplication.instance() or QApplication([])
    partial_inputs = MergeInputs(inputs.orders, inputs.payments[:1], ())
    dialog = PaymentMergeDialog(partial_inputs)
    dialog.show()
    try:
        dialog.pair_button.click()
        app.processEvents()
        assert not dialog.tabs.isHidden() and not dialog.generate_button.isEnabled()
        assert dialog.selected_groups() == [MergeGroup(("a",), ("x",)), MergeGroup(("b",), ())]
        assert "缺支付图" in dialog.problem.text()
        dialog.problem.click()
        assert dialog.draft.index == 1
        partial = wait_preview(dialog)
        assert partial.pixelColor(5, 2) == QColor("green")
        with pytest.raises(ImageMergeError):
            ImageMergeService.render_columns([inputs.orders[1].path], [])
        dialog.accept()
        assert dialog.isVisible()
        dialog.move("b", 0)
        assert dialog.draft.current == partial_inputs.combined_group()
        assert not dialog.generate_button.isEnabled()
        dialog.problem.click()
        dialog.remove_empty()
        assert dialog.tabs.isHidden() and dialog.generate_button.isEnabled()
        dialog.add_button.click()
        assert not dialog.generate_button.isEnabled()
        dialog.undo()
        assert dialog.selected_groups() == [partial_inputs.combined_group()]
        dialog.cancel_button.click()
        assert dialog.result() == QDialog.DialogCode.Rejected
    finally:
        dialog.close()


def test_uploaded_order_wins_pairing_and_late_result_cannot_replace_new_group(inputs: MergeInputs) -> None:
    app = QApplication.instance() or QApplication([])
    dialog = PaymentMergeDialog(inputs)
    dialog.show()
    try:
        dialog.reorder("b", 0)
        dialog.pair()
        old_token = dialog.preview.token
        first = wait_preview(dialog)
        assert first.pixelColor(0, 0) == QColor("red")
        dialog.group_tabs[1].click()
        second = wait_preview(dialog)
        assert second.pixelColor(0, 0) == QColor("green")
        dialog.preview.receive(old_token, first, "")
        dialog.preview.receive(old_token, QImage(), "旧请求无效")
        assert dialog.preview.image == second
        assert dialog.generate_button.text() == "生成 2 张凭证"
        dialog.move("b", 0)
        assert not dialog.generate_button.isEnabled()
        dialog.undo()
        assert dialog.draft.index == 1
        dialog.combine_button.click()
        assert dialog.selected_groups() == [inputs.combined_group()]
        dialog.undo()
        assert dialog.generate_button.isEnabled()
        QTest.keyClick(dialog, Qt.Key.Key_Escape)
        app.processEvents()
        assert not dialog.isVisible() and dialog.result() == QDialog.DialogCode.Rejected
    finally:
        dialog.close()


@pytest.mark.parametrize("size", list(FontSize))
def test_one_pair_dialog_native_controls_and_cancel(size: FontSize, inputs: MergeInputs) -> None:
    app = QApplication.instance() or QApplication([])
    owner = QWidget()
    owner.dark = size == FontSize.EXTRA_LARGE
    owner.font_size = size
    owner.show()
    dialog = PaymentMergeDialog(MergeInputs(inputs.orders[:1], inputs.payments[:1], ()), owner)
    dialog.open()
    try:
        app.processEvents()
        assert app.activeModalWidget() is dialog
        assert dialog.parentWidget() is owner
        assert dialog.findChildren(QLabel, "dialogTitle") == [dialog.caption.title]
        assert dialog.caption.title.text() == "多图拼接"
        assert dialog.caption.title.font().pixelSize() == 16 + size.offset
        assert dialog.caption.title.width() >= dialog.caption.title.sizeHint().width()
        assert dialog.caption.close_button.focusPolicy() == Qt.FocusPolicy.NoFocus
        assert dialog.pair_button.isHidden() and dialog.combine_button.isHidden()
        assert dialog.generate_button.isEnabled()
        bar = dialog.caption
        for button in (dialog.add_button, dialog.undo_button, bar.close_button):
            point = button.mapTo(bar, button.rect().center())
            assert windows_frame.hit_test(bar, point, False) == windows_frame.HTCLIENT
        assert windows_frame.hit_test(bar, QPoint(100, 20), False) == windows_frame.HTCAPTION
        assert windows_frame.hit_test(bar, QPoint(2, 1), False) == windows_frame.HTTOPLEFT
        dialog.add_button.click()
        assert not dialog.generate_button.isEnabled()
        bar.close_button.click()
        assert not dialog.isVisible() and dialog.result() == QDialog.DialogCode.Rejected
    finally:
        owner.close()
        owner.deleteLater()
