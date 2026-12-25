"""Unit tests for installing a staged update over a portable installation."""

from __future__ import annotations

import base64
import json
from pathlib import Path
import runpy
import subprocess
import sys
import time
from unittest.mock import Mock, call

import pytest

from reimbursement_manager import updater
from reimbursement_manager.updater import (
    UpdateApplyError,
    UpdateResult,
    apply_update,
    consume_update_result,
    is_update_invocation,
    wait_for_process,
    write_result,
)


def _make_program(directory: Path, *, marker: str, with_internal: bool = True) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    (directory / updater.EXECUTABLE_NAME).write_text(marker, encoding="utf-8")
    if with_internal:
        internal = directory / "_internal"
        internal.mkdir(exist_ok=True)
        (internal / "runtime.txt").write_text(marker, encoding="utf-8")
    return directory


def test_is_update_invocation_detects_the_updater_flag() -> None:
    assert is_update_invocation(["--apply-update", "--to", "x"]) is True
    assert is_update_invocation(["--help"]) is False


def test_replace_installation_swaps_the_program_directory(tmp_path: Path) -> None:
    source = _make_program(tmp_path / "staging", marker="new")
    target = _make_program(tmp_path / "program", marker="old")

    updater.replace_installation(source, target)

    assert (target / updater.EXECUTABLE_NAME).read_text(encoding="utf-8") == "new"
    leftovers = [
        path.name
        for path in tmp_path.iterdir()
        if path.name.startswith(".program.")
    ]
    assert leftovers == []


def test_replace_installation_refuses_an_incomplete_staging_directory(
    tmp_path: Path,
) -> None:
    source = _make_program(tmp_path / "staging", marker="new", with_internal=False)
    target = _make_program(tmp_path / "program", marker="old")

    with pytest.raises(UpdateApplyError):
        updater.replace_installation(source, target)

    assert (target / updater.EXECUTABLE_NAME).read_text(encoding="utf-8") == "old"


@pytest.mark.parametrize("persistent", [False, True])
def test_staging_lock_retries_then_installs_or_restores_old_program(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, persistent: bool,
) -> None:
    source = _make_program(tmp_path / "staging", marker="new")
    target = _make_program(tmp_path / "program", marker="old")
    original_rename = Path.rename
    attempts = 0

    def rename(path: Path, destination: Path) -> Path:
        nonlocal attempts
        if destination == target and ".staging-" in path.name:
            attempts += 1
            if persistent or attempts == 1:
                raise PermissionError("locked")
        return original_rename(path, destination)

    monkeypatch.setattr(Path, "rename", rename)
    monkeypatch.setattr(updater.time, "sleep", lambda _: None)
    if persistent:
        with pytest.raises(UpdateApplyError, match="占用"):
            updater.replace_installation(source, target)
        assert attempts == 5
    else:
        updater.replace_installation(source, target)
        assert attempts == 2
    expected = "old" if persistent else "new"
    assert (target / updater.EXECUTABLE_NAME).read_text(encoding="utf-8") == expected
    assert not list(tmp_path.glob(".program.*"))


def test_apply_update_replaces_launches_and_records_success(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = _make_program(tmp_path / "staging", marker="new")
    target = _make_program(tmp_path / "program", marker="old")
    launched: list[Path] = []
    notified: list[Path] = []

    def notify(directory: Path) -> None:
        assert not launched
        assert (directory / updater.EXECUTABLE_NAME).read_text(encoding="utf-8") == "new"
        notified.append(directory)

    monkeypatch.setattr(updater, "_notify_icon_change", notify)
    monkeypatch.setattr(updater, "launch_application", launched.append)
    monkeypatch.setattr(
        updater, "_result_path", lambda: tmp_path / "update-result.json"
    )

    apply_update(source=source, target=target, wait_pid=0, version="0.2.2")

    assert (target / updater.EXECUTABLE_NAME).read_text(encoding="utf-8") == "new"
    assert launched == [target]
    assert notified == [target]
    payload = json.loads((tmp_path / "update-result.json").read_text(encoding="utf-8"))
    assert payload["success"] is True
    assert payload["version"] == "0.2.2"


def test_shell_refresh_targets_only_the_installed_icons(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    target = _make_program(tmp_path / "测试 安装", marker="new")
    icon = target / updater.BUNDLED_ICON
    icon.parent.mkdir(parents=True)
    icon.write_bytes(b"test icon")
    shell = Mock()
    monkeypatch.setattr(updater.sys, "platform", "win32")
    monkeypatch.setattr(updater.ctypes, "WinDLL", lambda _: shell, raising=False)
    updater._notify_icon_change(target)
    assert shell.SHChangeNotify.call_args_list == [
        call(0x2000, 0x2005, str(target / updater.EXECUTABLE_NAME), None),
        call(0x2000, 0x2005, str(icon), None),
    ]


def test_shell_failure_cannot_prevent_restart(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = _make_program(tmp_path / "staging", marker="new")
    target = _make_program(tmp_path / "program", marker="old")
    launched: list[Path] = []
    monkeypatch.setattr(updater.sys, "platform", "win32")
    monkeypatch.setattr(updater.ctypes, "WinDLL", Mock(side_effect=OSError("no Shell")), raising=False)
    monkeypatch.setattr(updater, "_result_path", lambda: tmp_path / "result.json")
    monkeypatch.setattr(updater, "launch_application", launched.append)
    apply_update(source=source, target=target)
    assert launched == [target]
    result = consume_update_result()
    assert result is not None and result.success


@pytest.mark.parametrize("bundled", [True, False])
def test_local_deploy_shortcut_prefers_bundled_ico(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, bundled: bool,
) -> None:
    target = _make_program(tmp_path / "BaoGo's 样本", marker="new")
    icon = target / updater.BUNDLED_ICON
    if bundled:
        icon.parent.mkdir(parents=True)
        icon.write_bytes(b"test icon")
    shortcut = tmp_path / "sample.lnk"
    shortcut.touch()
    run = Mock(return_value=subprocess.CompletedProcess([], 0, stdout=str(shortcut)))
    monkeypatch.setattr(subprocess, "run", run)
    monkeypatch.setattr(sys, "path", sys.path.copy())
    deploy = runpy.run_path(str(Path(__file__).parents[1] / "scripts" / "deploy_local.py"))
    if not bundled:
        assert deploy["create_shortcut"](target) is None
        run.assert_not_called()
        return
    assert deploy["create_shortcut"](target) == shortcut
    script = base64.b64decode(run.call_args.args[0][-1]).decode("utf-16-le")
    exe = target / updater.EXECUTABLE_NAME
    expected = str(icon if bundled else exe).replace("'", "''")
    assert f"$shortcut.IconLocation = '{expected},0'" in script
    assert str(exe).replace("'", "''") in script


def test_apply_update_aborts_when_the_old_process_never_exits(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = _make_program(tmp_path / "staging", marker="new")
    target = _make_program(tmp_path / "program", marker="old")

    monkeypatch.setattr(updater, "wait_for_process", lambda pid, timeout: False)
    monkeypatch.setattr(updater, "_notify_icon_change", lambda _: pytest.fail("Nothing installed"))
    monkeypatch.setattr(updater, "launch_application", lambda directory: None)
    monkeypatch.setattr(
        updater, "_result_path", lambda: tmp_path / "update-result.json"
    )

    with pytest.raises(UpdateApplyError):
        apply_update(source=source, target=target, wait_pid=1234, version="0.2.2")

    assert (target / updater.EXECUTABLE_NAME).read_text(encoding="utf-8") == "old"


def test_wait_for_process_returns_true_for_an_already_exited_process() -> None:
    assert wait_for_process(0, timeout=0.1) is True

    process = subprocess.Popen([sys.executable, "-c", "pass"])
    process.wait(timeout=30)
    started = time.monotonic()
    assert wait_for_process(process.pid, timeout=5) is True
    assert time.monotonic() - started < 5


def test_write_and_consume_update_result_round_trips_the_outcome(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    result_path = tmp_path / "update-result.json"
    monkeypatch.setattr(updater, "_result_path", lambda: result_path)

    write_result(
        UpdateResult(
            success=True, version="0.2.2", message="更新完成。", timestamp=123.0
        )
    )
    consumed = consume_update_result()

    assert consumed is not None
    assert consumed.success is True
    assert consumed.version == "0.2.2"
    assert consumed.message == "更新完成。"
    # The marker is single-use so the message is shown exactly once.
    assert not result_path.exists()
    assert consume_update_result() is None


def test_cleanup_update_workspace_removes_archives_and_staged_builds(
    tmp_path: Path,
) -> None:
    updates = tmp_path / "updates"
    staged = _make_program(updates / "staging-0.2.2", marker="new")
    (updates / "archive.zip").write_bytes(b"zip")
    (updates / "archive.zip.part").write_bytes(b"partial")

    updater.cleanup_update_workspace(updates)

    assert not staged.exists()
    assert list(updates.iterdir()) == []


def test_cleanup_update_workspace_tolerates_a_missing_directory(
    tmp_path: Path,
) -> None:
    updater.cleanup_update_workspace(tmp_path / "never-created")


def test_consume_update_result_ignores_a_corrupt_marker(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    result_path = tmp_path / "update-result.json"
    result_path.write_text("{not json", encoding="utf-8")
    monkeypatch.setattr(updater, "_result_path", lambda: result_path)

    assert consume_update_result() is None
    assert not result_path.exists()


def test_legacy_update_and_followup_preserve_old_shortcuts(tmp_path: Path) -> None:
    old = updater.LEGACY_EXECUTABLE
    primary = updater.EXECUTABLE_NAME
    target = _make_program(tmp_path / "target", marker="0.3.1")
    bridge = _make_program(tmp_path / "bridge", marker="0.3.2")
    future = _make_program(tmp_path / "future", marker="future")
    for root in (target, bridge, future):
        icon = root / updater.BUNDLED_ICON
        icon.parent.mkdir(parents=True)
        icon.write_bytes(b"brand")
    (target / updater.BUNDLED_ICON).rename(target / updater.BUNDLED_ICON.with_name("app.ico"))
    for root in (target, bridge):
        (root / primary).rename(root / old)
    assert updater.program_executable(target) == target / old
    for package, marker in ((bridge, "0.3.2"), (future, "future")):
        updater.replace_installation(package, target)
        assert (target / old).read_text() == (target / primary).read_text() == marker
        assert updater.program_executable(target) == target / primary
        assert (target / updater.BUNDLED_ICON.with_name("app.ico")).read_bytes() == b"brand"
        if sys.platform == "win32":
            assert (target / old).stat().st_file_attributes & 2
            assert not (target / primary).stat().st_file_attributes & 2
    assert not (future / old).exists()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows Shell")
def test_new_link_never_overwrites_existing_shortcuts(tmp_path: Path) -> None:
    from reimbursement_manager.services.desktop_integration_service import (
        DesktopIntegrationError, create_baogo_shortcut,
    )

    target = _make_program(tmp_path / "BaoGo 的 '样本'", marker="0.3.2")
    icon = target / updater.BUNDLED_ICON
    icon.parent.mkdir(parents=True)
    icon.write_bytes(b"test")
    desktop = tmp_path / "desktop"
    desktop.mkdir()
    old = desktop / "ReimbursementManager.exe - 快捷方式.lnk"
    old.write_bytes(b"keep")
    link = create_baogo_shortcut(target, desktop=desktop)
    assert link == desktop / "BaoGo.lnk"
    initial = link.read_bytes()
    assert "BaoGo.ico".encode("utf-16-le") in initial
    with pytest.raises(DesktopIntegrationError, match="已有"):
        create_baogo_shortcut(target, desktop=desktop)
    assert old.read_bytes() == b"keep" and link.read_bytes() == initial
    assert set(desktop.iterdir()) == {link, old}
