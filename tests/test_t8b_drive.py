"""T8b's pulls read the forecast-data folder from the one setting, as T6b's do (2026-12-06).

After the 2026-12-05 reinstall the user is brandon and forager-storage is gone; the folder is
forecast-data/ on the drive labelled forecast-data-b6 unless FORECAST_DRIVE names another.
"""

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SETTING = ROOT / "src" / "forager_forecast" / "drive.py"


def test_the_era5land_pull_writes_under_the_setting():
    from forager_forecast.drive import DRIVE
    from forager_forecast.t8b import cds_pull

    assert cds_pull.FORECAST_DATA == DRIVE
    assert cds_pull.OUT == DRIVE / "t8b" / "era5land"


def test_the_queue_driver_takes_the_folder_from_the_setting():
    text = (ROOT / "scripts" / "pulls_queue.sh").read_text()
    assert "/run/media/" not in text
    assert "forager_forecast.drive" in text


def test_no_pull_code_names_a_mount_but_the_setting():
    names = ["src/forager_forecast/t8b/cds_pull.py", "scripts/t8b_era5land_pull.py",
             "scripts/pulls_queue.sh"]  # fmt: skip
    assert [n for n in names if "/run/media/" in (ROOT / n).read_text()] == []
