"""Fuse FortyGuard context with EPA ground truth into one analysis table.

This is where Sirocco's central claim becomes testable. Each row is one
anchor-hour carrying both halves of the compound risk:

  from FortyGuard   wet-bulb, humidity, cloud, solar irradiance, and its own
                    (coarse) modelled air quality
  from EPA          measured O3 / PM2.5 / NO2 / PM10 at a regulatory monitor
  from the monitor  its exposure rank — land use and location setting

Holding both lets us ask the question the product rests on: *does pollution do
more damage on hot hours than the same concentration does on cool ones?* The
interaction analysis in `ml/analysis/` is fitted on the output of this module.

Two deliberate choices
-----------------------
**FortyGuard's air-quality columns are kept alongside EPA's, not dropped.**
Comparing them is itself a finding: the gap between modelled and measured
pollution at a traffic-exposed monitor is the quantitative case for why a
hyperlocal product needs ground sensors at all.

**Everything is joined in UTC.** `env_params` returns UTC and EPA publishes
`Date GMT`/`Time GMT`, so both halves agree natively — but the `/v1/heatmap`
endpoint takes local time, and anything joining tiles to this panel must
convert. `local_hour` is materialised here so downstream code asking "which
hours are risky" never has to guess which convention a column is in. For
Phoenix that matters twice over: the hyperlocal temperature signal is
nocturnal, so an off-by-seven-hours error would point the product at exactly
the wrong half of the day.
"""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parents[2]
GRID_FILE = PROJECT_ROOT / "phoenix.json"
DATA_DIR = PROJECT_ROOT / "data" / "anchors"

# EPA reports concentrations in ug/m3; FortyGuard reports US-AQI indices. They
# are different units on different scales and must never be silently mixed, so
# measured columns carry an explicit suffix.
MEASURED_SUFFIX = "_obs"

MEASURED_SPECIES = ["o3", "pm25", "no2", "pm10"]

# Above this clear-sky GHI an hour counts as daylight. Heat-ozone coupling is a
# photochemical process, so daytime and night hours are analysed separately.
DAYLIGHT_GHI_THRESHOLD = 20.0


def load_grid() -> dict:
    return json.loads(GRID_FILE.read_text(encoding="utf-8"))


def _read_env(site_id: str) -> pd.DataFrame:
    """All purchased FortyGuard months for one anchor, concatenated."""
    directory = DATA_DIR / site_id
    if not directory.exists():
        return pd.DataFrame()
    frames = [pd.read_parquet(path) for path in sorted(directory.glob("env_*.parquet"))]
    if not frames:
        return pd.DataFrame()
    frame = pd.concat(frames, ignore_index=True)
    frame["ts"] = pd.to_datetime(frame["ts"], utc=True)
    return frame.drop_duplicates(subset=["ts"]).sort_values("ts").reset_index(drop=True)


def _read_observations(site_id: str) -> pd.DataFrame:
    """EPA measurements for one anchor. Written as a single file per monitor."""
    path = DATA_DIR / site_id / "epa_observations.parquet"
    if not path.exists():
        return pd.DataFrame()
    frame = pd.read_parquet(path)
    frame["ts"] = pd.to_datetime(frame["ts"], utc=True)
    return frame.drop_duplicates(subset=["ts"]).sort_values("ts").reset_index(drop=True)


def load_anchor(anchor: dict) -> pd.DataFrame:
    """One anchor's paired hourly table, or empty if either half is missing.

    An inner join on purpose: a row without both halves cannot speak to the
    interaction, and carrying it forward would only dilute the fit.
    """
    site_id = anchor["site_id"]
    context = _read_env(site_id)
    observed = _read_observations(site_id)
    if context.empty or observed.empty:
        return pd.DataFrame()

    # Suffix the measured pollutants so they can never be confused with
    # FortyGuard's modelled AQI columns.
    rename = {
        column: f"{column}{MEASURED_SUFFIX}"
        for column in observed.columns
        if column in MEASURED_SPECIES
    }
    observed = observed.rename(columns=rename)

    merged = context.merge(
        observed.drop(columns=["site_id"], errors="ignore"), on="ts", how="inner"
    )
    if merged.empty:
        return merged

    merged["site_id"] = site_id
    merged["site_name"] = anchor.get("name", site_id)
    merged["location_setting"] = anchor.get("location_setting", "")
    merged["land_use"] = anchor.get("land_use", "")
    merged["exposure_rank"] = anchor.get("exposure_rank", 0)
    return merged


def add_time_features(frame: pd.DataFrame, utc_offset_hours: int) -> pd.DataFrame:
    """Calendar and daylight features, with local time made explicit.

    `hour` stays UTC to match the timestamp index; `local_hour` is the one a
    human reads. Both are present because the analysis needs UTC for joins and
    local for interpretation, and conflating them is the single easiest way to
    publish a chart that is right about magnitude and wrong about time of day.
    """
    if frame.empty:
        return frame

    timestamps = frame["ts"].dt
    frame["hour"] = timestamps.hour
    frame["local_hour"] = (frame["hour"] + utc_offset_hours) % 24
    frame["month"] = timestamps.month
    frame["dayofweek"] = timestamps.dayofweek
    frame["is_weekend"] = frame["dayofweek"] >= 5

    # Meteorological season, which governs both ozone chemistry and the
    # population's heat acclimatisation.
    season_index = frame["month"] % 12 // 3
    frame["season"] = season_index.map(
        {0: "winter", 1: "spring", 2: "summer", 3: "autumn"}
    )

    if "solar_ghi" in frame:
        frame["is_daylight"] = frame["solar_ghi"] > DAYLIGHT_GHI_THRESHOLD
    return frame


def build_panel(anchors: list[dict] | None = None) -> pd.DataFrame:
    """The full anchor panel — every monitor's paired hours stacked together."""
    grid = load_grid()
    anchors = anchors or grid["anchors"]
    offset = grid["city"].get("utc_offset_hours", 0)

    frames = [load_anchor(anchor) for anchor in anchors]
    frames = [frame for frame in frames if not frame.empty]
    if not frames:
        return pd.DataFrame()

    panel = pd.concat(frames, ignore_index=True)
    panel = add_time_features(panel, offset)
    return panel.sort_values(["site_id", "ts"]).reset_index(drop=True)


def coverage_report(panel: pd.DataFrame) -> pd.DataFrame:
    """Per-monitor row counts and completeness, to see what the fit actually has.

    Worth printing before trusting any result. Ozone exists at fewer monitors
    than the anchor count suggests, so an analysis that looks metro-wide may
    rest on a much smaller set of stations than it appears to.
    """
    if panel.empty:
        return pd.DataFrame()

    measured = [c for c in panel.columns if c.endswith(MEASURED_SUFFIX)]
    rows = []
    for site_id, group in panel.groupby("site_id"):
        row = {
            "site_id": site_id,
            "name": group["site_name"].iloc[0],
            "setting": group["location_setting"].iloc[0],
            "hours": len(group),
            "from": group["ts"].min(),
            "to": group["ts"].max(),
        }
        for column in measured:
            row[column] = int(group[column].notna().sum())
        rows.append(row)

    return pd.DataFrame(rows).sort_values("hours", ascending=False).reset_index(drop=True)
