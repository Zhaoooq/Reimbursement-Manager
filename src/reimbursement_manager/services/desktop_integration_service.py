from __future__ import annotations

import base64
import os
import subprocess
from collections.abc import Callable
from pathlib import Path

from reimbursement_manager.config.portable import BUNDLED_ICON, EXECUTABLE_NAME


class DesktopIntegrationError(OSError):
    """Raised when the operating system cannot open a desktop target."""


class DesktopIntegrationService:
    """Open local files and folders through the Windows shell."""

    def __init__(
        self, *, startfile: Callable[[str], None] | None = None
    ) -> None:
        self._startfile = startfile or getattr(os, "startfile", None)

    def open_file(self, path: Path) -> None:
        target = Path(path)
        if not target.is_file():
            raise FileNotFoundError(target)
        self._open(target)

    def open_folder(self, path: Path) -> None:
        target = Path(path)
        if not target.is_dir():
            raise FileNotFoundError(target)
        self._open(target)

    def _open(self, target: Path) -> None:
        if self._startfile is None:
            raise DesktopIntegrationError("Windows shell integration is unavailable.")
        try:
            self._startfile(str(target))
        except OSError as error:
            raise DesktopIntegrationError(f"Unable to open {target}.") from error


def create_baogo_shortcut(target: Path, *, desktop: Path | None = None) -> Path:
    """Create a new BaoGo link on request; never rewrite other links or pins."""
    executable = target / EXECUTABLE_NAME
    icon = target / BUNDLED_ICON
    if not executable.is_file() or not icon.is_file():
        raise DesktopIntegrationError("缺少 BaoGo 主程序或图标，请完整解压程序包。")

    def quote(path: Path, suffix: str = "") -> str:
        return "'" + str(path.absolute()).replace("'", "''") + suffix + "'"

    icon_location = quote(icon, ",0")
    folder = quote(desktop) if desktop else "[Environment]::GetFolderPath('DesktopDirectory')"
    # Use a unique temporary name and a non-overwriting move, even if another
    # application creates a shortcut while the Shell object is being saved.
    script = f"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$desktop = {folder}
if (-not [IO.Directory]::Exists($desktop)) {{ throw 'Desktop unavailable' }}
$link = Join-Path $desktop 'BaoGo.lnk'
if (Test-Path -LiteralPath $link) {{ Write-Output 'EXISTS'; exit 0 }}
$temp = Join-Path $desktop ([guid]::NewGuid().ToString() + '.lnk')
try {{
    $shortcut = (New-Object -ComObject WScript.Shell).CreateShortcut($temp)
    $shortcut.TargetPath = {quote(executable)}
    $shortcut.WorkingDirectory = {quote(target)}
    $shortcut.IconLocation = {icon_location}
    $shortcut.Description = 'BaoGo'
    $shortcut.Save()
    [IO.File]::Move($temp, $link)
    Write-Output $link
}} finally {{
    if ([IO.File]::Exists($temp)) {{ [IO.File]::Delete($temp) }}
}}
"""
    encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    try:
        result = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded],
            check=True, capture_output=True, text=True, encoding="utf-8", errors="replace",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), timeout=20,
        )
    except (OSError, subprocess.SubprocessError) as error:
        raise DesktopIntegrationError("无法创建快捷方式，请检查桌面写入权限。") from error
    path = result.stdout.strip()
    if path == "EXISTS":
        raise DesktopIntegrationError("桌面已有 BaoGo 快捷方式。请先核对并重命名旧快捷方式，再重试。")
    if not path or not Path(path).is_file():
        raise DesktopIntegrationError("未找到新建的桌面快捷方式。")
    return Path(path)
