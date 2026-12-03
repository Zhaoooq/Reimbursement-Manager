"""Coordinate desktop launches before either process opens the database."""

from collections.abc import Iterator
from contextlib import contextmanager
import logging
import os
from pathlib import Path

from PySide6.QtCore import QFileSystemWatcher, QLockFile, QStandardPaths, Qt
from PySide6.QtWidgets import QApplication, QWidget

from reimbursement_manager.config.paths import APPLICATION_DIRECTORY_NAME


logger = logging.getLogger(__name__)


class InstanceStartupError(RuntimeError):
    """The application could not establish exclusive desktop access."""


def instance_directory() -> Path:
    base = os.environ.get("LOCALAPPDATA") or QStandardPaths.writableLocation(
        QStandardPaths.StandardLocation.GenericDataLocation
    )
    return Path(base) / APPLICATION_DIRECTORY_NAME


@contextmanager
def single_instance(directory: Path) -> Iterator[QFileSystemWatcher | None]:
    try:
        directory.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        raise InstanceStartupError(f"无法访问启动锁目录：{directory}") from error

    lock_path = directory / "instance.lock"
    lock = QLockFile(str(lock_path))
    lock.setStaleLockTime(0)  # A live session can legitimately last for days.
    activation_file = directory / "activate-window"
    if not lock.tryLock(0):
        if lock.error() != QLockFile.LockError.LockFailedError:
            raise InstanceStartupError(f"无法创建启动锁：{lock_path}")
        if os.name == "nt":
            from ctypes import windll

            pid, _, _ = lock.getLockInfo()
            if pid > 0:
                # Pass the foreground permission of the user's second launch.
                windll.user32.AllowSetForegroundWindow(pid)
        try:
            activation_file.touch()
        except OSError:
            logger.warning("Could not notify the existing window", exc_info=True)
        yield None
        return

    try:
        try:
            activation_file.touch()
        except OSError as error:
            raise InstanceStartupError(f"无法创建窗口通知文件：{activation_file}") from error
        watcher = QFileSystemWatcher()
        if not watcher.addPath(str(activation_file)):
            raise InstanceStartupError(f"无法监听窗口通知文件：{activation_file}")
        yield watcher
    finally:
        lock.unlock()


def activate_window(window: QWidget) -> None:
    if window.isMinimized():
        window.setWindowState(window.windowState() & ~Qt.WindowState.WindowMinimized)
    window.show()
    target = QApplication.activeModalWidget() or window
    target.raise_()
    target.activateWindow()
