"""FortyGuard Temperature API client — the project's primary data source.

Every call is **asynchronous**: you POST a job, get an `activity_id` back, then
poll `GET /v1/status/{activity_id}` until it reports `Completed` or `Failed`.
Nothing here returns data on the first request, so nothing here belongs on a
web request path — these are batch calls whose results we cache in Postgres.

Two endpoints matter to Sirocco:

  /v1/env_params   point query. Returns the full atmospheric + air-quality
                   context for one lat/lon over a time range: humidity,
                   precipitation, cloud cover, solar irradiance, and US-AQI
                   values for PM2.5, PM10, NO2, O3, SO2, CO plus CO2/methane.

  /v1/heatmap      area query. Returns GeoJSON temperature tiles over a polygon
                   at 60/80/100 m resolution — the hyperlocal heat surface.

Credit economics (measured against a live Hackathon key, not guessed)
---------------------------------------------------------------------
An `env_params` call costs **2,900 credits regardless of how much time it
covers**. A single hour costs the same as a full month. With a 2,000,000-credit
allowance that is ~689 calls, so the only sane strategy is to always request the
widest window the endpoint allows: `filter_type=4` returns 744 hourly records
(31 days) for one call's price. `month_window()` below exists to enforce that.

A measured quirk that shapes the pipeline: of everything `env_params` returns,
only `heat_index_celsius` is derived from the `temperature` you send. Wet-bulb,
apparent temperature, humidity and every air-quality value come from FortyGuard's
own model and are identical whether you pass 25 °C or 40 °C. So a single pull
with a nominal temperature harvests the complete pollution + humidity context,
and we pair it with real hyperlocal temperature from `/v1/heatmap` afterwards.

Docs: https://docs-api.fortyguard.com/docs
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import date, timedelta

import pandas as pd
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from ml.common.config import get_settings

# Jobs are queued server-side; heatmaps in particular have been observed taking
# many minutes. Connect fast, then wait patiently on the read.
CONNECT_TIMEOUT = 15
READ_TIMEOUT = 90
TIMEOUT = (CONNECT_TIMEOUT, READ_TIMEOUT)

# Polling: start tight for the quick point queries, back off for slow heatmaps.
POLL_INITIAL_SECONDS = 3.0
POLL_MAX_SECONDS = 20.0
POLL_BACKOFF = 1.4
DEFAULT_POLL_TIMEOUT = 900  # 15 min — heatmaps are genuinely this slow

# The archive opens on 2019-01-01; forecasts run 12 h past now. Outside that
# window the API answers 400, so we fail early with a clearer message.
ARCHIVE_START = date(2019, 1, 1)

# filter_type values, named so call sites read as English.
SINGLE_HOUR = 1
HOUR_RANGE = 2
SINGLE_DAY = 3
DAY_RANGE = 4  # <= 1 month; the only economical choice for backfill

CREDITS_PER_CALL = 2_900

# The air-quality and atmospheric fields we care about, mapped to the short
# names used everywhere else in the pipeline.
PARAM_RENAME = {
    "air_quality:idx": "aqi",
    "air_quality_pm2p5:idx": "aqi_pm25",
    "air_quality_pm10:idx": "aqi_pm10",
    "air_quality_no2:idx": "aqi_no2",
    "air_quality_o3:idx": "aqi_o3",
    "air_quality_so2:idx": "aqi_so2",
    "aqi_us_co": "aqi_co",
    "relative_humidity_percent": "humidity",
    "precipitation_mm": "precip_mm",
    "cloud_cover_octas": "cloud_octas",
    "wet_bulb_temperature_celsius": "wet_bulb_c",
    "apparent_temperature_celsius": "apparent_c",
    "heat_index_celsius": "heat_index_c",
    "methane_ppb": "methane_ppb",
    "co2_ppm": "co2_ppm",
}


class FortyGuardError(RuntimeError):
    """A job failed, timed out, or the API rejected the request."""


@dataclass(frozen=True)
class Job:
    """A submitted async job awaiting its result."""

    activity_id: str
    kind: str  # "env_params" | "heatmap", for logging only


def _make_session() -> requests.Session:
    session = requests.Session()
    retry = Retry(
        total=3,
        connect=3,
        read=3,
        backoff_factor=2,
        status_forcelist=(429, 500, 502, 503, 504),
        allowed_methods=frozenset(["GET", "POST"]),
    )
    session.mount("https://", HTTPAdapter(max_retries=retry, pool_maxsize=4))
    return session


_SESSION = _make_session()


def _headers() -> dict[str, str]:
    # Note the header name: `api-key`. Not `x-api-key`, not `Authorization` —
    # both of those return 401 with a misleading message.
    return {
        "api-key": get_settings().fortyguard_api_key,
        "Content-Type": "application/json",
    }


def _base() -> str:
    return get_settings().fortyguard_base_url.rstrip("/")


def _submit(path: str, payload: dict, kind: str) -> Job:
    response = _SESSION.post(
        f"{_base()}{path}", headers=_headers(), json=payload, timeout=TIMEOUT
    )
    if response.status_code >= 400:
        raise FortyGuardError(f"{kind} submit failed [{response.status_code}]: {response.text[:400]}")
    body = response.json()
    if body.get("error"):
        raise FortyGuardError(f"{kind} submit rejected: {body}")
    activity_id = body.get("data", {}).get("activity_id")
    if not activity_id:
        raise FortyGuardError(f"{kind} submit returned no activity_id: {body}")
    return Job(activity_id=activity_id, kind=kind)


def wait(job: Job, timeout_seconds: int = DEFAULT_POLL_TIMEOUT) -> dict:
    """Poll a job to completion and return its `result` payload.

    Backs off from 3 s toward 20 s so a fast point query returns promptly while
    a slow heatmap doesn't hammer the status endpoint for a quarter of an hour.
    """
    deadline = time.monotonic() + timeout_seconds
    delay = POLL_INITIAL_SECONDS
    last_status = "unknown"

    while time.monotonic() < deadline:
        time.sleep(delay)
        delay = min(delay * POLL_BACKOFF, POLL_MAX_SECONDS)

        response = _SESSION.get(
            f"{_base()}/v1/status/{job.activity_id}", headers=_headers(), timeout=TIMEOUT
        )
        if response.status_code >= 400:
            # Transient status errors are common while a job is spinning up.
            continue

        body = response.json()
        data = body.get("data", {})
        last_status = data.get("status", "unknown")

        if last_status == "Completed":
            return data.get("result", {})
        if last_status == "Failed":
            raise FortyGuardError(f"{job.kind} job {job.activity_id} failed: {body}")

    raise FortyGuardError(
        f"{job.kind} job {job.activity_id} still '{last_status}' after "
        f"{timeout_seconds}s. It may still finish — the activity_id is reusable."
    )


def _check_range(start: date, end: date | None) -> None:
    if start < ARCHIVE_START:
        raise FortyGuardError(f"start_date {start} precedes the archive start {ARCHIVE_START}")
    if end and end < start:
        raise FortyGuardError(f"end_date {end} precedes start_date {start}")


def submit_env_params(
    lat: float,
    lon: float,
    start: date,
    end: date | None = None,
    temperature_c: float = 25.0,
    analysis: list[str] | None = None,
) -> Job:
    """Submit a point query for atmospheric + air-quality context.

    Pass `end` to pull a whole month in one call — the cost is identical to a
    single hour, so a missing `end` is nearly always a mistake in backfill code.
    `temperature_c` only affects `heat_index_celsius`; leave it nominal unless
    you specifically want that field computed against a real reading.
    """
    _check_range(start, end)

    date_time: dict = {"start_date": start.isoformat()}
    if end and end != start:
        date_time["end_date"] = end.isoformat()
        date_time["filter_type"] = DAY_RANGE
    else:
        date_time["filter_type"] = SINGLE_DAY

    payload: dict = {
        "latitude": lat,
        "longitude": lon,
        "temperature": temperature_c,
        "date_time": date_time,
    }
    if analysis:
        payload["analysis"] = analysis
    return _submit("/v1/env_params", payload, "env_params")


def env_params_frame(result: dict) -> pd.DataFrame:
    """Flatten an `env_params` result into a tidy hourly frame.

    One row per timestamp, columns renamed to the pipeline's vocabulary. Solar
    irradiance is a single clear-sky triple for the window rather than a series,
    so it is broadcast across every row.
    """
    metadata = result.get("metadata", {})
    timestamps = metadata.get("timestamps", [])
    locations = result.get("locations", [])
    if not locations:
        return pd.DataFrame()

    location = locations[0]
    frame = pd.DataFrame({"ts": pd.to_datetime(timestamps, utc=True)})

    for raw_name, series in (location.get("parameters") or {}).items():
        column = PARAM_RENAME.get(raw_name, raw_name)
        # Guard against a parameter coming back shorter than the timestamp axis.
        if isinstance(series, list) and len(series) == len(frame):
            frame[column] = series

    frame["lat"] = location.get("lat")
    frame["lon"] = location.get("lon")
    frame["elevation_m"] = location.get("elevation")

    clear_sky = (location.get("solar_irradiance") or {}).get("clear_sky") or {}
    for key in ("ghi", "dni", "dhi"):
        if key in clear_sky:
            frame[f"solar_{key}"] = clear_sky[key]

    return frame


def fetch_env_params(
    lat: float,
    lon: float,
    start: date,
    end: date | None = None,
    temperature_c: float = 25.0,
    poll_timeout: int = 300,
) -> pd.DataFrame:
    """Submit, wait, and return the hourly frame. One call = 2,900 credits."""
    job = submit_env_params(lat, lon, start, end, temperature_c)
    return env_params_frame(wait(job, poll_timeout))


def month_window(start: date) -> tuple[date, date]:
    """The widest range one call may cover: `start` through <= 1 month later.

    The API caps `filter_type=4` at one month, so backfill walks the archive in
    these windows to extract maximum data per credit.
    """
    if start.month == 12:
        next_month = date(start.year + 1, 1, 1)
    else:
        next_month = date(start.year, start.month + 1, 1)
    return start, next_month - timedelta(days=1)


def submit_heatmap(
    polygon: dict,
    start: date,
    start_time: str | None = None,
    granularity: int = 100,
    analytic_type: str = "tcm",
    threshold: float | None = None,
    direction: str | None = None,
    end_time: str | None = None,
) -> Job:
    """Submit a hyperlocal temperature surface over a GeoJSON polygon.

    `granularity` is metres per tile: 60, 80 or 100. `analytic_type` selects the
    layer, and the non-default ones are where the interesting signal lives:

      tcm              temperature snapshot, °C per tile (default)
      time_of_measure  hour of day (0-23 UTC) when the peak temperature occurs
      exceedance       count of hours above `threshold`
      persistence      longest unbroken run of hours above `threshold`

    `exceedance` and `persistence` measure heat *duration*, which is what heat-
    health outcomes actually track — a brief spike and an eight-hour plateau are
    not the same exposure. `threshold` defaults to 30 °C, `direction` to "above".
    """
    if granularity not in (60, 80, 100):
        raise FortyGuardError(f"granularity must be 60, 80 or 100 m, got {granularity}")
    _check_range(start, None)

    date_time: dict = {"start_date": start.isoformat()}
    if start_time and end_time:
        date_time.update(start_time=start_time, end_time=end_time, filter_type=HOUR_RANGE)
    elif start_time:
        date_time.update(start_time=start_time, filter_type=SINGLE_HOUR)
    else:
        date_time["filter_type"] = SINGLE_DAY

    payload: dict = {
        "polygon_aoi": polygon,
        "date_time": date_time,
        "granularity": granularity,
        "analytic_type": analytic_type,
    }
    if threshold is not None:
        payload["threshold"] = threshold
    if direction is not None:
        payload["direction"] = direction
    return _submit("/v1/heatmap", payload, "heatmap")


def heatmap_tiles_frame(result: dict) -> pd.DataFrame:
    """Flatten heatmap `map_data` GeoJSON tiles into one row per tile.

    Each tile keeps its polygon geometry (for map rendering) alongside its
    centroid (for joining to point data) and value.
    """
    features = (result.get("map_data") or {}).get("features") or []
    rows = []
    for feature in features:
        properties = feature.get("properties") or {}
        geometry = feature.get("geometry") or {}
        coordinates = (geometry.get("coordinates") or [[]])[0]
        if coordinates:
            lons = [point[0] for point in coordinates]
            lats = [point[1] for point in coordinates]
            centroid_lon = sum(lons) / len(lons)
            centroid_lat = sum(lats) / len(lats)
        else:
            centroid_lon = centroid_lat = None
        rows.append(
            {
                "value": properties.get("value", properties.get("temperature")),
                "lat": centroid_lat,
                "lon": centroid_lon,
                "geometry": geometry,
                **{k: v for k, v in properties.items() if k not in ("value", "temperature")},
            }
        )
    return pd.DataFrame(rows)


def credits_used() -> dict:
    """Current credit consumption. Free to call — use it to guard backfills."""
    response = _SESSION.post(
        f"{_base()}/v1/system/fetch-api-key-usage",
        json={"api_key": get_settings().fortyguard_api_key},
        timeout=TIMEOUT,
    )
    response.raise_for_status()
    return response.json().get("credit_summary", {})


def calls_remaining() -> int:
    """How many more `env_params` calls the remaining credits will buy."""
    return int(credits_used().get("cycle_remaining_credits", 0)) // CREDITS_PER_CALL
