"""T8b's ERA5-Land by the hourly route: hourly ``reanalysis-era5-land`` months averaged to daily.

The owner, 2026-12-07, "Sure": the daily-statistics route (cds_pull) left its 2015-01 job accepted
and unstarted for hours, as it did on 2026-10-10 (docs/audits/2026-10-10-pnw-pilot-t1-report.md,
"Queue decisions"), when the hourly dataset's own queue carried the PNW pull at about 10 months an
hour. Each month here is the daily route's month, box and four variables with all 24 hours; it is
checked against the store's size and MD5 like the daily route's, averaged by
hourly_daily.daily_means (the daily-statistics product's definition: the mean of the 24 UTC hours
00:00 to 23:00, NaN for a day with any hour missing), written as
``era5land-YYYY-MM.hourly-daily.h5`` with the daily files' variable names, units and grid, and the
hourly file is deleted, its MD5 and sha256 kept in the request record.

Months the daily route delivered (2014-10 to 2014-12) are skipped. ``recheck=True`` pulls such a
month again as ``era5land-YYYY-MM.hourly-recheck.h5`` for the route agreement check,
``compare_routes``, under TOLERANCE, fixed in 219dc51 before any comparison was run.
"""

import io
import json
import time
import zipfile
from datetime import UTC, date, datetime
from pathlib import Path

import h5py
import numpy as np

from forager_forecast.hourly_daily import daily_means
from forager_forecast.t8b import cds_pull as cp

HOURLY_DATASET = "reanalysis-era5-land"
SHORT = {
    "volumetric_soil_water_layer_2": "swvl2",
    "soil_temperature_level_2": "stl2",
    "2m_temperature": "t2m",
    "2m_dewpoint_temperature": "d2m",
}
UNITS = {"swvl2": "m**3 m**-3", "stl2": "K", "t2m": "K", "d2m": "K"}
# Fixed in 219dc51 before any comparison: the largest difference allowed between the two routes'
# daily means at a point, per variable.
TOLERANCE = {"swvl2": 1e-4, "stl2": 0.01, "t2m": 0.01, "d2m": 0.01}
EPOCH_UNITS = "seconds since 1970-01-01"
DISPATCH = (
    "docs/dispatch/2026-10-26-pulls.md, Part B item 3, by the hourly route (owner, 2026-12-07)"
)


def hourly_request(year: int, month: int) -> dict:
    return {
        "variable": list(cp.VARIABLES),
        "year": str(year),
        "month": f"{month:02d}",
        "day": [f"{d:02d}" for d in range(1, 32)],
        "time": [f"{h:02d}:00" for h in range(24)],
        "data_format": "netcdf",
        "download_format": "unarchived",
        "area": list(cp.AREA),
    }


def _text(v) -> str:
    return v.decode() if isinstance(v, bytes) else str(v)


def _open_parts(src: Path) -> list:
    """The delivery as HDF5 files: one, or one per member if the store sent a zip."""
    if zipfile.is_zipfile(src):
        with zipfile.ZipFile(src) as z:
            return [h5py.File(io.BytesIO(z.read(i))) for i in z.infolist() if not i.is_dir()]
    return [h5py.File(src)]


def aggregate(src: Path, out: Path, year: int, month: int) -> dict:
    """Hourly delivery -> daily means file. Returns the days and the incomplete-day counts."""
    parts = _open_parts(Path(src))
    try:
        found, lat, lon, days = {}, None, None, None
        for f in parts:
            tname = "valid_time" if "valid_time" in f else "time"
            units = _text(f[tname].attrs.get("units", ""))
            if units != EPOCH_UNITS:
                raise ValueError(f"unexpected hourly time units {units!r}")
            t = f[tname][:].astype(np.int64)
            for short in SHORT.values():
                if short in f:
                    d, daily, inc = daily_means(t, f[short][:].astype(np.float64))
                    if days is not None and d != days:
                        raise ValueError(f"{short}: days differ between variables")
                    days = d
                    found[short] = (daily, inc)
            lat = f["latitude"][:] if lat is None else lat
            lon = f["longitude"][:] if lon is None else lon
        missing = [s for s in SHORT.values() if s not in found]
        if missing:
            raise ValueError(f"variables missing from the delivery: {missing}")
    finally:
        for f in parts:
            f.close()
    start = date(year, month, 1)
    out = Path(out)
    tmp = out.with_name(out.name + ".part")
    with h5py.File(tmp, "w") as o:
        vt = o.create_dataset("valid_time", data=np.array([(d - start).days for d in days]))
        vt.attrs["units"] = f"days since {start.isoformat()} 00:00:00"
        o.create_dataset("latitude", data=lat).attrs["units"] = "degrees_north"
        o.create_dataset("longitude", data=lon).attrs["units"] = "degrees_east"
        for short, (daily, _) in found.items():
            o.create_dataset(short, data=daily).attrs["units"] = UNITS[short]
        o.attrs["route"] = "hourly reanalysis-era5-land, mean of the 24 UTC hours"
    tmp.rename(out)
    return {
        "days": [d.isoformat() for d in days],
        "days_incomplete": {s: int(found[s][1]) for s in SHORT.values()},
    }


def _derived(path: Path) -> dict:
    out = {}
    with zipfile.ZipFile(path) as z:
        for i in z.infolist():
            with h5py.File(io.BytesIO(z.read(i))) as f:
                for short in SHORT.values():
                    if short in f:
                        out[short] = f[short][:].astype(np.float64)
                        out["latitude"] = f["latitude"][:]
                        out["longitude"] = f["longitude"][:]
    return out


def compare_routes(derived_zip: Path, daily_h5: Path) -> dict:
    """The daily route's month against the hourly route's, point by point, under TOLERANCE."""
    a = _derived(Path(derived_zip))
    with h5py.File(daily_h5) as f:
        b = {k: f[k][:] for k in [*SHORT.values(), "latitude", "longitude"]}
    grid = (
        a["latitude"].shape == b["latitude"].shape and a["longitude"].shape == b["longitude"].shape
    )
    grid = bool(grid and np.allclose(a["latitude"], b["latitude"]))
    grid = bool(grid and np.allclose(a["longitude"], b["longitude"]))
    result = {"grid_equal": grid, "tolerance": dict(TOLERANCE), "variables": {}}
    for short in SHORT.values():
        x, y = a[short], b[short]
        if x.shape != y.shape:
            result["variables"][short] = {"shape_equal": False, "pass": False}
            continue
        nan_equal = bool(np.array_equal(np.isnan(x), np.isnan(y)))
        both = np.isfinite(x) & np.isfinite(y)
        diff = np.abs(x[both] - y[both])
        largest = float(diff.max()) if diff.size else 0.0
        result["variables"][short] = {
            "shape_equal": True,
            "nan_positions_equal": nan_equal,
            "points": int(both.sum()),
            "largest_difference": largest,
            "mean_difference": float(diff.mean()) if diff.size else 0.0,
            "pass": bool(nan_equal and largest <= TOLERANCE[short]),
        }
    result["pass"] = grid and all(v["pass"] for v in result["variables"].values())
    return result


# 2026-12-08: the store answered 500 and 503 for about half an hour and three attempts a minute or
# two apart stopped the queue for 15 hours. A server error, a timeout or a name-resolution failure
# is now waited out, 5 minutes doubling to 30, up to 6 hours in all per month, without using up an
# attempt; past that the queue stops, as the dispatch's "network errors after the retries" says.
TRANSIENT_PAUSE = 300
TRANSIENT_PAUSE_MAX = 1800
TRANSIENT_WAIT = 6 * 3600


def is_transient(err: BaseException) -> bool:
    """A store outage or a network failure, as opposed to a refused or failed job."""
    if isinstance(err, cp.JobFailed):
        return False
    import re
    import urllib.error

    if isinstance(err, TimeoutError | urllib.error.URLError | ConnectionError):
        return True
    return bool(re.match(r"HTTP 5\d\d\b", str(err)))


def submit_or_adopt(api, request: dict) -> tuple[str, bool]:
    for job in api.jobs():
        if job.get("processID") != HOURLY_DATASET:
            continue
        if job.get("status") not in ("accepted", "running", "successful"):
            continue
        if cp.same_request(api.job_request(job["jobID"]), request):
            return job["jobID"], True
    return api.submit(HOURLY_DATASET, request), False


def pull_month_hourly(
    api,
    opener,
    year: int,
    month: int,
    out: Path,
    root: Path,
    log,
    sleep,
    free_bytes=None,
    attempts: int = 3,
    recheck: bool = False,
) -> dict | None:
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    base = f"era5land-{year}-{month:02d}"
    kind = "hourly-recheck" if recheck else "hourly-daily"
    daily, rec_path = out / f"{base}.{kind}.h5", out / f"{base}.{kind}.request.json"
    hourly = out / f"{base}.{kind}.hourly.nc"
    for stale in (hourly, out / f"{hourly.name}.part", out / f"{daily.name}.part"):
        stale.unlink(missing_ok=True)
    if not recheck and (out / f"{base}.nc").is_file() and (out / f"{base}.request.json").is_file():
        log(f"{base}: delivered by the daily-statistics route; skipped")
        return None
    if daily.is_file() and rec_path.is_file():
        rec = json.loads(rec_path.read_text())
        if cp._hash_file(daily, "sha256") == rec.get("daily_sha256"):
            log(f"{base} ({kind}): already here, sha256 matches its record; skipped")
            return None
    reason = cp.stop_reason(root, 0, free_bytes)
    if reason:
        raise cp.QueueStop(f"before {base}: {reason}")
    request = hourly_request(year, month)
    errors = []
    n, waited, pause = 0, 0, TRANSIENT_PAUSE
    while n < attempts:
        n += 1
        requested_at = datetime.now(UTC).isoformat(timespec="seconds")
        t0 = time.monotonic()
        try:
            job, adopted = submit_or_adopt(api, request)
            how = "adopted" if adopted else "submitted"
            log(f"{base} ({kind}): job {job} ({how}), attempt {n}")
            asset = cp.wait_for_asset(api, job, sleep)
            size, md5 = int(asset["file:size"]), cp.normal_md5(asset["file:checksum"])
            reason = cp.stop_reason(root, size, free_bytes)
            if reason:
                raise cp.QueueStop(f"before downloading {base}: {reason}")
            got = cp.download_checked(
                opener,
                asset["href"],
                hourly,
                size,
                md5,
                lambda still: cp.stop_reason(root, still, free_bytes),
            )
        except cp.QueueStop:
            raise
        except (cp.JobFailed, OSError) as err:
            if is_transient(err):
                if waited >= TRANSIENT_WAIT:
                    raise cp.QueueStop(f"{base} ({kind}): store or network outage longer than "
                                       f"{TRANSIENT_WAIT} s: {err!r}") from err  # fmt: skip
                log(f"{base} ({kind}): store or network unavailable ({err!r}); waiting {pause} s")
                sleep(pause)
                waited += pause
                pause = min(pause * 2, TRANSIENT_PAUSE_MAX)
                n -= 1  # an outage does not use up an attempt
                continue
            errors.append(repr(err))
            log(f"{base} ({kind}): attempt {n} failed: {err!r}")
            if n < attempts:
                sleep(60 * n)
            continue
        info = aggregate(hourly, daily, year, month)
        hourly.unlink()
        record = {
            "route": "hourly",
            "dataset": HOURLY_DATASET,
            "request": request,
            "requested_at_utc": requested_at,
            "seconds": round(time.monotonic() - t0, 1),
            "job": job,
            "adopted": adopted,
            "href": asset["href"],
            "store_file_size": size,
            "store_file_checksum": md5,
            "hourly_bytes": got["bytes"],
            "hourly_md5": got["md5"],
            "hourly_sha256": got["sha256"],
            "checksum_match": True,
            "hourly_deleted": True,
            "daily_file": daily.name,
            "daily_sha256": cp._hash_file(daily, "sha256"),
            "aggregation": "forager_forecast.hourly_daily.daily_means (mean of 24 UTC hours)",
            **info,
            "account": cp.ACCOUNT,
            "client": "forager_forecast.t8b.hourly_route (urllib, the store's retrieve API)",
            "attempts": n,
            "dispatch": DISPATCH,
            "rulings": ["D159 (2)", "D160 (4) B-pull-start", "owner 2026-12-07: hourly route"],
        }
        rec_path.write_text(json.dumps(record, indent=2) + "\n")
        log(f"{base} ({kind}): verified, {got['bytes']} B hourly, MD5 {md5}; averaged and deleted")
        return record
    raise cp.QueueStop(f"{base} ({kind}): no verified delivery after {attempts}: {errors[-1]}")
