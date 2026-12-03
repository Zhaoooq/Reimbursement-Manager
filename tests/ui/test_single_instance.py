import os
from pathlib import Path
import subprocess
import sys

from pytest import MonkeyPatch
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QWidget

import reimbursement_manager
from reimbursement_manager.ui.single_instance import (
    activate_window,
    instance_directory,
    single_instance,
)


def run_child(code: str, tmp_path: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-c", code],
        cwd=tmp_path,
        env={
            **os.environ,
            "LOCALAPPDATA": str(tmp_path),
            "QT_QPA_PLATFORM": "offscreen",
            "PYTHONPATH": str(Path(reimbursement_manager.__file__).resolve().parents[1]),
        },
        capture_output=True,
        text=True,
        timeout=20,
    )


def test_second_launch_restores_window_before_database_startup(
    monkeypatch: MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    app = QApplication.instance() or QApplication([])
    window = QWidget()
    dialog = QDialog(window)
    try:
        with single_instance(instance_directory()) as watcher:
            assert watcher is not None
            watcher.fileChanged.connect(lambda _path: activate_window(window))
            window.showMaximized()
            dialog.setWindowModality(Qt.WindowModality.ApplicationModal)
            dialog.show()
            window.showMinimized()
            app.processEvents()
            assert window.isMinimized()

            result = run_child(
                "from pathlib import Path\n"
                "from reimbursement_manager.app import main\n"
                "raise SystemExit(main(project_root=Path.cwd(), run_event_loop=False))",
                tmp_path,
            )
            assert result.returncode == 0, result.stderr
            assert not (tmp_path / "data").exists()
            for _ in range(50):
                if not window.isMinimized():
                    break
                QTest.qWait(20)
            assert not window.isMinimized()
            assert window.isMaximized()
            assert app.activeModalWidget() is dialog
        with single_instance(instance_directory()) as restarted:
            assert restarted is not None
    finally:
        dialog.close()
        window.close()


def test_next_launch_recovers_after_abrupt_exit(monkeypatch: MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    app = QApplication.instance() or QApplication([])
    result = run_child(
        "import os\n"
        "from PySide6.QtCore import QCoreApplication\n"
        "from reimbursement_manager.ui.single_instance import instance_directory, single_instance\n"
        "app = QCoreApplication([])\n"
        "with single_instance(instance_directory()) as watcher:\n"
        "    os._exit(0 if watcher is not None else 1)",
        tmp_path,
    )
    assert result.returncode == 0, result.stderr
    with single_instance(instance_directory()) as restarted:
        assert restarted is not None
