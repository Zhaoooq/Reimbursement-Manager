from __future__ import annotations

import os
import time
from collections.abc import Callable
from pathlib import Path
from unittest.mock import Mock

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from reimbursement_manager.app import initialize_runtime_database
from reimbursement_manager.database import DatabaseManager
from reimbursement_manager.services.update_service import UpdateInfo, UpdateService, UpdateUnavailableError
from reimbursement_manager.services.workbench_service import WorkbenchService
from reimbursement_manager.ui.windows import MainWindow, update_dialog
from reimbursement_manager.ui.windows.update_dialog import UpdateContext, UpdateDialog
from reimbursement_manager.ui.workbench.window import Workbench
from reimbursement_manager.version import __version__


def wait_until(condition: Callable[[], bool]) -> None:
    deadline = time.monotonic() + 3
    while not condition() and time.monotonic() < deadline:
        QTest.qWait(10)
    assert condition()


@pytest.mark.parametrize("trial", [False, True])
def test_baogo_startup_updates_only_in_production_and_waits_for_drafts(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, trial: bool,
) -> None:
    app = QApplication.instance() or QApplication([])
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.setattr(update_dialog, "STARTUP_CHECK_DELAY_MS", 0)
    settings, _ = initialize_runtime_database(tmp_path)
    database = DatabaseManager.from_sqlite_path(settings.database_path)
    service = Mock(spec=UpdateService)
    service.check_for_update.return_value = UpdateInfo(
        "0.3.1", "v0.3.1", "更新说明", "portable.zip", "https://example.invalid", 1, None
    )
    window = Workbench(
        WorkbenchService(database, settings), settings.paths.config_dir, trial=trial,
        update_context=UpdateContext(service, __version__, tmp_path, tmp_path),
    )
    window.editor.dirty = True
    window.show()
    try:
        if trial:
            QTest.qWait(50)
            assert window.updates is None
            assert window.create_settings_dialog().check_update_button is None
            service.check_for_update.assert_not_called()
            return
        assert window.updates is not None
        wait_until(lambda: "可更新" in window.updates.status)
        assert app.activeModalWidget() is None
        window.editor.dirty = False
        wait_until(lambda: isinstance(app.activeModalWidget(), UpdateDialog))
        dialog = app.activeModalWidget()
        assert dialog.parentWidget() is window
        dialog.later_button.click()
        service.check_for_update.assert_called_once_with(__version__)
        service.download.assert_not_called()
    finally:
        window.editor.dirty = False
        window.close()
        window.deleteLater()
        database.dispose()


def test_startup_and_manual_check_open_centered_dialog(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(update_dialog, "STARTUP_CHECK_DELAY_MS", 0)
    service = Mock(spec=UpdateService)
    service.check_for_update.return_value = UpdateInfo(
        "0.2.8", "v0.2.8", "更新说明", "portable.zip", "https://example.invalid", 0, None
    )
    service.extract.return_value = tmp_path / "staging"
    window = MainWindow(update_context=UpdateContext(service, "0.2.7", tmp_path, tmp_path))
    window.move(app.primaryScreen().availableGeometry().center() - window.rect().center())
    window.show()
    section = window.update_section
    assert section is not None
    restart = Mock()
    monkeypatch.setattr(section.controller, "_restart_for_update", restart)
    try:
        wait_until(lambda: isinstance(app.activeModalWidget(), UpdateDialog))
        dialog = app.activeModalWidget()
        assert window.pages.currentIndex() == 0
        assert dialog.parentWidget() is window
        assert dialog.frameGeometry().center() == window.frameGeometry().center()
        assert dialog.windowModality() == Qt.WindowModality.WindowModal
        assert dialog.isVisible() and "新版本" in dialog.windowTitle()
        assert not section.check_button.isEnabled()
        service.check_for_update.assert_called_once_with("0.2.7")
        dialog.later_button.click()
        service.download.assert_not_called()
        restart.assert_not_called()
        wait_until(section.check_button.isEnabled)

        window.navigation.setCurrentRow(5)
        # Near the screen edge the buttons must remain reachable.
        window.move(app.primaryScreen().availableGeometry().right() - 100, 60)
        section.check_button.click()
        wait_until(lambda: isinstance(app.activeModalWidget(), UpdateDialog))
        dialog = app.activeModalWidget()
        assert dialog.screen().availableGeometry().contains(dialog.frameGeometry())
        dialog.update_button.click()
        wait_until(lambda: restart.called)
        restart.assert_called_once_with(tmp_path / "staging", "0.2.8")
    finally:
        window.close()


@pytest.mark.parametrize("failed", [False, True])
def test_no_popup_and_no_second_startup_request_after_manual_check(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, failed: bool
) -> None:
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(update_dialog, "STARTUP_CHECK_DELAY_MS", 60)
    service = Mock(spec=UpdateService)
    service.check_for_update.return_value = None
    if failed:
        service.check_for_update.side_effect = UpdateUnavailableError("连接超时")
    window = MainWindow(update_context=UpdateContext(service, "0.2.8", tmp_path, tmp_path))
    window.show()
    section = window.update_section
    assert section is not None
    try:
        window.navigation.setCurrentRow(5)
        section.check_button.click()
        wait_until(section.check_button.isEnabled)
        QTest.qWait(90)
        assert app.activeModalWidget() is None
        assert ("连接超时" if failed else "已是最新版本") in section.status_label.text()
        assert section.release_link.isVisible() == failed
        service.check_for_update.assert_called_once_with("0.2.8")
    finally:
        window.close()
