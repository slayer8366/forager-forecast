"""T8b's ERA5-Land by the hourly route (owner, 2026-12-07: "Sure", to switching from the
daily-statistics route after the store left a daily-statistics job accepted and unstarted for
hours, as on 2026-10-10; docs/audits/2026-10-10-pnw-pilot-t1-report.md, "Queue decisions").

Hourly ``reanalysis-era5-land`` months are averaged to daily means by hourly_daily.daily_means, the
daily-statistics product's definition, and written beside the daily-statistics months. The two
routes are compared on 2014-10 under tolerances fixed here, before any comparison is run.
"""

import io
import json
import zipfile
from datetime import UTC, datetime

import h5py
import numpy as np
import pytest

from forager_forecast.t8b import cds_pull as cp
from forager_forecast.t8b import hourly_route as hr

LAT = np.array([49.5, 49.4, 49.3])
LON = np.array([-125.0, -124.9])
SHORT = {"volumetric_soil_water_layer_2": "swvl2", "soil_temperature_level_2": "stl2",
         "2m_temperature": "t2m", "2m_dewpoint_temperature": "d2m"}  # fmt: skip


def _epoch(y, m, d, h=0):
    return int(datetime(y, m, d, h, tzinfo=UTC).timestamp())


def _hourly_nc(path, year=2014, month=10, days=2, drop_last_hour=False, base=280.0):
    t = np.array([_epoch(year, month, d + 1, h) for d in range(days) for h in range(24)])
    if drop_last_hour:
        t = t[:-1]
    with h5py.File(path, "w") as f:
        vt = f.create_dataset("valid_time", data=t)
        vt.attrs["units"] = "seconds since 1970-01-01"
        f.create_dataset("latitude", data=LAT)
        f.create_dataset("longitude", data=LON)
        for i, short in enumerate(SHORT.values()):
            vals = (
                base
                + i
                + np.arange(len(t), dtype=np.float32)[:, None, None]
                * np.ones((1, len(LAT), len(LON)), dtype=np.float32)
            )
            f.create_dataset(short, data=vals.astype(np.float32))
    return t


def test_the_tolerances_are_fixed_before_any_comparison():
    assert hr.TOLERANCE == {"swvl2": 1e-4, "stl2": 0.01, "t2m": 0.01, "d2m": 0.01}


def test_the_hourly_request_is_the_daily_routes_month_box_and_variables_with_24_hours():
    r = hr.hourly_request(2015, 1)
    assert r["variable"] == cp.VARIABLES
    assert r["area"] == cp.AREA
    assert r["year"] == "2015" and r["month"] == "01"
    assert r["day"] == [f"{d:02d}" for d in range(1, 32)]
    assert r["time"] == [f"{h:02d}:00" for h in range(24)]
    assert r["data_format"] == "netcdf" and r["download_format"] == "unarchived"
    assert hr.HOURLY_DATASET == "reanalysis-era5-land"


def test_aggregate_takes_the_mean_of_each_days_24_hours(tmp_path):
    src = tmp_path / "h.nc"
    _hourly_nc(src)
    out = tmp_path / "d.h5"
    info = hr.aggregate(src, out, 2014, 10)
    with h5py.File(out) as f:
        assert list(f["valid_time"][:]) == [0, 1]
        assert f["valid_time"].attrs["units"] == "days since 2014-10-01 00:00:00"
        assert np.allclose(f["latitude"][:], LAT) and np.allclose(f["longitude"][:], LON)
        # t2m is the third variable: base 282 plus the hour index, so day 1 is 282 + 11.5.
        assert np.allclose(f["t2m"][0], 282 + 11.5) and np.allclose(f["t2m"][1], 282 + 35.5)
        assert set(SHORT.values()) <= set(f)
    assert info["days_incomplete"] == {s: 0 for s in SHORT.values()}


def test_a_day_missing_an_hour_is_nan_and_counted(tmp_path):
    src = tmp_path / "h.nc"
    _hourly_nc(src, drop_last_hour=True)
    out = tmp_path / "d.h5"
    info = hr.aggregate(src, out, 2014, 10)
    with h5py.File(out) as f:
        assert np.all(np.isfinite(f["t2m"][0])) and np.all(np.isnan(f["t2m"][1]))
    assert info["days_incomplete"]["t2m"] == 1


def test_aggregate_refuses_unexpected_time_units(tmp_path):
    src = tmp_path / "h.nc"
    _hourly_nc(src)
    with h5py.File(src, "a") as f:
        f["valid_time"].attrs["units"] = "hours since 1900-01-01"
    with pytest.raises(ValueError, match="time units"):
        hr.aggregate(src, tmp_path / "d.h5", 2014, 10)


def test_aggregate_reads_a_zip_of_one_file_per_variable(tmp_path):
    whole = tmp_path / "whole.nc"
    t = _hourly_nc(whole)
    z = tmp_path / "h.zip"
    with h5py.File(whole) as src, zipfile.ZipFile(z, "w") as zf:
        for short in SHORT.values():
            buf = io.BytesIO()
            with h5py.File(buf, "w") as one:
                one.create_dataset("valid_time", data=t).attrs["units"] = "seconds since 1970-01-01"
                one.create_dataset("latitude", data=LAT)
                one.create_dataset("longitude", data=LON)
                one.create_dataset(short, data=src[short][:])
            zf.writestr(f"{short}.nc", buf.getvalue())
    out = tmp_path / "d.h5"
    hr.aggregate(z, out, 2014, 10)
    with h5py.File(out) as f:
        assert np.allclose(f["t2m"][0], 282 + 11.5)


def _derived_zip(path, daily: dict):
    with zipfile.ZipFile(path, "w") as zf:
        for short, arr in daily.items():
            buf = io.BytesIO()
            with h5py.File(buf, "w") as one:
                vt = one.create_dataset("valid_time", data=np.arange(arr.shape[0]))
                vt.attrs["units"] = "days since 2014-10-01 00:00:00"
                one.create_dataset("latitude", data=LAT)
                one.create_dataset("longitude", data=LON)
                one.create_dataset(short, data=arr.astype(np.float32))
            zf.writestr(f"{short}_daily-mean.nc", buf.getvalue())


def test_compare_routes_passes_within_tolerance_and_fails_outside(tmp_path):
    src = tmp_path / "h.nc"
    _hourly_nc(src)
    daily = tmp_path / "d.h5"
    hr.aggregate(src, daily, 2014, 10)
    with h5py.File(daily) as f:
        same = {s: f[s][:] for s in SHORT.values()}
    _derived_zip(tmp_path / "ok.zip", same)
    good = hr.compare_routes(tmp_path / "ok.zip", daily)
    assert good["pass"] is True
    assert all(v["points"] == 2 * len(LAT) * len(LON) for v in good["variables"].values())

    off = dict(same)
    off["t2m"] = same["t2m"] + 0.02  # outside 0.01 K
    _derived_zip(tmp_path / "off.zip", off)
    bad = hr.compare_routes(tmp_path / "off.zip", daily)
    assert bad["pass"] is False and bad["variables"]["t2m"]["pass"] is False
    assert bad["variables"]["stl2"]["pass"] is True


def test_compare_routes_fails_when_nan_positions_differ(tmp_path):
    src = tmp_path / "h.nc"
    _hourly_nc(src)
    daily = tmp_path / "d.h5"
    hr.aggregate(src, daily, 2014, 10)
    with h5py.File(daily) as f:
        same = {s: f[s][:] for s in SHORT.values()}
    same["swvl2"] = same["swvl2"].copy()
    same["swvl2"][0, 0, 0] = np.nan
    _derived_zip(tmp_path / "nan.zip", same)
    out = hr.compare_routes(tmp_path / "nan.zip", daily)
    assert out["variables"]["swvl2"]["nan_positions_equal"] is False
    assert out["pass"] is False


class FakeApi:
    def __init__(self, payload: bytes):
        self.payload = payload
        self.submitted = []

    def jobs(self):
        return []

    def submit(self, dataset, request):
        self.submitted.append((dataset, request))
        return "job-1"

    def status(self, job):
        return "successful"

    def results(self, job):
        import hashlib

        md5 = hashlib.md5(self.payload).hexdigest()
        value = {"href": "https://x/h.nc", "file:size": len(self.payload), "file:checksum": md5}
        return {"asset": {"value": value}}


def _opener(payload):
    def opener(href):
        return io.BytesIO(payload)

    return opener


def _log():
    lines = []
    return lines, lines.append


def test_pull_month_hourly_downloads_checks_averages_records_and_deletes_the_hourly_file(
    tmp_path,
):
    hourly = tmp_path / "src.nc"
    _hourly_nc(hourly, year=2015, month=1)
    payload = hourly.read_bytes()
    api = FakeApi(payload)
    out = tmp_path / "era5land"
    lines, log = _log()
    rec = hr.pull_month_hourly(api, _opener(payload), 2015, 1, out, tmp_path, log,
                               lambda s: None, free_bytes=lambda r: 10**12)  # fmt: skip
    assert api.submitted[0][0] == "reanalysis-era5-land"
    daily = out / "era5land-2015-01.hourly-daily.h5"
    assert daily.is_file()
    assert not list(out.glob("*.hourly.nc*"))  # the hourly file is deleted once averaged
    saved = json.loads((out / "era5land-2015-01.hourly-daily.request.json").read_text())
    assert saved == rec
    assert rec["route"] == "hourly" and rec["dataset"] == "reanalysis-era5-land"
    assert rec["hourly_md5"] == rec["store_file_checksum"] and rec["checksum_match"] is True
    assert len(rec["hourly_sha256"]) == 64 and len(rec["daily_sha256"]) == 64
    assert rec["hourly_deleted"] is True


def test_a_month_the_daily_route_delivered_is_skipped(tmp_path):
    out = tmp_path / "era5land"
    out.mkdir()
    (out / "era5land-2014-10.nc").write_bytes(b"x")
    (out / "era5land-2014-10.request.json").write_text("{}")
    api = FakeApi(b"")
    lines, log = _log()
    assert hr.pull_month_hourly(api, _opener(b""), 2014, 10, out, tmp_path, log,
                                lambda s: None, free_bytes=lambda r: 10**12) is None  # fmt: skip
    assert api.submitted == [] and "daily-statistics route" in lines[-1]


def test_a_month_the_hourly_route_delivered_is_skipped_when_its_daily_file_matches(tmp_path):
    hourly = tmp_path / "src.nc"
    _hourly_nc(hourly, year=2015, month=2)
    payload = hourly.read_bytes()
    out = tmp_path / "era5land"
    lines, log = _log()
    hr.pull_month_hourly(FakeApi(payload), _opener(payload), 2015, 2, out, tmp_path, log,
                         lambda s: None, free_bytes=lambda r: 10**12)  # fmt: skip
    api = FakeApi(payload)
    assert hr.pull_month_hourly(api, _opener(payload), 2015, 2, out, tmp_path, log,
                                lambda s: None, free_bytes=lambda r: 10**12) is None  # fmt: skip
    assert api.submitted == []


def test_a_checksum_mismatch_stops_the_queue(tmp_path):
    hourly = tmp_path / "src.nc"
    _hourly_nc(hourly, year=2015, month=3)
    payload = hourly.read_bytes()
    lines, log = _log()
    with pytest.raises(cp.ChecksumMismatch):
        hr.pull_month_hourly(FakeApi(payload), _opener(payload[:-1] + b"!"), 2015, 3,
                             tmp_path / "o", tmp_path, log, lambda s: None,
                             free_bytes=lambda r: 10**12)  # fmt: skip


def test_the_recheck_pulls_a_delivered_month_again_under_its_own_name(tmp_path):
    out = tmp_path / "era5land"
    out.mkdir()
    (out / "era5land-2014-10.nc").write_bytes(b"x")
    (out / "era5land-2014-10.request.json").write_text("{}")
    hourly = tmp_path / "src.nc"
    _hourly_nc(hourly)
    payload = hourly.read_bytes()
    api = FakeApi(payload)
    lines, log = _log()
    rec = hr.pull_month_hourly(api, _opener(payload), 2014, 10, out, tmp_path, log,
                               lambda s: None, free_bytes=lambda r: 10**12,
                               recheck=True)  # fmt: skip
    assert rec is not None and (out / "era5land-2014-10.hourly-recheck.h5").is_file()


class OutageApi(FakeApi):
    """Answers 500 for the first ``outages`` status calls, then succeeds."""

    def __init__(self, payload, outages):
        super().__init__(payload)
        self.outages = outages

    def status(self, job):
        if self.outages:
            self.outages -= 1
            raise OSError('HTTP 500 for GET /retrieve/v1/jobs/x: {"type":"internal server error"}')
        return "successful"


def test_a_store_outage_is_waited_out_without_using_up_the_attempts(tmp_path):
    """2026-12-08 12:57-13:29Z the store answered 500 and 503; three attempts a minute or two
    apart stopped the queue for 15 hours. Server errors and name-resolution failures now wait,
    with growing pauses, up to hr.TRANSIENT_WAIT seconds in all."""
    hourly = tmp_path / "src.nc"
    _hourly_nc(hourly, year=2018, month=5)
    payload = hourly.read_bytes()
    slept = []
    lines, log = _log()
    rec = hr.pull_month_hourly(OutageApi(payload, 5), _opener(payload), 2018, 5,
                               tmp_path / "o", tmp_path, log, slept.append,
                               free_bytes=lambda r: 10**12)  # fmt: skip
    assert rec is not None and rec["attempts"] == 1
    assert sum(slept) >= 5 * 60  # waited between the outage replies


def test_an_outage_longer_than_the_wait_stops_the_queue(tmp_path):
    hourly = tmp_path / "src.nc"
    _hourly_nc(hourly, year=2018, month=6)
    payload = hourly.read_bytes()
    lines, log = _log()
    with pytest.raises(cp.QueueStop, match="outage"):
        hr.pull_month_hourly(OutageApi(payload, 10**6), _opener(payload), 2018, 6,
                             tmp_path / "o", tmp_path, log, lambda s: None,
                             free_bytes=lambda r: 10**12)  # fmt: skip


def test_transient_errors_are_server_errors_and_network_failures_only():
    import urllib.error

    assert hr.is_transient(OSError("HTTP 503 for GET /x: unavailable"))
    assert hr.is_transient(urllib.error.URLError(OSError(-3, "name resolution")))
    assert hr.is_transient(TimeoutError("timed out"))
    assert not hr.is_transient(OSError("HTTP 404 for GET /x"))
    assert not hr.is_transient(cp.JobFailed("job x: failed"))
