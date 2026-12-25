from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest


PROJECT_ROOT = Path(__file__).resolve().parents[1]
SCRIPT_PATH = PROJECT_ROOT / "scripts" / "create_release.py"


@pytest.fixture
def release_script():
    spec = importlib.util.spec_from_file_location("create_release_for_test", SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def make_onedir(source: Path) -> None:
    (source / "BaoGo.exe").parent.mkdir(parents=True)
    (source / "BaoGo.exe").write_bytes(b"portable executable")
    (source / "_internal" / "reimbursement_manager" / "ui" / "styles").mkdir(
        parents=True
    )
    (source / "_internal" / "reimbursement_manager" / "ui" / "styles" / "base.qss").write_text(
        "QWidget {}", encoding="utf-8"
    )
    icon = source / "_internal/reimbursement_manager/ui/resources/icons/BaoGo.ico"
    icon.parent.mkdir(parents=True)
    icon.write_bytes(b"test icon")
    migrations = source / "_internal" / "reimbursement_manager" / "database" / "migrations"
    migrations.mkdir(parents=True)
    (migrations / "env.py").write_text("", encoding="utf-8")


def configure_paths(release_script, tmp_path: Path) -> Path:
    source = tmp_path / "dist" / "BaoGo"
    release_script.SOURCE_DIRECTORY = source
    release_script.RELEASE_DIRECTORY = tmp_path / "release"
    return source


def test_create_release_copies_complete_onedir_and_writes_versioned_readme(
    release_script, tmp_path: Path
) -> None:
    source = configure_paths(release_script, tmp_path)
    make_onedir(source)
    (source / "_internal" / "runtime.dll").write_bytes(b"runtime")

    destination = release_script.create_release()

    assert destination == tmp_path / "release" / release_script.release_name()
    assert (destination / "BaoGo.exe").read_bytes() == b"portable executable"
    assert (destination / "_internal" / "runtime.dll").is_file()
    readme = (destination / "README.txt").read_text(encoding="utf-8")
    assert release_script.__version__ in readme
    assert "%LOCALAPPDATA%\\ReimbursementManager\\data\\app.db" in readme
    assert "https://github.com/Zhaoooq/Reimbursement-Manager/releases/latest" in readme
    assert "BaoGo.exe" in readme


def test_create_release_blocks_trial_environment_even_with_old_production_build(
    release_script, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    make_onedir(configure_paths(release_script, tmp_path))
    monkeypatch.setenv("BAOGO_TRIAL_BUILD", "1")
    with pytest.raises(RuntimeError, match="trial build mode"):
        release_script.create_release()


def test_create_release_refuses_existing_versioned_directory(release_script, tmp_path: Path) -> None:
    source = configure_paths(release_script, tmp_path)
    make_onedir(source)
    destination = release_script.RELEASE_DIRECTORY / release_script.release_name()
    destination.mkdir(parents=True)

    with pytest.raises(FileExistsError, match="Delete it explicitly"):
        release_script.create_release()


@pytest.mark.parametrize("name", ["app.db", "app.db-wal", "BaoGo-Trial.exe", "ReimbursementManager.exe", "baogo.ini", ".env", "x.webp", "local.pyc", "test.lnk"])
def test_create_release_rejects_user_data_in_onedir(release_script, tmp_path: Path, name: str) -> None:
    source = configure_paths(release_script, tmp_path)
    make_onedir(source)
    (source / name).write_bytes(b"not a release artifact")

    with pytest.raises(RuntimeError, match="prohibited content"):
        release_script.create_release()

    assert not (release_script.RELEASE_DIRECTORY / release_script.release_name()).exists()


def test_separate_archives_for_users_and_legacy_clients(release_script, tmp_path: Path) -> None:
    from hashlib import sha256
    from zipfile import ZipFile

    make_onedir(configure_paths(release_script, tmp_path))
    directory = release_script.create_release()
    primary, bridge = release_script.create_archives(directory)
    for archive, name in ((primary, "BaoGo"), (bridge, "ReimbursementManager")):
        assert archive.name == f"{name}-{release_script.__version__}-win64.zip"
        assert Path(f"{archive}.sha256").read_text().strip() == sha256(archive.read_bytes()).hexdigest()
        with ZipFile(archive) as z:
            assert [p for p in z.namelist() if p.endswith(".exe")] == [f"{archive.stem}/{name}.exe"]
            assert z.read(f"{archive.stem}/{name}.exe") == b"portable executable"
    with pytest.raises(FileExistsError):
        release_script.create_archives(directory)
