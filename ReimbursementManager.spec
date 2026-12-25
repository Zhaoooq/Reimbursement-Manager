"""Relocatable PyInstaller configuration for the Windows onedir bundle."""

from __future__ import annotations

from pathlib import Path
import os
import runpy
import ssl


# PyInstaller executes specs without ``__file__``; SPECPATH is the directory
# containing this spec and remains valid after moving the project checkout.
PROJECT_ROOT = Path(SPECPATH).resolve()
SOURCE_ROOT = PROJECT_ROOT / "src"

# These are the source files loaded from disk by the frozen application.  Keep
# their bundle locations aligned with runtime_resources.py and theme.py.
datas = [
    (str(PROJECT_ROOT / "alembic.ini"), "."),
    (
        str(SOURCE_ROOT / "reimbursement_manager" / "ui" / "styles"),
        "reimbursement_manager/ui/styles",
    ),
    (
        str(SOURCE_ROOT / "reimbursement_manager" / "ui" / "resources"),
        "reimbursement_manager/ui/resources",
    ),
    # A checkout used for tests can contain .pyc files embedding the local path.
    *[
        (str(path), str(path.parent.relative_to(SOURCE_ROOT)))
        for path in (SOURCE_ROOT / "reimbursement_manager/database/migrations").rglob("*")
        if path.is_file() and path.suffix in {".py", ".mako"} and "__pycache__" not in path.parts
    ],
]

# Some Windows Python distributions patch ``ssl.py`` to distrust specific roots
# and load an extra PEM from the stdlib directory.  Frozen builds keep ``ssl.py``
# inside the bundle, so that file has to sit next to it or *every* TLS context
# fails to construct.  Harmless when the patched runtime is not in use.
_rejected_ca_bundle = Path(ssl.__file__).parent / "codex-rejected-cas.pem"
if _rejected_ca_bundle.is_file():
    datas.append((str(_rejected_ca_bundle), "."))

trial = os.environ.get("BAOGO_TRIAL_BUILD") == "1"
entry = "trial_entry.py" if trial else "build_entry.py"
app_name = "BaoGo-Trial" if trial else "BaoGo"
version_info = None
if os.name == "nt":
    from PyInstaller.utils.win32.versioninfo import (
        FixedFileInfo, StringFileInfo, StringStruct, StringTable,
        VarFileInfo, VarStruct, VSVersionInfo,
    )

    version = runpy.run_path(str(SOURCE_ROOT / "reimbursement_manager" / "version.py"))["__version__"]
    parts = tuple(int(part) for part in version.split(".")) + (0,)
    version_info = VSVersionInfo(
        ffi=FixedFileInfo(filevers=parts, prodvers=parts),
        kids=[
            StringFileInfo([StringTable("080404B0", [
                StringStruct("FileDescription", app_name),
                StringStruct("ProductName", app_name),
                StringStruct("InternalName", app_name),
                StringStruct("OriginalFilename", f"{app_name}.exe"),
                StringStruct("FileVersion", version),
                StringStruct("ProductVersion", version),
            ])]),
            VarFileInfo([VarStruct("Translation", [2052, 1200])]),
        ],
    )
a = Analysis(
    [str(PROJECT_ROOT / "scripts" / entry)],
    pathex=[str(SOURCE_ROOT)],
    binaries=[],
    datas=datas,
    hiddenimports=["logging.config"],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name=app_name,
    version=version_info,
    icon=str(SOURCE_ROOT / "reimbursement_manager" / "ui" / "resources" / "icons" / "BaoGo.ico"),
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name=app_name,
)
