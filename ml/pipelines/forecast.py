"""Today's compound risk, including the hours that haven't happened yet.

The hackathon is built around FortyGuard's forward horizon, and this is where
Sirocco uses it. `env_params` returns the **full local day** for a location —
past hours as analysis, remaining hours as forecast — so asking at 03:00 local
yields roughly twenty hours of forward risk.

Measured boundaries, not assumed:

  today        returns 24 hourly rows spanning the local day          works
  tomorrow     job completes with status Failed                       rejected
  day after    400 at submit, `date_time.start_date` out of range     rejected

So the usable horizon is *the end of the current local day*, which shrinks as
the day goes on. That is worth stating plainly rather than advertising a flat
"12-hour forecast" the endpoint does not actually honour.

Why anchors rather than tiles
------------------------------
`/v1/heatmap` — the only source of the 100 m grid — has a one-day publication
lag: a request for today returns `Completed` with **zero features**, whether the
hour asked for is past or future, while yesterday returns a full surface. So the
forecast cannot be a tile surface today. It is computed at the 24 EPA monitor
anchors instead, which are real, named places a user can reason about.

Pollution here is FortyGuard's own AQI rather than EPA measurements, because EPA
publishes its archive months in arrears and cannot describe this afternoon. That
is a genuine downgrade in spatial detail — FortyGuard's air-quality field is
regional — and the export flags it so the UI never implies otherwise.
"""
from __future__ import annotations

import argparse
import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from ml.analysis import risk_index
from ml.clients import fortyguard
from ml.clients.fortyguard import FortyGuardError
from ml.common.thermo import dry_bulb_from_wet_bulb

PROJECT_ROOT = Path(__file__).resolve().parents[2]
GRID_FILE = PROJECT_ROOT / "phoenix.json"
EXPORT_DIR = PROJECT_ROOT / "web" / "public" / "surfaces"

# US AQI value treated as the top of the 0..1 pollution scale. 150 is the EPA
# "Unhealthy" breakpoint — the level at which advisories start applying to the
# general population, not only sensitive groups. Anchoring the scale to a
# published health threshold keeps it interpretable, rather than normalising to
# whatever the worst observed value happened to be.
AQI_SEVERE = 150.0

BATCH_PACING_SECONDS = 0.4


def load_grid() -> dict:
    return json.loads(GRID_FILE.read_text(encoding="utf-8"))


def aqi_pollution_score(*series) -> np.ndarray:
    """0..1 pollution load from US AQI indices — worst pollutant present.

    The maximum rather than a mean, matching `risk_index.pollution_score`:
    health risk is driven by the worst thing in the air, and averaging would let
    clean PM2.5 mask an ozone episode.
    """
    stacked = np.vstack(
        [np.clip(np.asarray(s, dtype=float) / AQI_SEVERE, 0.0, 1.0) for s in series]
    )
    all_nan = np.all(np.isnan(stacked), axis=0)
    safe = np.where(all_nan, -np.inf, stacked)
    return np.where(all_nan, np.nan, np.nanmax(safe, axis=0))


def fetch_anchor_day(anchor: dict, day: date) -> pd.DataFrame:
    """One anchor's full local day — past hours plus forecast."""
    frame = fortyguard.fetch_env_params(anchor["lat"], anchor["lon"], day)
    if frame.empty:
        return frame

    frame["site_id"] = anchor["site_id"]
    frame["name"] = anchor.get("name", anchor["site_id"])
    frame["location_setting"] = anchor.get("location_setting", "")
    return frame


def build(day: date, grid: dict) -> dict:
    """Compound risk at every anchor for the whole local day."""
    offset = grid["city"]["utc_offset_hours"]
    anchors = grid["anchors"]

    frames = []
    for anchor in anchors:
        try:
            frame = fetch_anchor_day(anchor, day)
        except FortyGuardError as exc:
            print(f"  ! {anchor['site_id']}: {exc}")
            continue
        if not frame.empty:
            frames.append(frame)
            print(f"  + {anchor['site_id']:12} {anchor.get('name','')[:28]:28} {len(frame)}h")

    if not frames:
        raise SystemExit("No anchor returned data — is the date within range?")

    panel = pd.concat(frames, ignore_index=True)
    panel["ts"] = pd.to_datetime(panel["ts"], utc=True)
    panel["local_hour"] = (panel["ts"].dt.hour + offset) % 24

    # Recover dry-bulb: env_params echoes back whatever temperature we sent, so
    # the real value has to come from inverting its wet-bulb and humidity.
    panel["temp_c"] = dry_bulb_from_wet_bulb(panel["wet_bulb_c"], panel["humidity"])

    panel["risk_heat"] = risk_index.heat_score(panel["wet_bulb_c"])
    panel["risk_pollution"] = aqi_pollution_score(
        panel.get("aqi_o3", np.nan), panel.get("aqi_pm25", np.nan)
    )
    heat = panel["risk_heat"].to_numpy(dtype=float)
    pollution = panel["risk_pollution"].to_numpy(dtype=float)
    panel["risk_interaction"] = risk_index._interaction_term(
        heat, pollution, risk_index.LAMBDA_DEFAULT
    )
    panel["risk_index"] = risk_index.compound_index(heat, pollution)
    panel["risk_band"] = [risk_index.band_for(v)[0] for v in panel["risk_index"]]

    # Which hours are already observed and which are forecast. The distinction
    # matters to a user acting on this, and burying it would be dishonest.
    now_local = datetime.now(timezone.utc) + timedelta(hours=offset)
    current_hour = now_local.hour if now_local.date() == day else 24
    panel["is_forecast"] = panel["local_hour"] > current_hour

    sites = []
    for site_id, group in panel.groupby("site_id"):
        group = group.sort_values("local_hour")
        sites.append(
            {
                "site_id": site_id,
                "name": str(group["name"].iloc[0]),
                "setting": str(group["location_setting"].iloc[0]),
                "lat": float(group["lat"].iloc[0]),
                "lon": float(group["lon"].iloc[0]),
                "hours": [int(h) for h in group["local_hour"]],
                "temp_c": _round(group["temp_c"], 1),
                "wet_bulb_c": _round(group["wet_bulb_c"], 1),
                "aqi_o3": _round(group.get("aqi_o3"), 0),
                "aqi_pm25": _round(group.get("aqi_pm25"), 0),
                "risk": _round(group["risk_index"], 3),
                "heat": _round(group["risk_heat"], 3),
                "pollution": _round(group["risk_pollution"], 3),
                "interaction": _round(group["risk_interaction"], 3),
                "is_forecast": [bool(v) for v in group["is_forecast"]],
            }
        )

    citywide = (
        panel.groupby("local_hour")["risk_index"].mean().reindex(range(24)).tolist()
    )

    return {
        "date": str(day),
        "timezone": grid["city"]["timezone"],
        "utc_offset_hours": offset,
        "generated_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "current_local_hour": current_hour,
        "n_sites": len(sites),
        "pollution_source": "FortyGuard modelled AQI (regional). EPA measured data lags months and cannot describe today.",
        "horizon_note": "env_params covers the full local day; forward hours are forecast. Tomorrow is rejected, so the horizon ends at local midnight.",
        "citywide_hourly": [None if pd.isna(v) else round(float(v), 3) for v in citywide],
        "sites": sites,
    }


def _round(series, digits):
    if series is None:
        return []
    return [None if pd.isna(v) else round(float(v), digits) for v in series]


def main() -> None:
    parser = argparse.ArgumentParser(description="Build Sirocco's live + forecast view")
    parser.add_argument("--date", default=None, help="local day (default: today in Phoenix)")
    args = parser.parse_args()

    grid = load_grid()
    offset = grid["city"]["utc_offset_hours"]
    day = (
        date.fromisoformat(args.date)
        if args.date
        else (datetime.now(timezone.utc) + timedelta(hours=offset)).date()
    )

    print(f"Sirocco forecast — {grid['city']['name']} {day}")
    print(f"  {len(grid['anchors'])} anchors x 1 call = {len(grid['anchors']) * fortyguard.CREDITS_PER_CALL:,} credits")

    payload = build(day, grid)

    EXPORT_DIR.mkdir(parents=True, exist_ok=True)
    path = EXPORT_DIR / "forecast_today.json"
    path.write_text(json.dumps(payload, separators=(",", ":")), encoding="utf-8")

    forecast_hours = sum(
        1 for s in payload["sites"][0]["is_forecast"] if s
    ) if payload["sites"] else 0
    print()
    print(f"wrote {path.name}: {payload['n_sites']} sites")
    print(f"  current local hour : {payload['current_local_hour']:02d}:00")
    print(f"  forecast hours     : {forecast_hours}")


if __name__ == "__main__":
    main()
