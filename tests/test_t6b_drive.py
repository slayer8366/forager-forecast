"""The flash drive's path is one setting (dispatch 2026-10-25-t6b-rebuild-check, item 1).

T6b's store is now the ``forecast-data`` folder on the drive labelled ``forager-storage``, at
/run/media/zynergy-labs/forager-storage/forecast-data (dispatch 2026-10-26-t6b-drive-move; the
57 GB flash drive is gone). Every script that runs reads the drive's path from
``forager_forecast.drive``; no script or module under src/ names a mount itself.
"""

import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
OLD_UUID = "2ebd084f-5fdd-4730-8cef-96b267723190"
SETTING = ROOT / "src" / "forager_forecast" / "drive.py"
# Every script that read the old mount at t6b-progress-save 621421b (git grep for its UUID).
SCRIPTS = ("t6b_run", "t6b_fetch_sources", "t6b_fetch_scanfi_layers", "pnw_build", "pnw_checks")


def test_the_setting_defaults_to_the_forecast_folder_on_the_b6_drive():
    """After the 2026-12-05 reinstall the user is brandon and forager-storage is gone. The
    231 GB drive that held the 2026-12-04 backup was reformatted ext4, label forecast-data-b6
    (UUID 0a434cd3...), on the owner's word; the backup is kept at its root."""
    from forager_forecast.drive import DEFAULT_DRIVE

    assert DEFAULT_DRIVE == Path("/run/media/brandon/forecast-data-b6/forecast-data")


def test_the_environment_overrides_the_default(monkeypatch):
    import forager_forecast.drive as drive

    monkeypatch.setenv("FORECAST_DRIVE", "/somewhere/else/forecast-data")
    assert drive.resolve() == Path("/somewhere/else/forecast-data")
    monkeypatch.delenv("FORECAST_DRIVE")
    assert drive.resolve() == drive.DEFAULT_DRIVE


def test_the_manifest_copy_goes_to_the_restored_home_folder():
    path = ROOT / "scripts" / "t6b_run.py"
    spec = importlib.util.spec_from_file_location("t6b_run_copy_check", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod.MANIFEST_COPY_DIR == Path.home() / "Zynergy" / "forecast-data" / "t6b"


def test_no_code_that_runs_names_the_old_drive_or_any_mount_but_the_setting():
    hits = []
    for path in sorted([*(ROOT / "scripts").rglob("*"), *(ROOT / "src").rglob("*.py")]):
        if not path.is_file() or path == SETTING or "__pycache__" in path.parts:
            continue
        text = path.read_text(errors="replace")
        if OLD_UUID in text or "/run/media/" in text:
            hits.append(str(path.relative_to(ROOT)))
    assert hits == []


@pytest.mark.parametrize("name", SCRIPTS)
def test_each_script_takes_the_drive_from_the_setting(name):
    from forager_forecast.drive import DRIVE

    spec = importlib.util.spec_from_file_location(f"{name}_drive_check", ROOT / "scripts" /
                                                  f"{name}.py")  # fmt: skip
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod.DRIVE == DRIVE
    if hasattr(mod, "T6B"):
        assert mod.T6B == DRIVE / "t6b"
