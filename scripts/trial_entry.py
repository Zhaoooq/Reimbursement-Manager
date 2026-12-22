"""Optional, isolated onedir build. No production lock, archive or update check."""
import os
from pathlib import Path


if __name__ == "__main__":
    root = Path(os.environ["LOCALAPPDATA"]) / "BaoGo-Trial"
    os.environ["LOCALAPPDATA"] = str(root)
    from reimbursement_manager.app import main

    raise SystemExit(main(project_root=root, argv=[], trial=True))
