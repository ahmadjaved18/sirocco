"""Choose Sirocco's Phoenix anchor points and write `phoenix.json`.

An "anchor" is a location where we hold *both* halves of the compound risk:
FortyGuard's atmospheric and thermal context, and EPA's measured pollution at a
real regulatory monitor. The interaction model is fitted on anchors; the
heatmap surface then spreads that relationship across the city's 100 m tiles.

Anchors are EPA monitors rather than an arbitrary lattice for one reason: a grid
point with modelled pollution teaches the model nothing it doesn't already
assume. A monitor is the only place the heat-pollution relationship can be
*measured* instead of imposed.

Selection is driven by measured data, never by metadata
--------------------------------------------------------
Monitors are ranked on hours actually delivered, read from the observation files
themselves. This is not a stylistic preference. The earlier London build ranked
sites on their advertised species list and found that six of nineteen claimed
ozone sites returned no data at all — on this project's economics, ~209,000
credits of context paired against empty columns. `epa.list_monitors` derives the
monitor list from observations for exactly this reason.

Two regions, deliberately different
------------------------------------
ANCHOR_BBOX spans the Phoenix metro so the fit sees every environment available
— central city, suburban, and the desert fringe that cools fastest overnight.
That overnight contrast is where the hyperlocal signal actually lives: measured
spread across the metro is ~4.3 C at 11pm local against ~0.3 C at midday.

DEMO_BBOX is the heatmap rendering window, and is **area-constrained**. The API
caps a heatmap at 50 mi² on the top plan, and a bounding box that looks modest
in degrees passes that easily — the first London AOI was ~92 mi². The area is
asserted here rather than trusted to the eye.

Run:  python -m ml.tools.build_grid --anchors 24 --months 12
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

from ml.clients import epa

OUTPUT = Path(__file__).resolve().parents[2] / "phoenix.json"

# Phoenix metro / Maricopa County core.
ANCHOR_BBOX = {"west": -112.40, "south": 33.20, "east": -111.60, "north": 33.75}

# Heatmap rendering window: downtown Phoenix through Encanto Park to the South
# Mountain fringe. Verified at ~35 mi², inside the 50 mi² ceiling.
DEMO_BBOX = {"west": -112.130, "south": 33.400, "east": -112.040, "north": 33.490}

TIMEZONE = "America/Phoenix"  # MST year-round; Arizona does not observe DST
UTC_OFFSET_HOURS = -7

MAX_HEATMAP_SQ_MILES = 50.0

CREDITS_TOTAL = 2_000_000
CREDITS_PER_ENV_CALL = 2_900
CREDITS_PER_HEATMAP_CALL = 4_220

PRIORITY_SPECIES = ["O3", "PM25", "NO2", "PM10"]

# Hours a monitor must have delivered to earn an anchor slot. One month of
# hourly data is ~730, so this demands real coverage without excluding a
# monitor that came online partway through the window.
MIN_HOURS = 2_000


def bbox_area_sq_miles(bbox: dict) -> float:
    """Approximate bbox area, accounting for longitude convergence with latitude."""
    mid_lat = math.radians((bbox["north"] + bbox["south"]) / 2)
    height = (bbox["north"] - bbox["south"]) * 69.0
    width = (bbox["east"] - bbox["west"]) * 69.0 * math.cos(mid_lat)
    return height * width


def aoi_polygon(bbox: dict) -> dict:
    """The bounding box as the GeoJSON FeatureCollection `/v1/heatmap` expects."""
    west, south = bbox["west"], bbox["south"]
    east, north = bbox["east"], bbox["north"]
    return {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "properties": {},
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [
                        [
                            [west, south],
                            [east, south],
                            [east, north],
                            [west, north],
                            [west, south],
                        ]
                    ],
                },
            }
        ],
    }


def measured_coverage(years: list[int]) -> tuple[dict, dict]:
    """Per-monitor hours delivered, by species. Metadata is never consulted."""
    coverage: dict[str, dict[str, int]] = {}
    monitors: dict[str, epa.Monitor] = {}

    for species in PRIORITY_SPECIES:
        observations = epa.load_species(species, years, ANCHOR_BBOX)
        if observations.empty:
            print(f"  {species}: no data in window")
            continue

        counts = observations.groupby("site_id").size()
        usable = int((counts >= MIN_HOURS).sum())
        print(f"  {species}: {len(counts)} monitors reporting, {usable} above {MIN_HOURS}h")

        for site_id, hours in counts.items():
            coverage.setdefault(site_id, {})[species] = int(hours)

        for monitor in epa.list_monitors(species, years, ANCHOR_BBOX):
            monitors.setdefault(monitor.site_id, monitor)

    return coverage, monitors


def select_anchors(limit: int, years: list[int]) -> list[dict]:
    """Rank monitors by research value and return the top `limit`.

    Ozone leads, because heat drives ozone photochemically and that coupling is
    the mechanism the product rests on. After that the ranking rewards species
    breadth and delivered hours, with a reserved tail for location settings the
    set is thin on — so the anchors span central city through desert fringe
    rather than clustering wherever monitors happen to be densest.
    """
    coverage, monitors = measured_coverage(years)

    candidates = [
        site_id
        for site_id, species in coverage.items()
        if site_id in monitors and max(species.values()) >= MIN_HOURS
    ]

    def score(site_id: str) -> tuple:
        species = coverage[site_id]
        return (
            species.get("O3", 0) >= MIN_HOURS,
            species.get("PM25", 0) >= MIN_HOURS,
            len([s for s, h in species.items() if h >= MIN_HOURS]),
            max(species.values()),
        )

    ranked = sorted(candidates, key=score, reverse=True)

    chosen: list[str] = []
    setting_counts: dict[str, int] = {}
    reserve_after = int(limit * 0.75)

    for site_id in ranked:
        if len(chosen) >= limit:
            break
        setting = monitors[site_id].location_setting
        if len(chosen) >= reserve_after:
            # In the reserved tail, only take settings we are thin on.
            if setting_counts.get(setting, 0) >= max(setting_counts.values() or [0]):
                continue
        chosen.append(site_id)
        setting_counts[setting] = setting_counts.get(setting, 0) + 1

    for site_id in ranked:  # top up if the reserve filter left us short
        if len(chosen) >= limit:
            break
        if site_id not in chosen:
            chosen.append(site_id)

    result = []
    for site_id in chosen:
        monitor = monitors[site_id]
        species = {s: h for s, h in coverage[site_id].items() if h >= MIN_HOURS}
        result.append(
            {
                "site_id": site_id,
                "name": monitor.name,
                "lat": monitor.lat,
                "lon": monitor.lon,
                "land_use": monitor.land_use,
                "location_setting": monitor.location_setting,
                "exposure_rank": monitor.exposure_rank,
                "county": monitor.county,
                "species": sorted(species),
                "hours_by_species": species,
            }
        )
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description="Build Sirocco's Phoenix anchor grid")
    parser.add_argument("--anchors", type=int, default=24)
    parser.add_argument("--months", type=int, default=12)
    parser.add_argument("--years", type=int, nargs="+", default=[2025, 2026])
    args = parser.parse_args()

    demo_area = bbox_area_sq_miles(DEMO_BBOX)
    print(f"demo AOI: {demo_area:.1f} mi2 (cap {MAX_HEATMAP_SQ_MILES})")
    if demo_area > MAX_HEATMAP_SQ_MILES:
        raise SystemExit(
            f"DEMO_BBOX is {demo_area:.1f} mi2, over the {MAX_HEATMAP_SQ_MILES} mi2 heatmap "
            f"cap. Shrink it before building the grid."
        )

    print(f"scanning EPA monitors across {args.years}...")
    anchors = select_anchors(args.anchors, args.years)
    if not anchors:
        raise SystemExit("No monitors met the coverage threshold. Check the EPA cache.")

    env_calls = len(anchors) * args.months
    env_credits = env_calls * CREDITS_PER_ENV_CALL

    config = {
        "_comment": (
            "Sirocco's Phoenix analysis grid. Anchors are EPA AQS monitors, selected on "
            "hours of data actually delivered rather than on advertised capability. "
            "Regenerate with: python -m ml.tools.build_grid"
        ),
        "city": {
            "id": "phoenix",
            "name": "Phoenix",
            "state": "Arizona",
            "country": "United States",
            "timezone": TIMEZONE,
            "utc_offset_hours": UTC_OFFSET_HOURS,
            "anchor_bbox": ANCHOR_BBOX,
            "demo_bbox": DEMO_BBOX,
            "demo_area_sq_miles": round(demo_area, 1),
        },
        "aoi": aoi_polygon(DEMO_BBOX),
        "budget": {
            "credits_total": CREDITS_TOTAL,
            "credits_per_env_call": CREDITS_PER_ENV_CALL,
            "credits_per_heatmap_call": CREDITS_PER_HEATMAP_CALL,
            "planned_backfill_calls": env_calls,
            "planned_backfill_credits": env_credits,
        },
        "anchors": anchors,
    }

    OUTPUT.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")

    settings: dict[str, int] = {}
    ozone = 0
    for anchor in anchors:
        settings[anchor["location_setting"]] = settings.get(anchor["location_setting"], 0) + 1
        ozone += "O3" in anchor["species"]

    print(f"\nwrote {OUTPUT.name}: {len(anchors)} anchors")
    print(f"  location settings : {settings}")
    print(f"  measuring O3      : {ozone}")
    print(f"  backfill plan     : {env_calls} calls x {CREDITS_PER_ENV_CALL} = {env_credits:,} credits")


if __name__ == "__main__":
    main()
