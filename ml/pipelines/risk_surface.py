"""Turn raw temperature tiles into Sirocco's compound risk surface.

This is where the three data sources become one product. For every 100 m tile
and every hour of the demo day:

  temperature   FortyGuard heatmap tile (hyperlocal, ~8,300 tiles per hour)
  humidity      nearest anchor's `env_params` series, for the same hour
  pollution     EPA monitors, inverse-distance weighted onto the tile
  vulnerability the census tract the tile falls in

then wet-bulb, the compound index, and its decomposition into heat, pollution
and the interaction between them.

Why inverse-distance weighting, and what it does not claim
-----------------------------------------------------------
There are ~20 ozone monitors across a metro of thousands of tiles, so pollution
must be spread from points to a surface somehow. IDW is the honest minimum: it
is transparent, it cannot invent values outside the observed range, and it
degrades gracefully to "the nearest monitor" when a tile sits close to one.

What it emphatically does **not** do is manufacture street-level pollution
detail. The pollution field is smooth between monitors, and every tile carries
`pollution_confidence` — falling with distance to the nearest monitor — so the
map can show where the estimate is anchored in measurement and where it is
interpolated. A product that renders a smooth field at 100 m and implies each
cell was measured would be lying with a colour ramp.

Temperature is the genuinely hyperlocal axis here. Pollution is regional with a
measured gradient. The compound index is honest about being the product of one
sharp field and one smooth one.
"""
from __future__ import annotations

import argparse
import json
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

from ml.analysis import risk_index
from ml.clients import epa
from ml.common.thermo import wet_bulb_stull

PROJECT_ROOT = Path(__file__).resolve().parents[2]
GRID_FILE = PROJECT_ROOT / "phoenix.json"
SURFACE_DIR = PROJECT_ROOT / "data" / "surfaces"
ANCHOR_DIR = PROJECT_ROOT / "data" / "anchors"
EXPORT_DIR = PROJECT_ROOT / "web" / "public" / "surfaces"

# IDW exponent. 2 is the conventional choice: weight falls with the square of
# distance, so a monitor two streets away dominates one across the valley
# without the surface becoming a set of hard Voronoi cells.
IDW_POWER = 2.0

# Beyond this, a monitor contributes nothing. Phoenix monitors are ~5-15 km
# apart, so 30 km keeps every tile covered by several while stopping a distant
# outlier from dragging a whole neighbourhood.
IDW_MAX_KM = 30.0

# Distance at which we stop claiming the pollution estimate is well-anchored.
# Used only for the confidence field the UI renders — it changes no value.
CONFIDENCE_FULL_KM = 3.0
CONFIDENCE_ZERO_KM = 20.0

EARTH_RADIUS_KM = 6371.0


def load_grid() -> dict:
    return json.loads(GRID_FILE.read_text(encoding="utf-8"))


def haversine_km(lat1, lon1, lat2, lon2):
    """Great-circle distance in km, vectorised over the first pair."""
    lat1, lon1, lat2, lon2 = map(np.radians, (lat1, lon1, lat2, lon2))
    dlat, dlon = lat2 - lat1, lon2 - lon1
    a = np.sin(dlat / 2) ** 2 + np.cos(lat1) * np.cos(lat2) * np.sin(dlon / 2) ** 2
    return 2 * EARTH_RADIUS_KM * np.arcsin(np.sqrt(a))


def idw(tile_lat, tile_lon, points: pd.DataFrame, value_col: str):
    """Inverse-distance weight `value_col` from monitors onto tiles.

    Returns the interpolated values and the distance to the nearest contributing
    monitor, which the caller turns into a confidence field.
    """
    usable = points.dropna(subset=[value_col, "lat", "lon"])
    if usable.empty:
        nan = np.full(len(tile_lat), np.nan)
        return nan, nan

    # (tiles x monitors) distance matrix.
    distances = haversine_km(
        tile_lat.to_numpy()[:, None],
        tile_lon.to_numpy()[:, None],
        usable["lat"].to_numpy()[None, :],
        usable["lon"].to_numpy()[None, :],
    )
    nearest = distances.min(axis=1)

    # A tile sitting essentially on a monitor takes that monitor's value
    # outright; without the floor the weight goes infinite.
    distances = np.maximum(distances, 1e-6)
    weights = np.where(distances <= IDW_MAX_KM, 1.0 / distances**IDW_POWER, 0.0)

    values = usable[value_col].to_numpy()[None, :]
    total = weights.sum(axis=1)
    with np.errstate(invalid="ignore", divide="ignore"):
        interpolated = (weights * values).sum(axis=1) / total
    # No monitor within range means no estimate — not zero.
    return np.where(total > 0, interpolated, np.nan), nearest


def confidence_from_distance(distance_km):
    """1.0 next to a monitor, decaying to 0 by CONFIDENCE_ZERO_KM."""
    return np.clip(
        1.0 - (distance_km - CONFIDENCE_FULL_KM) / (CONFIDENCE_ZERO_KM - CONFIDENCE_FULL_KM),
        0.0,
        1.0,
    )


def load_hour_tiles(day: date, local_hour: int) -> pd.DataFrame:
    path = SURFACE_DIR / f"{day:%Y%m%d}" / f"tiles_{local_hour:02d}.parquet"
    return pd.read_parquet(path) if path.exists() else pd.DataFrame()


def load_anchor_humidity(day: date, utc_offset: int) -> pd.DataFrame:
    """Hourly humidity at every anchor for the demo day.

    Humidity is the missing half of wet-bulb: the heatmap gives temperature per
    tile but no moisture, and 42 C at 10% humidity is a different exposure from
    42 C at 40%. Anchor humidity is IDW-spread the same way pollution is.
    """
    stamp = f"{day:%Y%m}"
    frames = []
    for path in ANCHOR_DIR.glob(f"*/env_{stamp}.parquet"):
        frame = pd.read_parquet(path)
        frame["site_id"] = path.parent.name
        frames.append(frame)
    if not frames:
        return pd.DataFrame()

    combined = pd.concat(frames, ignore_index=True)
    combined["ts"] = pd.to_datetime(combined["ts"], utc=True)
    combined["local_hour"] = (combined["ts"].dt.hour + utc_offset) % 24
    combined["local_date"] = (
        combined["ts"] + pd.Timedelta(hours=utc_offset)
    ).dt.date
    return combined[combined["local_date"] == day]


def load_epa_hour(day: date, local_hour: int, utc_offset: int, bbox: dict) -> pd.DataFrame:
    """Measured pollution at every monitor for one local hour."""
    frames = []
    for species in ("O3", "PM25"):
        observations = epa.load_species(species, [day.year], bbox)
        if observations.empty:
            continue
        observations["local_hour"] = (observations["ts"].dt.hour + utc_offset) % 24
        observations["local_date"] = (
            observations["ts"] + pd.Timedelta(hours=utc_offset)
        ).dt.date
        hour = observations[
            (observations["local_date"] == day) & (observations["local_hour"] == local_hour)
        ]
        column = epa.SPECIES_COLUMN[species]
        if not hour.empty:
            frames.append(hour[["site_id", "lat", "lon", column]])

    if not frames:
        return pd.DataFrame()

    merged = frames[0]
    for extra in frames[1:]:
        merged = merged.merge(extra, on=["site_id", "lat", "lon"], how="outer")
    return merged


def build_hour(day: date, local_hour: int, grid: dict) -> pd.DataFrame:
    """One hour's complete risk surface."""
    tiles = load_hour_tiles(day, local_hour)
    if tiles.empty:
        return tiles

    offset = grid["city"]["utc_offset_hours"]
    bbox = grid["city"]["anchor_bbox"]

    # --- humidity, from anchors ---
    humidity = load_anchor_humidity(day, offset)
    if not humidity.empty:
        hour_humidity = humidity[humidity["local_hour"] == local_hour]
        anchors = {a["site_id"]: a for a in grid["anchors"]}
        hour_humidity = hour_humidity.assign(
            lat=[anchors.get(s, {}).get("lat") for s in hour_humidity["site_id"]],
            lon=[anchors.get(s, {}).get("lon") for s in hour_humidity["site_id"]],
        )
        tiles["humidity"], _ = idw(tiles["lat"], tiles["lon"], hour_humidity, "humidity")
    else:
        tiles["humidity"] = np.nan

    # --- pollution, from EPA monitors ---
    monitors = load_epa_hour(day, local_hour, offset, bbox)
    for column in ("o3", "pm25"):
        if not monitors.empty and column in monitors:
            values, nearest = idw(tiles["lat"], tiles["lon"], monitors, column)
            tiles[f"{column}_ugm3"] = values
            tiles[f"{column}_nearest_km"] = nearest
        else:
            tiles[f"{column}_ugm3"] = np.nan
            tiles[f"{column}_nearest_km"] = np.nan

    nearest = tiles[["o3_nearest_km", "pm25_nearest_km"]].min(axis=1)
    tiles["pollution_confidence"] = confidence_from_distance(nearest.to_numpy())

    # --- thermal stress ---
    tiles["wet_bulb_c"] = wet_bulb_stull(tiles["temp_c"], tiles["humidity"])

    # --- compound risk ---
    scored = risk_index.score_frame(
        tiles, wet_bulb_col="wet_bulb_c", o3_col="o3_ugm3", pm25_col="pm25_ugm3", no2_col="__none__"
    )

    # Vulnerability is joined by the caller, once for the whole day — the tile
    # grid is identical every hour, so assigning it here would repeat the same
    # point-in-polygon work 24 times.
    scored["local_hour"] = local_hour
    return scored


def export_hour(scored: pd.DataFrame, day: date, local_hour: int) -> Path:
    """Write one hour as compact columnar JSON for the web app.

    Stored as parallel arrays rather than an array of objects. At ~8,300 tiles
    the per-record key names ("lat", "lon", "wb", ...) dominate the payload —
    the same data as objects runs to 1.1 MB per hour, or 27 MB for a day, which
    no map should ask a phone to download. Columnar drops that by roughly 60%
    and costs the client one zip loop.

    Values are also rounded hard on purpose: coordinates to 5 decimals (~1 m,
    far finer than a 100 m tile), everything else to the precision a colour ramp
    can actually express.
    """
    EXPORT_DIR.mkdir(parents=True, exist_ok=True)
    path = EXPORT_DIR / f"{day:%Y%m%d}_{local_hour:02d}.json"

    def column(series, digits):
        return [None if pd.isna(v) else round(float(v), digits) for v in series]

    payload = {
        "date": str(day),
        "local_hour": local_hour,
        "timezone": "America/Phoenix",
        "n_tiles": len(scored),
        # Documented so the client is not guessing at array meanings.
        "columns": "lat lon t=tempC wb=wetbulbC o3 pm h=heat p=pollution x=interaction r=risk c=confidence",
        "lat": column(scored["lat"], 5),
        "lon": column(scored["lon"], 5),
        "t": column(scored["temp_c"], 1),
        "wb": column(scored["wet_bulb_c"], 1),
        "o3": column(scored["o3_ugm3"], 1),
        "pm": column(scored["pm25_ugm3"], 1),
        "h": column(scored["risk_heat"], 3),
        "p": column(scored["risk_pollution"], 3),
        "x": column(scored["risk_interaction"], 3),
        "r": column(scored["risk_index"], 3),
        "c": column(scored["pollution_confidence"], 2),
    }

    # Equity layer, present only when vulnerability was joined.
    if "svi_overall" in scored.columns:
        payload["svi"] = column(scored["svi_overall"], 3)
        payload["noveh"] = column(scored["pct_no_vehicle"], 1)
        payload["columns"] += " svi noveh=%no-vehicle"
    path.write_text(json.dumps(payload, separators=(",", ":")), encoding="utf-8")
    return path


def main() -> None:
    parser = argparse.ArgumentParser(description="Build Sirocco risk surfaces")
    parser.add_argument("--date", required=True)
    parser.add_argument("--hours", type=int, nargs="+", default=None)
    parser.add_argument("--no-vulnerability", action="store_true")
    args = parser.parse_args()

    day = date.fromisoformat(args.date)
    grid = load_grid()
    hours = args.hours if args.hours is not None else list(range(24))

    # The tile grid is identical every hour — same 8,300 cells, same centroids.
    # Assigning tracts inside the hourly loop would repeat ~200,000 point-in-
    # polygon tests for an answer that never changes, so it is computed once
    # against the first available hour and merged onto the rest by coordinate.
    tract_lookup = None
    if not args.no_vulnerability:
        from ml.clients import vulnerability as V

        print("loading census tracts + vulnerability...")
        tracts, index, order = V.build_tract_index()

        seed = next((load_hour_tiles(day, h) for h in hours if not load_hour_tiles(day, h).empty), None)
        if seed is not None:
            print(f"  assigning {len(seed):,} tiles to tracts (once, reused for every hour)...")
            assigned = V.assign_tracts(seed[["lat", "lon"]].copy(), tracts, index, order)
            keep = ["lat", "lon", "tract_fips", "svi_overall", "pop_over_65", "pct_no_vehicle"]
            tract_lookup = assigned[[c for c in keep if c in assigned.columns]]

    print(f"building {len(hours)} hourly surfaces for {day}")
    summary = []
    for hour in hours:
        scored = build_hour(day, hour, grid)
        if not scored.empty and tract_lookup is not None:
            scored = scored.merge(tract_lookup, on=["lat", "lon"], how="left")
        if scored.empty:
            print(f"  {hour:02d}:00 — no tiles")
            continue
        path = export_hour(scored, day, hour)
        summary.append(
            {
                "local_hour": hour,
                "n_tiles": len(scored),
                "temp_mean": round(float(scored["temp_c"].mean()), 2),
                "risk_mean": round(float(scored["risk_index"].mean()), 3),
                "risk_max": round(float(scored["risk_index"].max()), 3),
                "bands": scored["risk_band"].value_counts().to_dict(),
            }
        )
        print(
            f"  {hour:02d}:00 — {len(scored):,} tiles | temp {summary[-1]['temp_mean']}C "
            f"| risk mean {summary[-1]['risk_mean']} max {summary[-1]['risk_max']} -> {path.name}"
        )

    manifest = EXPORT_DIR / f"{day:%Y%m%d}_manifest.json"
    manifest.write_text(
        json.dumps({"date": str(day), "timezone": "America/Phoenix", "hours": summary}, indent=1),
        encoding="utf-8",
    )
    print(f"\nmanifest -> {manifest}")


if __name__ == "__main__":
    main()
