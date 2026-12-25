"""Production entry point. Old shortcuts must open the same BaoGo process."""
from pathlib import Path
import subprocess
import sys

from reimbursement_manager.config.portable import EXECUTABLE_NAME, LEGACY_EXECUTABLE
from reimbursement_manager.updater import is_update_invocation


def start() -> int:
    current = Path(sys.executable)
    primary = current.with_name(EXECUTABLE_NAME)
    args = sys.argv[1:]
    if (current.name.casefold() == LEGACY_EXECUTABLE.casefold()
            and not is_update_invocation(args) and primary.is_file()):
        subprocess.Popen([str(primary), *args], cwd=primary.parent, close_fds=True)
        return 0
    from reimbursement_manager.app import main

    return main()


if __name__ == "__main__":
    raise SystemExit(start())
