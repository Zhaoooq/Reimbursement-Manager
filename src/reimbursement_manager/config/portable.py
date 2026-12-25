"""Windows distribution names. The existing application data root is independent."""
from pathlib import Path


APP_NAME = "BaoGo"
LEGACY_NAME = "ReimbursementManager"
EXECUTABLE_NAME = f"{APP_NAME}.exe"
LEGACY_EXECUTABLE = f"{LEGACY_NAME}.exe"
BUNDLED_ICON = Path("_internal/reimbursement_manager/ui/resources/icons/BaoGo.ico")


def program_executable(directory: Path) -> Path:
    """Prefer the normal entry, with fallback for a transition archive or rollback."""
    preferred = directory / EXECUTABLE_NAME
    legacy = directory / LEGACY_EXECUTABLE
    return legacy if not preferred.is_file() and legacy.is_file() else preferred
