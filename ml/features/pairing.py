"""Fuse FortyGuard context with LAQN ground truth into one analysis table.

This is where Sirocco's central claim becomes testable. Each row is one
anchor-hour carrying both halves of the compound risk:

  from FortyGuard   wet-bulb, humidity, cloud, solar irradiance, and its own
                    (coarse) modelled air quality
  from LAQN         measured O3 / PM2.5 / NO2 / PM10 at a real sensor
  from the site     its exposure rank — kerbside through suburban

Holding both lets us ask the question the product rests on: *does pollution do
more damage on hot hours than the same concentration does on cool ones?* The
interaction analysis in `ml/analysis/` is fitted on the output of this module.

One deliberate asymmetry. FortyGuard's air-quality columns are kept alongside
LAQN's rather than dropped, because comparing them is itself a finding: the gap
between modelled and measured pollution at a kerbside site is the quantitative
case for why a hyperlocal product needs ground sensors at all.
"""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parents[2]
GRID_FILE = PROJECT_ROOT / "london.json"
DATA_DIR = PROJECT_ROOT / "data" / "anchors"

# LAQN reports concentrations in ug/m3; FortyGuard reports US-AQI indices. They
# are different units on different scales and must never be silently mixed, so
# measured columns carry an explicit suffix.
MEASURED_SUFFIX = "_obs"

# Hours below this solar elevation proxy contribute little to photochemistry.
# Used to flag daytime rows, since heat-ozone coupling is a daylight phenomenon.
DAYLIGHT_GHI_THRESHOLD = 20.0


def load_grid() -> dict:
    return json.loads(GRID_FILE.read_text(encoding="utf-8"))


def _read_all(site_code: str, prefix: str) -> pd.DataFrame:
    directory = DATA_DIR / site_code
    if not directory.exists():
        return pd.DataFrame()
    frames = [pd.read_parquet(path) for path in sorted(directory.glob(f"{prefix}_*.parquet"))]
    if not frames:
        return pd.DataFrame()
    frame = pd.concat(frames, ignore_index=True)
    if "ts" in frame:
        frame["ts"] = pd.to_datetime(frame["ts"], utc=True)
        frame = frame.drop_duplicates(subset=["ts"]).sort_values("ts")
    return frame.reset_index(drop=True)


def load_anchor(anchor: dict) -> pd.DataFrame:
    """One anchor's paired hourly table, or empty if either half is missing.

    An inner join on purpose: a row without both halves cannot speak to the
    interaction, and carrying it forward would only dilute the fit.
    """
    site_code = anchor["site_code"]
    context = _read_all(site_code, "env")
    observed = _read_all(site_code, "laqn")
    if context.empty or observed.empty:
        return pd.DataFrame()

    # Suffix the measured pollutants so they can never be confused with
    # FortyGuard's modelled AQI columns.
    rename = {
        column: f"{column}{MEASURED_SUFFIX}"
        for column in observed.columns
        if column not in ("ts", "site_code")
    }
    observed = observed.rename(columns=rename)

    merged = context.merge(
        observed.drop(columns=["site_code"], errors="ignore"), on="ts", how="inner"
    )
    if merged.empty:
        return merged

    merged["site_code"] = site_code
    merged["site_type"] = anchor["site_type"]
    merged["exposure_rank"] = anchor["exposure_rank"]
    merged["borough"] = anchor.get("borough", "")
    return merged


def add_time_features(frame: pd.DataFrame) -> pd.DataFrame:
    """Calendar and daylight features the interaction fit conditions on."""
    if frame.empty:
        return frame
    timestamps = frame["ts"].dt
    frame["hour"] = timestamps.hour
    frame["month"] = timestamps.month
    frame["dayofweek"] = timestamps.dayofweek
    frame["is_weekend"] = frame["dayofweek"] >= 5

    # Meteorological season, which governs both ozone chemistry and the
    # population's heat acclimatisation.
    frame["season"] = frame["month"] % 12 // 3
    frame["season"] = frame["season"].map({0: "winter", 1: "spring", 2: "summer", 3: "autumn"})

    if "solar_ghi" in frame:
        frame["is_daylight"] = frame["solar_ghi"] > DAYLIGHT_GHI_THRESHOLD
    return frame


def build_panel(anchors: list[dict] | None = None) -> pd.DataFrame:
    """The full anchor panel — every site's paired hours stacked together."""
    grid = load_grid()
    anchors = anchors or grid["anchors"]

    frames = [load_anchor(anchor) for anchor in anchors]
    frames = [frame for frame in frames if not frame.empty]
    if not frames:
        return pd.DataFrame()

    panel = pd.concat(frames, ignore_index=True)
    panel = add_time_features(panel)
    return panel.sort_values(["site_code", "ts"]).reset_index(drop=True)


def coverage_report(panel: pd.DataFrame) -> pd.DataFrame:
    """Per-site row counts and completeness, to see what the fit actually has.

    Worth printing before trusting any result: ozone exists at only 19 of the
    network's sites, so an analysis that looks city-wide may rest on far fewer
    stations than the anchor count suggests.
    """
    if panel.empty:
        return pd.DataFrame()

    measured = [column for column in panel.columns if column.endswith(MEASURED_SUFFIX)]
    rows = []
    for site_code, group in panel.groupby("site_code"):
        row = {
            "site_code": site_code,
            "site_type": group["site_type"].iloc[0],
            "hours": len(group),
            "from": group["ts"].min(),
            "to": group["ts"].max(),
        }
        for column in measured:
            row[column] = int(group[column].notna().sum())
        rows.append(row)
    return pd.DataFrame(rows).sort_values("hours", ascending=False).reset_index(drop=True)
