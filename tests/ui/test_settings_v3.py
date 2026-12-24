"""Tests for the BaoGo v3 Settings & Management modal dialog and its sub-dialogs."""
from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from threading import Event
from unittest.mock import Mock

import pytest
from PySide6.QtCore import QTimer, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFileDialog,
    QFrame,
    QGroupBox,
    QLabel,
    QMenu,
    QMessageBox,
    QPushButton,
    QTableWidget,
)

from reimbursement_manager.app import initialize_runtime_database
from reimbursement_manager.database import DatabaseManager
from reimbursement_manager.domain import ReimbursementStatus
from reimbursement_manager.services.update_service import LATEST_RELEASE_PAGE, UpdateService
from reimbursement_manager.services.workbench_service import WorkbenchService
from reimbursement_manager.ui.windows.update_dialog import UpdateContext
from reimbursement_manager.ui.workbench.chrome import Colors, NIGHT
from reimbursement_manager.ui.workbench.settings_dialog import (
    NewMaterialTypeV3Dialog,
    SECTION_OVERVIEW,
    SECTION_SETTINGS,
    SECTION_TEMPLATES,
    SettingsDialog,
    SettingsNavButton,
    TemplateEditorV3Dialog,
    settings_dialog_style,
)
from reimbursement_manager.ui.workbench.window import Workbench
from reimbursement_manager.version import __version__


@pytest.fixture
def workbench(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Workbench]:
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "isolated"))
    application = QApplication.instance() or QApplication([])
    settings, _ = initialize_runtime_database(tmp_path)
    database = DatabaseManager.from_sqlite_path(settings.database_path)
    services = WorkbenchService(database, settings)
    batch = services.batches.create_batch(name="2026-08_实验耗材报销")
    default_tpl = services.templates.list_templates()[0]
    services.items.create_item(
        batch_id=batch.id,
        template_id=default_tpl.id,
        sequence_number=1,
        name="树莓派 Zero 2 W",
        quantity=1,
        unit_price_cents=15900,
    )
    window = Workbench(services, settings.paths.config_dir, trial=True)
    window.resize(1280, 760)
    window.show()
    application.processEvents()
    try:
        yield window
    finally:
        window.editor.dirty = False
        window.close()
        window.deleteLater()
        application.processEvents()
        database.dispose()


def test_settings_dialog_removes_legacy_six_nav_shell_and_legacy_blue_tokens(
    workbench: Workbench,
) -> None:
    app = QApplication.instance()
    dialog = workbench.create_settings_dialog(SECTION_TEMPLATES)
    dialog.show()
    app.processEvents()
    try:
        nav_buttons = dialog.findChildren(SettingsNavButton)
        nav_texts = [btn.text() for btn in nav_buttons]
        assert nav_texts == ["设置与备份", "材料模板"]

        all_text = " ".join(
            lbl.text() for lbl in dialog.findChildren(QLabel)
        ) + " " + " ".join(
            btn.text() for btn in dialog.findChildren(QPushButton)
        )
        for forbidden in ("报销归档", "报销批次\n", "所有物品", "待补材料"):
            assert forbidden not in all_text
        for nav_text in nav_texts:
            assert nav_text not in ("首页", "报销批次", "所有物品", "待补材料")

        # No legacy table or QGroupBox frames
        assert not dialog.findChildren(QTableWidget)
        assert not dialog.findChildren(QGroupBox)

        # No legacy iOS/Ant blue tokens in either theme
        for palette in (Colors(), NIGHT):
            qss = settings_dialog_style(palette).lower()
            for legacy_hex in ("#007aff", "#1677ff", "#e6f4ff", "#0066d6"):
                assert legacy_hex not in qss

        # Only settings and templates belong in this dialog.
        dialog.select_section(5)
        assert dialog.current_section == SECTION_SETTINGS
        dialog.select_section(0)
        assert dialog.current_section == SECTION_SETTINGS
        dialog.select_section(4)
        assert dialog.current_section == SECTION_TEMPLATES

        # Escape closes cleanly
        QTest.keyClick(dialog, Qt.Key.Key_Escape)
        app.processEvents()
        assert not dialog.isVisible()
    finally:
        dialog.close()
        dialog.deleteLater()


def test_template_crud_syncs_workbench_live(
    workbench: Workbench, monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = QApplication.instance()
    dialog = workbench.create_settings_dialog(SECTION_TEMPLATES)
    dialog.show()
    app.processEvents()
    try:
        # Initial card shows the default template with its required material pills
        assert len(dialog.template_cards) == 1
        card_labels = [lbl.text() for lbl in dialog.template_cards[0].findChildren(QLabel)]
        assert "普通购物" in card_labels
        assert "默认" in card_labels
        assert "发票" in card_labels
        assert "支付截图" in card_labels

        # Create a new template via TemplateEditorV3Dialog (including validation & custom material type)
        editor = TemplateEditorV3Dialog(
            workbench.services.templates,
            workbench.services.templates.list_material_types(),
            Colors(),
            parent=dialog,
        )
        editor.show()
        app.processEvents()
        # Blank name triggers inline error without closing
        editor.save_button.click()
        assert editor.error_label.isVisible() and "不能为空" in editor.error_label.text()

        editor.name_input.setText("科研耗材采购")
        editor.description_input.setPlainText("实验室常规元件与耗材")
        # 0 materials selected triggers inline error
        editor.save_button.click()
        assert editor.error_label.isVisible() and "至少勾选" in editor.error_label.text()

        # Select invoice (required) and warehouse_receipt (optional)
        inv_chk, inv_req = editor.material_inputs["invoice"]
        inv_chk.setChecked(True)
        assert inv_req.isEnabled() and inv_req.isChecked()

        wh_chk, wh_req = editor.material_inputs["warehouse_receipt"]
        wh_chk.setChecked(True)
        wh_req.setChecked(False)
        assert wh_req.text() == "可选"

        # Add a custom material type through NewMaterialTypeV3Dialog
        custom_dlg = NewMaterialTypeV3Dialog(Colors(), editor)
        custom_dlg.name_input.setText("验收单")
        custom_dlg._accept_if_valid()
        assert custom_dlg.result() == QDialog.DialogCode.Accepted
        created_type = workbench.services.templates.create_material_type(
            custom_dlg.material_name(), custom_dlg.description()
        )
        editor._append_material_row(created_type, checked=True, required=True)
        custom_dlg.deleteLater()

        editor.save_button.click()
        assert editor.result() == QDialog.DialogCode.Accepted
        created_id = editor.template_id
        assert created_id is not None
        editor.deleteLater()

        # Refresh settings dialog and trigger live workbench sync
        dialog.refresh_templates()
        dialog._notify_templates_changed()
        app.processEvents()

        assert len(dialog.template_cards) == 2
        assert any(t.id == created_id for t in workbench.templates)
        assert workbench.editor.template.findData(created_id) >= 0

        # Edit default template to add optional warehouse_receipt and verify item sync
        default_tpl = workbench.services.templates.list_templates()[0]
        edit_dlg = TemplateEditorV3Dialog(
            workbench.services.templates,
            workbench.services.templates.list_material_types(),
            Colors(),
            template=default_tpl,
            parent=dialog,
        )
        edit_dlg.material_inputs["order_detail"][0].setChecked(True)
        edit_dlg.material_inputs["order_detail"][1].setChecked(True)
        edit_dlg.save_button.click()
        assert edit_dlg.result() == QDialog.DialogCode.Accepted
        edit_dlg.deleteLater()

        dialog.refresh_templates()
        dialog._notify_templates_changed()
        app.processEvents()

        # Existing item using default template immediately gained the new requirement
        current_item = workbench.services.items.get_item(workbench.current_id)
        assert any(r.material_type.code == "order_detail" for r in current_item.requirements)

        # Delete the custom template with confirmation
        prompts: list[str] = []
        monkeypatch.setattr(
            QMessageBox,
            "question",
            lambda _parent, _title, text, *_args: (
                prompts.append(text) or QMessageBox.StandardButton.Yes
            ),
        )
        dialog._delete_template(created_id, "科研耗材采购")
        app.processEvents()

        assert prompts and "科研耗材采购" in prompts[0]
        assert len(dialog.template_cards) == 1
        assert all(t.id != created_id for t in workbench.templates)
        assert workbench.editor.template.findData(created_id) == -1
    finally:
        dialog.close()
        dialog.deleteLater()


def test_theme_sync_backup_and_overview_sections(
    workbench: Workbench, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = QApplication.instance()
    dialog = workbench.create_settings_dialog(SECTION_SETTINGS)
    workbench._active_settings_dialog = dialog
    dialog.show()
    app.processEvents()
    try:
        # 1. Real-time Light <-> Dark sync across SettingsDialog and Workbench
        assert not workbench.dark and not dialog.dark
        dialog.dark_theme_btn.click()
        app.processEvents()
        assert dialog.dark and workbench.dark
        assert dialog.dark_theme_btn.property("active") == "true"
        assert workbench.settings.value("dark", False, type=bool) is True

        # Dark TemplateEditorV3Dialog renders cleanly with dark palette
        dark_editor = TemplateEditorV3Dialog(
            workbench.services.templates,
            workbench.services.templates.list_material_types(),
            NIGHT,
            parent=dialog,
        )
        dark_editor.show()
        app.processEvents()
        assert "#131c31" in dark_editor.styleSheet().lower()
        dark_editor.close()
        dark_editor.deleteLater()

        dialog.light_theme_btn.click()
        app.processEvents()
        assert not dialog.dark and not workbench.dark

        # 2. Archive directory & Backup flow
        assert str(workbench.services.settings.archive_root) == dialog.archive_root_label.text()
        opened_folders: list[Path] = []
        monkeypatch.setattr(dialog._desktop, "open_folder", opened_folders.append)
        dialog.open_archive_root_button.click()
        assert opened_folders == [workbench.services.settings.archive_root]

        backup_dir = tmp_path / "db-backups"
        monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *args: str(backup_dir))
        dialog.backup_database_button.click()
        app.processEvents()
        assert dialog.backup_result_label.isVisible()
        assert "数据库备份完成" in dialog.backup_result_label.text()
        assert list(backup_dir.glob("*.db"))

        # Trial mode hides update check and shows trial badge
        assert dialog.check_update_button is None
        trial_texts = [lbl.text() for lbl in dialog.findChildren(QLabel)]
        assert "独立试用版" in trial_texts

        # 3. The summary belongs to the main list and uses the same theme.
        assert SECTION_OVERVIEW not in dialog.nav_buttons
        amounts = workbench.lib.overview.values
        assert amounts[ReimbursementStatus.COLLECTING].text() == "¥159.00"
        assert amounts[ReimbursementStatus.SUBMITTED].text() == "¥0.00"
        assert amounts[ReimbursementStatus.REIMBURSED].text() == "¥0.00"
    finally:
        workbench._active_settings_dialog = None
        dialog.close()
        dialog.deleteLater()


def test_manual_update_check_survives_settings_close_and_reopen(
    workbench: Workbench, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = QApplication.instance()
    monkeypatch.setattr("reimbursement_manager.ui.windows.update_dialog.STARTUP_CHECK_DELAY_MS", 5000)
    release = Event()
    service = Mock(spec=UpdateService)
    service.check_for_update.side_effect = lambda version: release.wait(4) and None
    ctx = UpdateContext(
        service=service,
        current_version=__version__,
        install_directory=tmp_path / "install",
        updates_directory=tmp_path / "updates",
    )
    window = Workbench(workbench.services, tmp_path, update_context=ctx)
    window.show()
    dialog = window.create_settings_dialog()
    dialog.show()
    app.processEvents()
    try:
        assert dialog.check_update_button is not None
        assert dialog.check_update_button.text() == "检查更新"
        assert LATEST_RELEASE_PAGE in dialog.update_release_link.text()
        assert dialog.application_version_label.text() == f"v{__version__}"
        dialog.check_update_button.click()
        assert not dialog.check_update_button.isEnabled()
        dialog.reject()
        dialog.deleteLater()
        QTest.qWait(20)
        dialog = window.create_settings_dialog()
        dialog.show()
        assert not dialog.check_update_button.isEnabled()
        release.set()
        for _ in range(150):
            if dialog.check_update_button.isEnabled():
                break
            QTest.qWait(10)
        assert dialog.check_update_button.isEnabled()
        assert "已是最新版本" in dialog.update_status_label.text()
        service.check_for_update.assert_called_once_with(__version__)
    finally:
        release.set()
        dialog.close()
        dialog.deleteLater()
        window.close()
        window.deleteLater()


def test_settings_gear_button_opens_v3_dialog_directly_without_menu(
    workbench: Workbench, monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = QApplication.instance()
    btn = workbench.lib.settings_btn
    assert btn.menu() is None
    assert not hasattr(workbench.lib, "_open_settings_menu")
    assert btn.toolTip() == "设置与模板"
    assert btn.accessibleName() == "设置与模板"

    def fail_if_menu_opens(*_args, **_kwargs):
        raise AssertionError("Gear button must open SettingsDialog directly without QMenu")

    monkeypatch.setattr(QMenu, "exec", fail_if_menu_opens)

    observed: dict[str, object] = {}

    def inspect_and_switch_sections() -> None:
        assert QApplication.activePopupWidget() is None
        modal = QApplication.activeModalWidget()
        assert isinstance(modal, SettingsDialog)
        observed["title"] = modal.windowTitle()
        observed["initial_section"] = modal.current_section

        visited: list[str] = []
        for expected_key, expected_label in (
            (SECTION_TEMPLATES, "材料模板"),
            (SECTION_SETTINGS, "设置与备份"),
        ):
            nav_btn = modal.nav_buttons[expected_key]
            assert nav_btn.text() == expected_label
            nav_btn.click()
            app.processEvents()
            assert modal.current_section == expected_key
            visited.append(modal.current_section)
        observed["visited"] = visited
        modal.accept()

    QTimer.singleShot(40, inspect_and_switch_sections)
    QTest.mouseClick(btn, Qt.MouseButton.LeftButton)

    assert observed["title"] == "设置与模板"
    assert observed["initial_section"] == SECTION_SETTINGS
    assert observed["visited"] == [SECTION_TEMPLATES, SECTION_SETTINGS]

    # Explicit section jumps remain supported for programmatic callers
    explicit_sections: list[str] = []

    def capture_explicit() -> None:
        modal = QApplication.activeModalWidget()
        assert isinstance(modal, SettingsDialog)
        explicit_sections.append(modal.current_section)
        modal.accept()

    QTimer.singleShot(40, capture_explicit)
    workbench.manage(SECTION_TEMPLATES)
    assert explicit_sections == [SECTION_TEMPLATES]
    for command in (SECTION_OVERVIEW, 0):
        workbench.lib.overview_button.setChecked(False)
        workbench.switch(next(iter(workbench.batches)))
        workbench.manage(command)
        assert workbench.lib.overview.isVisible() and QApplication.activeModalWidget() is None


def test_workbench_manage_entry_empty_templates_and_restore_validation(
    workbench: Workbench, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = QApplication.instance()
    seen_sections: list[str] = []

    def close_modal() -> None:
        modal = QApplication.activeModalWidget()
        if isinstance(modal, SettingsDialog):
            seen_sections.append(modal.current_section)
            modal.accept()

    QTimer.singleShot(40, close_modal)
    workbench.lib.admin.emit(SECTION_SETTINGS)
    assert seen_sections == [SECTION_SETTINGS]

    # Empty state after deleting the only template
    dialog = workbench.create_settings_dialog(SECTION_TEMPLATES)
    dialog.show()
    app.processEvents()
    try:
        default_tpl = workbench.services.templates.list_templates()[0]
        monkeypatch.setattr(
            QMessageBox,
            "question",
            lambda *_args: QMessageBox.StandardButton.Yes,
        )
        dialog._delete_template(default_tpl.id, default_tpl.name)
        app.processEvents()
        assert dialog.template_cards == []
        empty_labels = [lbl.text() for lbl in dialog.findChildren(QLabel)]
        assert "暂无材料模板" in empty_labels

        # Restore validation warns cleanly on invalid database file
        invalid_db = tmp_path / "broken.db"
        invalid_db.write_bytes(b"not a sqlite db")
        monkeypatch.setattr(
            QFileDialog,
            "getOpenFileName",
            lambda *_args: (str(invalid_db), "SQLite Database (*.db)"),
        )
        monkeypatch.setattr(dialog, "_confirm_restore", lambda *_args: True)
        warnings: list[str] = []
        monkeypatch.setattr(
            QMessageBox,
            "warning",
            lambda _parent, _title, text, *_args: warnings.append(text),
        )
        dialog.select_section(SECTION_SETTINGS)
        dialog.restore_database_button.click()
        assert warnings and "有效的报销数据库" in warnings[0]
    finally:
        dialog.close()
        dialog.deleteLater()
