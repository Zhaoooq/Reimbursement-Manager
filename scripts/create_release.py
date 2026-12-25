"""Create a versioned Portable Windows release from an existing onedir build."""

from __future__ import annotations

import hashlib
import os
import zipfile
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time


PROJECT_ROOT = Path(__file__).resolve().parents[1]
SOURCE_DIRECTORY = PROJECT_ROOT / "dist" / "BaoGo"
RELEASE_DIRECTORY = PROJECT_ROOT / "release"
PLATFORM_NAME = "win64"

# The release script is deliberately runnable as ``python scripts/create_release.py``
# without requiring an installed development package.
sys.path.insert(0, str(PROJECT_ROOT / "src"))
from reimbursement_manager.config.portable import (
    APP_NAME, BUNDLED_ICON, EXECUTABLE_NAME, LEGACY_EXECUTABLE, LEGACY_NAME,
)
from reimbursement_manager.version import __version__


def release_name(version: str = __version__) -> str:
    """Return the portable directory name for one application version."""
    return f"{APP_NAME}-{version}-{PLATFORM_NAME}"


def build_readme(version: str = __version__) -> str:
    """Return the UTF-8 user-facing release instructions."""
    return f"""豹销 BaoGo
版本：{version}

这是 Windows 便携版。手动安装请使用 BaoGo-{version}-{PLATFORM_NAME}.zip，旧名压缩包仅用于自动更新。

如何启动
双击 BaoGo.exe 即可启动。
再次双击会唤回已打开的窗口。
不需要安装 Python、VS Code 或开发环境。

从旧版升级
可在旧版的“设置 → 应用更新”检查更新。手动升级时请先退出旧版，将 ZIP 完整解压到新目录，
保留同级的 _internal 文件夹，再运行 BaoGo.exe。
本包沿用正式版的数据与设置，独立试用版的数据不会自动导入。
如需新版图标，可点击“设置与备份 → 关于豹销 → 创建 BaoGo 桌面快捷方式”。
已有快捷方式与任务栏固定项会保留。如固定图标仍旧，可手动从新快捷方式重新固定。

软件数据库
默认保存在：
%LOCALAPPDATA%\\ReimbursementManager\\data\\app.db

程序目录和用户数据库是分离的。删除 Portable 程序目录不会自动删除数据库。

报销附件
图片、PDF、合并支付截图等报销附件保存在软件中配置的归档目录，而不是程序目录。

备份与恢复
点击齿轮，在“设置与备份”中备份或恢复数据库。
数据库备份不包含报销附件。若需完整备份，请同时备份：
1. 数据库备份文件
2. 实际报销附件归档目录

恢复数据库会替换当前数据库；系统会在恢复前自动备份当前数据库。恢复不会恢复图片、PDF 等附件文件。

自动更新
启动后会自动检查新版本。收到提醒时可选择“立即更新”或“稍后”，也可在“设置与备份 → 应用更新”中手动检查。
更新会下载完整程序包，并在重启后替换程序目录；数据库与报销附件不受影响。
官方发布页 https://github.com/Zhaoooq/Reimbursement-Manager/releases/latest

Portable 说明
可以把整个 BaoGo-{version}-{PLATFORM_NAME} 目录复制到其他位置。
但用户业务数据仍保存在 LocalAppData 和用户附件归档目录，因此复制程序目录不等于复制全部用户数据。
"""


def _assert_required_files(directory: Path) -> None:
    required_paths = (
        directory / EXECUTABLE_NAME,
        directory / BUNDLED_ICON,
        directory / "README.txt",
        directory
        / "_internal"
        / "reimbursement_manager"
        / "ui"
        / "styles"
        / "base.qss",
        directory
        / "_internal"
        / "reimbursement_manager"
        / "database"
        / "migrations"
        / "env.py",
    )
    missing = [str(path.relative_to(directory)) for path in required_paths if not path.is_file()]
    if missing:
        raise RuntimeError(f"Release verification failed; required files are missing: {', '.join(missing)}")


def _assert_no_user_data(directory: Path) -> None:
    prohibited_suffixes = {
        ".pyc", ".lnk", ".db", ".db-shm", ".db-wal", ".sqlite", ".sqlite3", ".log", ".tmp",
        ".jpg", ".jpeg", ".png", ".pdf", ".webp", ".bmp", ".tif", ".tiff", ".heic", ".heif",
    }
    prohibited_directories = {"__pycache__", "sample", ".trash", "archive", "backups", "logs", "tests", "src", ".venv"}
    prohibited_files = {
        "pyproject.toml", "agents.md", "reimbursementmanager.spec",
        "baogo-trial.exe", "reimbursementmanager.exe", "baogo.ini", "trial_entry.py", ".env",
    }
    prohibited = []
    for path in directory.rglob("*"):
        relative_path = path.relative_to(directory)
        if any(part.lower() in prohibited_directories for part in relative_path.parts):
            prohibited.append(relative_path)
        elif path.is_file() and (
            (path.suffix.lower() == ".exe" and relative_path != Path(EXECUTABLE_NAME))
            or path.suffix.lower() in prohibited_suffixes
            or path.name.lower() in prohibited_files
        ):
            prohibited.append(relative_path)
    if prohibited:
        paths = ", ".join(str(path) for path in prohibited)
        raise RuntimeError(f"Release verification failed; prohibited content found: {paths}")


def _validate_release(directory: Path, version: str) -> None:
    _assert_required_files(directory)
    _assert_no_user_data(directory)
    readme = (directory / "README.txt").read_text(encoding="utf-8")
    if version not in readme:
        raise RuntimeError("Release verification failed; README version does not match the app version.")


def _restore_release_inheritance(directory: Path) -> None:
    """Make the staged release inherit the ACL of the release root on Windows."""
    try:
        subprocess.run(
            ["icacls", str(directory), "/reset", "/T", "/C"],
            check=True,
            capture_output=True,
            text=True,
            # icacls writes in the console code page, not in UTF-8.  Without an
            # explicit encoding the reader thread fails on Chinese output and the
            # failure is easy to miss.
            encoding="utf-8",
            errors="replace",
        )
    except (OSError, subprocess.CalledProcessError) as error:
        raise RuntimeError(
            "Release ACL reset failed; the staged release was not published."
        ) from error


def _publish(directory: Path, destination: Path) -> None:
    """Rename the staged directory into place, retrying while handles clear.

    A freshly written 125 MB tree is briefly held by the antivirus scanner, and
    a single ``os.replace`` then fails with WinError 5 even though nothing is
    actually wrong.
    """
    for attempt in range(5):
        try:
            directory.replace(destination)
            return
        except PermissionError:
            if attempt == 4:
                raise
            time.sleep(0.5 * (attempt + 1))


def create_release() -> Path:
    """Copy the verified onedir build into a new versioned release directory."""
    if os.environ.get("BAOGO_TRIAL_BUILD") == "1":
        raise RuntimeError("Cannot create a production release in trial build mode.")
    source_executable = SOURCE_DIRECTORY / EXECUTABLE_NAME
    if not source_executable.is_file():
        raise FileNotFoundError(f"PyInstaller onedir executable was not found: {source_executable}")

    destination = RELEASE_DIRECTORY / release_name()
    if destination.exists():
        raise FileExistsError(
            f"Release directory already exists: {destination}. Delete it explicitly before creating a new release."
        )

    RELEASE_DIRECTORY.mkdir(parents=True, exist_ok=True)
    temporary_directory = Path(
        tempfile.mkdtemp(prefix=f".{destination.name}.", dir=RELEASE_DIRECTORY)
    )
    try:
        shutil.copytree(SOURCE_DIRECTORY, temporary_directory, dirs_exist_ok=True)
        (temporary_directory / "README.txt").write_text(build_readme(), encoding="utf-8")
        _validate_release(temporary_directory, __version__)
        _restore_release_inheritance(temporary_directory)
        _publish(temporary_directory, destination)
    except Exception:
        shutil.rmtree(temporary_directory, ignore_errors=True)
        raise

    return destination


def create_archives(directory: Path) -> tuple[Path, Path]:
    """Ship a single BaoGo entry and an independent bridge for pre-0.3.2 clients."""
    _validate_release(directory, __version__)
    primary = Path(f"{directory}.zip")
    bridge = directory.parent / f"{LEGACY_NAME}-{__version__}-{PLATFORM_NAME}.zip"
    files = sorted(p for p in directory.rglob("*") if p.is_file())
    for archive in (primary, bridge):
        if archive.exists() or Path(f"{archive}.sha256").exists():
            raise FileExistsError(archive)
    for archive in (primary, bridge):
        with zipfile.ZipFile(archive, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as bundle:
            for path in files:
                relative = path.relative_to(directory)
                if archive == bridge and relative == Path(EXECUTABLE_NAME):
                    relative = Path(LEGACY_EXECUTABLE)
                bundle.write(path, Path(archive.stem) / relative)
        with archive.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        with Path(f"{archive}.sha256").open("xb") as checksum:
            checksum.write((digest + "\r\n").encode("ascii"))
    return primary, bridge


def main() -> int:
    """Check the frozen entry before packaging, even if a stale trial build was renamed."""
    from PyInstaller.archive.readers import CArchiveReader

    toc = CArchiveReader(str(SOURCE_DIRECTORY / EXECUTABLE_NAME)).toc
    if "build_entry" not in toc or "trial_entry" in toc:
        raise RuntimeError("Expected a production build, not a trial entry.")
    destination = create_release()
    print(f"Release created: {destination}")
    primary, bridge = create_archives(destination)
    print(f"Download: {primary}\nLegacy update only: {bridge}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
