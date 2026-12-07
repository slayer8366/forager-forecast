"""Part B item 3 of the pulls queue by the hourly route (owner, 2026-12-07; t8b/hourly_route.py).

Run by scripts/pulls_queue.sh inside the detached unit, or alone from this repository's root:
    <venv>/bin/python scripts/t8b_era5land_hourly_pull.py [--workers 2]

1. The route check: 2014-10, already delivered by the daily-statistics route, is pulled again by the
   hourly route and compared point by point under hourly_route.TOLERANCE (fixed in 219dc51). The
   result is written to forecast-data/t8b/era5land/route-check-2014-10.json. A failure stops the
   queue before any other month is pulled.
2. Every other month, 2014-10 to 2025-12, ``--workers`` at a time (2, as on 2026-10-10; the store
   caps about 5 queued requests per user and dataset). Months the daily route delivered are skipped.

Exit 0: the check passed and every month is verified; 2: the queue stopped itself; 1: an error.
The reason is the last line of forecast-data/pulls/queue.log.
"""

import argparse
import json
import sys
import threading
import time
import traceback
from concurrent.futures import FIRST_EXCEPTION, ThreadPoolExecutor, wait
from datetime import UTC, datetime
from pathlib import Path

from forager_forecast.t8b import cds_pull as cp
from forager_forecast.t8b import hourly_route as hr

LOG = cp.FORECAST_DATA / "pulls" / "queue.log"
_lock = threading.Lock()


def log(msg: str) -> None:
    line = f"{datetime.now(UTC).isoformat(timespec='seconds')} [B-hourly] {msg}"
    with _lock:
        print(line, flush=True)
        LOG.parent.mkdir(parents=True, exist_ok=True)
        with open(LOG, "a") as f:
            f.write(line + "\n")


def route_check(api) -> bool:
    out = cp.OUT / "route-check-2014-10.json"
    if out.is_file() and json.loads(out.read_text()).get("pass") is True:
        log("route check 2014-10: passed before; not repeated")
        return True
    hr.pull_month_hourly(api, cp.http_opener, 2014, 10, cp.OUT, cp.FORECAST_DATA, log,
                         time.sleep, recheck=True)  # fmt: skip
    result = hr.compare_routes(cp.OUT / "era5land-2014-10.nc",
                               cp.OUT / "era5land-2014-10.hourly-recheck.h5")  # fmt: skip
    result["compared_at_utc"] = datetime.now(UTC).isoformat(timespec="seconds")
    out.write_text(json.dumps(result, indent=2) + "\n")
    worst = {k: v.get("largest_difference") for k, v in result["variables"].items()}
    log(f"route check 2014-10: {'PASS' if result['pass'] else 'FAIL'}; largest differences {worst}")
    return bool(result["pass"])


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--workers", type=int, default=2)
    args = p.parse_args()
    if not cp.FORECAST_DATA.is_dir():
        log(f"STOP: {cp.FORECAST_DATA} is not mounted")
        return 2
    url, key = cp.read_cdsapirc(Path.home() / ".cdsapirc")
    api = cp.HttpApi(url, key)
    todo = cp.months()
    try:
        if not route_check(api):
            log("STOP: the two routes disagree on 2014-10 beyond the tolerances; owner decides")
            return 2
        log(f"ERA5-Land hourly start: {len(todo)} months, {args.workers} at a time, out {cp.OUT}")
        done = []

        def one(ym):
            rec = hr.pull_month_hourly(api, cp.http_opener, *ym, cp.OUT, cp.FORECAST_DATA, log,
                                       time.sleep)  # fmt: skip
            with _lock:
                done.append(ym)
                n = len(done)
            log(f"[{n}/{len(todo)}] {ym[0]}-{ym[1]:02d} {'skipped' if rec is None else 'done'}")

        with ThreadPoolExecutor(args.workers) as pool:
            futures = [pool.submit(one, ym) for ym in todo]
            finished, _ = wait(futures, return_when=FIRST_EXCEPTION)
            failed = [f for f in finished if f.exception() is not None]
            if failed:
                for f in futures:
                    f.cancel()
                raise failed[0].exception()
    except cp.QueueStop as err:
        log(f"STOP in ERA5-Land hourly: {err}")
        return 2
    except Exception as err:  # noqa: BLE001  logged with its traceback's end, then the queue stops
        tail = " | ".join(traceback.format_exception(err)[-3:]).replace("\n", " ")
        log(f"ERROR in ERA5-Land hourly: {type(err).__name__}: {err} | {tail}")
        return 1
    log("ERA5-Land hourly end: all months verified")
    return 0


if __name__ == "__main__":
    sys.exit(main())
