"""Stub: written after the tests (test_t8b_hourly_route.py) were seen failing."""

HOURLY_DATASET = None
TOLERANCE = None


def hourly_request(year, month):
    raise NotImplementedError


def aggregate(src, out, year, month):
    raise NotImplementedError


def compare_routes(derived_zip, daily_h5):
    raise NotImplementedError


def pull_month_hourly(*args, **kwargs):
    raise NotImplementedError
