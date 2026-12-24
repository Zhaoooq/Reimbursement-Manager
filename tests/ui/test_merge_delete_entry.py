"""支付原图和生成的提交凭证各自在对应区域展示、计数与管理。"""

from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QColor, QImage
from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QLabel,
    QMessageBox,
    QPushButton,
    QWidget,
)

from reimbursement_manager.database import DatabaseManager
from reimbursement_manager.database.models import Base
from reimbursement_manager.database.repositories import MaterialTypeRepository
from reimbursement_manager.services import (
    AttachmentService,
    BatchService,
    CompletenessService,
    ItemService,
    PaymentScreenshotMergeService,
    StoragePathService,
    SubmissionReadinessService,
    TemplateService,
)
from reimbursement_manager.ui.windows import MainWindow
from reimbursement_manager.ui.windows import main_window
from reimbursement_manager.ui.windows.payment_merge_dialog import PaymentMergeDialog


def _detail_window(
    tmp_path: Path,
) -> tuple[MainWindow, DatabaseManager, AttachmentService, PaymentScreenshotMergeService, int]:
    database = DatabaseManager.in_memory()
    Base.metadata.create_all(database.engine)
    batch = BatchService(database).create_batch(name="合并支付截图")
    template = TemplateService(database).ensure_default_template()
    item_service = ItemService(database)
    item = item_service.create_item(
        batch_id=batch.id, template_id=template.id, sequence_number=1, name="树莓派"
    )
    storage = StoragePathService(tmp_path / "archive")
    attachments = AttachmentService(database, storage)
    with database.transaction() as session:
        material_types = MaterialTypeRepository(session)
        ids = {
            code: material_types.get_by_code(code).id  # type: ignore[union-attr]
            for code in ("order_screenshot", "payment_screenshot")
        }

    for code, tone in (("order_screenshot", "#8FA8C8"), ("payment_screenshot", "#A8C8A0")):
        source = tmp_path / f"{code}.png"
        image = QImage(40, 24, QImage.Format.Format_RGB32)
        image.fill(QColor(tone))
        assert image.save(str(source), "PNG")
        attachments.add_attachment(
            item_id=item.id, material_type_id=ids[code], source_path=source
        )

    merge_service = PaymentScreenshotMergeService(database, storage)
    window = MainWindow(
        batch_service=BatchService(database),
        item_service=item_service,
        completeness_service=CompletenessService(database, storage),
        attachment_service=attachments,
        payment_screenshot_merge_service=merge_service,
        submission_readiness_service=SubmissionReadinessService(database, storage),
    )
    window._populate_item_detail(item.id)
    window.pages.setCurrentIndex(7)
    QApplication.processEvents()
    return window, database, attachments, merge_service, item.id


def _button_texts(widget: QWidget) -> list[str]:
    actions = widget.findChild(QWidget, "attachmentActions")
    assert actions is not None
    return [button.text() for button in actions.findChildren(QPushButton)]


def test_multi_image_entry_previews_reorders_and_restores_groups(tmp_path: Path, monkeypatch) -> None:
    app = QApplication.instance() or QApplication([])
    window, database, attachments, merge, item_id = _detail_window(tmp_path)
    try:
        for original, color in zip(attachments.list_attachments(item_id), ("yellow", "red")):
            path = tmp_path / f"{color}.png"
            image = QImage(24, 16, QImage.Format.Format_RGB32)
            image.fill(QColor(color))
            assert image.save(str(path))
            attachments.add_attachment(item_id=item_id, material_type_id=original.material_type_id,
                                       source_path=path)
        window._populate_item_detail(item_id)
        inputs = merge.get_inputs(item_id)
        def configure(dialog: PaymentMergeDialog) -> int:
            assert dialog.selected_groups() == [inputs.combined_group()]
            dialog.pair()
            dialog.move(inputs.payments[0].sha256, 1)
            assert not dialog.generate_button.isEnabled()
            dialog.move(inputs.payments[1].sha256, 0)
            assert dialog.selected_groups()[0].payments == (inputs.payments[1].sha256,)
            loop = QEventLoop()
            dialog.preview.rendered.connect(loop.quit)
            QTimer.singleShot(3000, loop, loop.quit)
            loop.exec()
            assert not dialog.preview.image.isNull()
            dialog.generate_button.click()
            return dialog.result()
        monkeypatch.setattr(PaymentMergeDialog, "exec", configure)
        assert window.generate_merged_payment_screenshot_button.text() == "多图拼接…"
        window.generate_merged_payment_screenshot_button.click()
        saved = merge.get_inputs(item_id)
        assert len(saved.saved_groups) == 2
        assert saved.saved_groups[0].payments == (inputs.payments[1].sha256,)
        assert PaymentMergeDialog(saved, window).selected_groups() == list(saved.saved_groups)
        current = window.merged_payment_section.findChild(QFrame, "mergedPaymentResult")
        assert len(current.findChildren(QFrame, "attachmentCard")) == 2
        originals = [a for a in attachments.list_attachments(item_id) if not a.is_derived]
        assert len(originals) == 4
    finally:
        window.close()
        database.dispose()


def test_payment_material_shows_and_counts_only_the_uploaded_original(tmp_path: Path) -> None:
    application = QApplication.instance() or QApplication([])
    window, database, attachments, _merge, item_id = _detail_window(tmp_path)
    try:
        window.generate_merged_payment_screenshot_button.click()
        application.processEvents()

        preview = window.merged_payment_section.findChild(QFrame, "attachmentCard")
        assert preview is not None
        assert _button_texts(preview) == ["打开", "文件夹", "删除"]

        derived = [entry for entry in attachments.list_attachments(item_id) if entry.is_derived]
        assert len(derived) == 1
        payment = next(
            section for section in window.item_detail_materials.findChildren(QFrame, "materialSection")
            if section.property("materialTypeId") == derived[0].material_type_id
        )
        assert payment.findChild(QLabel, "materialAttachmentCount").text() == "1 个附件"
        originals = payment.findChildren(QFrame, "attachmentCard")
        assert len(originals) == 1
        assert "合并" not in originals[0].findChild(QLabel, "attachmentFilename").toolTip()
        assert derived[0].stored_filename in preview.findChild(QLabel, "attachmentFilename").toolTip()
    finally:
        window.close()
        database.dispose()


def test_previous_merges_remain_accessible_after_template_changes(tmp_path: Path) -> None:
    application = QApplication.instance() or QApplication([])
    window, database, _attachments, merge, item_id = _detail_window(tmp_path)
    try:
        first, second = merge.generate(item_id), merge.generate(item_id)
        window._populate_item_detail(item_id)
        cards = window.merged_payment_section.findChildren(QFrame, "attachmentCard")
        assert len(cards) == 2
        assert first.stored_filename in cards[1].findChild(QLabel, "attachmentFilename").toolTip()
        assert _button_texts(cards[1]) == ["打开", "文件夹", "删除"]
        template_id = ItemService(database).get_item(item_id).template_id
        TemplateService(database).remove_material(template_id, "payment_screenshot")
        window._populate_item_detail(item_id)
        previous = window.merged_payment_section.findChildren(QFrame, "attachmentCard")
        assert len(previous) == 2
        assert second.stored_filename in previous[0].findChild(QLabel, "attachmentFilename").toolTip()
        assert not window.merged_payment_section.isHidden()
        assert all("合并" not in label.toolTip()
                   for label in window.item_detail_materials.findChildren(QLabel, "attachmentFilename"))
    finally:
        window.close()
        database.dispose()


def test_merged_file_cannot_fill_an_empty_payment_upload_section(tmp_path: Path) -> None:
    application = QApplication.instance() or QApplication([])
    window, database, attachments, merge, item_id = _detail_window(tmp_path)
    try:
        result = merge.generate(item_id)
        original = next(entry for entry in attachments.list_attachments(item_id)
                        if entry.material_type_id == result.material_type_id and not entry.is_derived)
        attachments.remove_attachment(original.id)
        window._populate_item_detail(item_id)
        payment = next(section for section in window.item_detail_materials.findChildren(QFrame, "materialSection")
                       if section.property("materialTypeId") == result.material_type_id)
        assert payment.findChild(QFrame, "attachmentCard") is None
        assert payment.findChild(QLabel, "materialMissingState").text() == "缺少材料"
        assert window.merged_payment_section.findChild(QFrame, "attachmentCard") is not None
        assert not window.generate_merged_payment_screenshot_button.isEnabled()
    finally:
        window.close()
        database.dispose()


def test_deleting_merged_result_keeps_the_originals(tmp_path: Path, monkeypatch) -> None:
    application = QApplication.instance() or QApplication([])
    window, database, attachments, _merge, item_id = _detail_window(tmp_path)
    monkeypatch.setattr(
        main_window.QMessageBox,
        "question",
        lambda *_args: QMessageBox.StandardButton.Yes,
    )
    try:
        window.generate_merged_payment_screenshot_button.click()
        application.processEvents()
        assert window.merged_payment_section.findChild(QFrame, "attachmentCard") is not None

        card = window.merged_payment_section.findChild(QFrame, "attachmentCard")
        next(
            button
            for button in card.findChild(QWidget, "attachmentActions").findChildren(QPushButton)
            if button.text() == "删除"
        ).click()
        application.processEvents()

        assert not [entry for entry in attachments.list_attachments(item_id) if entry.is_derived]
        assert len(attachments.list_attachments(item_id)) == 2
        # 凭证区不留失效引用：预览消失，回到"尚未生成"。
        assert window.merged_payment_section.findChild(QFrame, "attachmentCard") is None
        empty = window.merged_payment_section.findChild(QLabel, "mergedPaymentEmpty")
        assert empty is not None and empty.text() == "尚未生成合并支付截图"
        assert window.generate_merged_payment_screenshot_button.text() == "生成支付截图"
        assert window.generate_merged_payment_screenshot_button.isEnabled() is True
    finally:
        window.close()
        database.dispose()


def test_open_folder_and_regenerate_keep_working(tmp_path: Path, monkeypatch) -> None:
    application = QApplication.instance() or QApplication([])
    window, database, attachments, _merge, item_id = _detail_window(tmp_path)
    opened: list[int] = []
    folders: list[int] = []
    monkeypatch.setattr(window, "_open_attachment", lambda attachment_id: opened.append(attachment_id))
    monkeypatch.setattr(
        window, "_open_attachment_folder", lambda attachment_id: folders.append(attachment_id)
    )
    try:
        window.generate_merged_payment_screenshot_button.click()
        application.processEvents()
        preview = window.merged_payment_section.findChild(QFrame, "attachmentCard")
        buttons = {
            button.text(): button
            for button in preview.findChild(QWidget, "attachmentActions").findChildren(QPushButton)
        }
        buttons["打开"].click()
        buttons["文件夹"].click()
        assert len(opened) == 1 and len(folders) == 1

        derived = [
            entry
            for entry in attachments.list_attachments(item_id)
            if entry.is_derived and entry.id == opened[0]
        ]
        assert len(derived) == 1

        assert window.generate_merged_payment_screenshot_button.text() == "重新生成"
        window.generate_merged_payment_screenshot_button.click()
        application.processEvents()
        assert len([e for e in attachments.list_attachments(item_id) if e.is_derived]) == 2
    finally:
        window.close()
        database.dispose()
