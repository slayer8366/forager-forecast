#!/usr/bin/env bash
# The pulls queue (dispatch 2026-10-26-pulls): one download at a time, in this order, each part
# stopping the queue when it stops itself. Started once, detached, by:
#   systemd-run --user --unit=forecast-pulls -p MemoryMax=2G -p MemorySwapMax=0 -p Nice=10 \
#     bash ~/.cache/forager-wt/t8b-build/scripts/pulls_queue.sh
# Part A runs from the t6b-rebuild worktree with its venv, Part B from this one with its venv. Since
# 2026-12-06 (reinstall) the venvs are each worktree's own .venv (uv sync), and the folder comes from
# forager_forecast.drive: FORECAST_DRIVE if set, else forecast-data/ on the drive forecast-data-b6. Daymet (Part B item 2) is not in the queue: a GET
# needs an Earthdata Login (checked 2026-10-26T12:40:57Z), so the dispatch says stop and report.
# The log is forecast-data/pulls/queue.log; PAUSE is forecast-data/PAUSE.
set -u
A=$HOME/.cache/forager-wt/t6b-rebuild
B=$HOME/.cache/forager-wt/t8b-build
FD=$("$B/.venv/bin/python" -I -c 'from forager_forecast.drive import DRIVE; print(DRIVE)') || exit 1
[ -d "$(dirname "$FD")" ] || { echo "drive not mounted: $(dirname "$FD")"; exit 1; }
LOG=$FD/pulls/queue.log
mkdir -p "$FD/pulls"
say() { echo "$(date -u +%FT%TZ) [queue] $*" | tee -a "$LOG"; }
say "start: A at $(git -C "$A" rev-parse --short HEAD), B at $(git -C "$B" rev-parse --short HEAD)"
cd "$A" && "$A/.venv/bin/python" -I scripts/t6b_pulls.py; code=$?
say "Part A exit $code"
if [ "$code" -ne 0 ]; then say "queue stopped after Part A"; exit "$code"; fi
# ERA5-Land by the hourly route since 2026-12-07 (owner): the daily-statistics route's queue left
# jobs accepted and unstarted for hours. Part A is skipped when every file verifies, so rerunning
# the whole queue is safe.
cd "$B" && "$B/.venv/bin/python" -I scripts/t8b_era5land_hourly_pull.py --workers 2; code=$?
say "Part B (ERA5-Land, hourly route) exit $code"
say "queue end: exit $code"
exit "$code"
