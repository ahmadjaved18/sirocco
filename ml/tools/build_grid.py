"""Choose Sirocco's London anchor points and write `london.json`.

An "anchor" is a location where we hold *both* halves of the compound risk:
FortyGuard's atmospheric/thermal context and LAQN's ground-truth pollution. The
interaction model is fitted on anchors; the heatmap surface then spreads that
relationship across the city's 100 m tiles.

Anchors are LAQN sites rather than an arbitrary lattice for one reason: a grid
point with modelled pollution teaches the model nothing it doesn't already
assume. A grid point with a real sensor is the only place the heat-pollution
interaction can be *measured* instead of imposed.

Selection is budget-driven and, importantly, driven by **measured** data rather
than site metadata. A site's advertised species list says what an instrument is
configured for, not what it has delivered: auditing the network found six of the
nineteen claimed ozone sites returning essentially no data at all. Ranking on the
claim would have spent ~209,000 credits pairing FortyGuard context against empty
columns. `ml/tools/audit_species.py` produces the completeness figures this
module consumes, and it must be run first.

Priority order:

  1. sites with genuinely usable O3 — the binding constraint on the heat-ozone
     story, and only 13 of the 19 claimed sites qualify
  2. then measured PM2.5, weighted toward site-type contrast and spatial spread

Run:  python -m ml.tools.audit_species --months 12
      python -m ml.tools.build_grid --anchors 30 --months 12
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from ml.clients import laqn

OUTPUT = Path(__file__).resolve().parents[2] / "london.json"

# Two regions, deliberately different.
#
# ANCHOR_BBOX spans all of Greater London because the interaction model wants
# every environment it can get — including the Heathrow-fringe and Bexley ozone
# sites, which sit well outside the centre and are exactly the contrast that
# makes a city-wide fit meaningful. Ozone exists at only 19 sites; excluding any
# of them to tidy the bounding box would be trading signal for neatness.
ANCHOR_BBOX = {"west": -0.510, "south": 51.300, "east": 0.230, "north": 51.700}

# DEMO_BBOX is the heatmap rendering window: the dense central core where the
# story reads clearly and the tile count stays tractable. Heatmap jobs scale
# with area, and central London is where sensor density makes the surface
# trustworthy anyway.
DEMO_BBOX = {"west": -0.230, "south": 51.440, "east": 0.020, "north": 51.570}

TIMEZONE = "Europe/London"

# Credit arithmetic, kept here so the cost of a config change is visible.
CREDITS_TOTAL = 2_000_000
CREDITS_PER_CALL = 2_900

PRIORITY_SPECIES = ["O3", "PM25", "NO2", "PM10"]

AUDIT_FILE = Path(__file__).resolve().parents[2] / "data" / "species_audit.json"

# Below this fraction of hours a species column is too sparse to support a fit,
# so it does not count toward a site's value. Chosen because the audit showed a
# clean split: real instruments cluster above 60%, phantoms sit under 1%.
MIN_COMPLETENESS_PCT = 50.0

# A site can average well across the year yet be dead now, which is fine for
# fitting history but useless for the live product. Tracked separately.
MIN_LATEST_PCT = 25.0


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


def _coverage() -> dict[str, set[str]]:
    """site_code -> the species it *actually delivers*, per the audit.

    Falls back to the metadata claim only if the audit has never been run, and
    says so loudly — a grid built on claims will quietly waste credits.
    """
    if not AUDIT_FILE.exists():
        print(
            f"WARNING: {AUDIT_FILE.name} not found. Falling back to site metadata, "
            f"which overstates coverage. Run: python -m ml.tools.audit_species"
        )
        coverage: dict[str, set[str]] = {}
        for species in PRIORITY_SPECIES:
            for code in laqn.sites_measuring(species):
                coverage.setdefault(code, set()).add(species)
        return coverage

    audit = json.loads(AUDIT_FILE.read_text(encoding="utf-8"))
    coverage = {}
    for code, entry in audit.items():
        usable = {
            species
            for species, stats in entry.get("species", {}).items()
            if stats.get("completeness_pct", 0) >= MIN_COMPLETENESS_PCT
        }
        if usable:
            coverage[code] = usable
    return coverage


def _live_species(code: str) -> set[str]:
    """Species a site is still delivering now, for the live-inference set."""
    if not AUDIT_FILE.exists():
        return set()
    audit = json.loads(AUDIT_FILE.read_text(encoding="utf-8"))
    entry = audit.get(code, {})
    return {
        species
        for species, stats in entry.get("species", {}).items()
        if stats.get("latest_pct", 0) >= MIN_LATEST_PCT
    }


def _in_bbox(site: laqn.Site, bbox: dict) -> bool:
    return bbox["west"] <= site.lon <= bbox["east"] and bbox["south"] <= site.lat <= bbox["north"]


def select_anchors(limit: int) -> list[dict]:
    """Rank sites by research value and return the top `limit`.

    Ozone sites come first unconditionally. Everything after is scored on
    species breadth, then on whether the site adds a site-type we are short of,
    so the final set spans kerbside through suburban rather than clustering on
    the roadside sites that dominate the network.
    """
    sites = {s.code: s for s in laqn.list_sites()}
    coverage = _coverage()

    candidates = [
        site
        for code, site in sites.items()
        if code in coverage and _in_bbox(site, ANCHOR_BBOX)
    ]

    def score(site: laqn.Site) -> tuple:
        species = coverage[site.code]
        return (
            "O3" in species,          # ozone first
            "PM25" in species,        # then fine particulate
            len(species),             # then breadth
            site.exposure_rank,       # then traffic exposure contrast
        )

    ranked = sorted(candidates, key=score, reverse=True)

    # Fill greedily, but reserve a quarter of the budget for under-represented
    # site types so the set keeps its exposure gradient.
    chosen: list[laqn.Site] = []
    type_counts: dict[str, int] = {}
    reserve_after = int(limit * 0.75)

    for site in ranked:
        if len(chosen) >= limit:
            break
        if len(chosen) >= reserve_after:
            # In the reserved tail, only take types we are thin on.
            if type_counts.get(site.site_type, 0) >= max(type_counts.values() or [0]):
                continue
        chosen.append(site)
        type_counts[site.site_type] = type_counts.get(site.site_type, 0) + 1

    # If the reserve filter left us short, top up from whatever remains.
    if len(chosen) < limit:
        for site in ranked:
            if len(chosen) >= limit:
                break
            if site not in chosen:
                chosen.append(site)

    return [
        {
            "site_code": site.code,
            "name": site.name,
            "lat": site.lat,
            "lon": site.lon,
            "site_type": site.site_type,
            "exposure_rank": site.exposure_rank,
            "borough": site.la_name,
            "species": sorted(coverage[site.code]),
            "species_live": sorted(_live_species(site.code)),
        }
        for site in chosen
    ]


def main() -> None:
    parser = argparse.ArgumentParser(description="Build Sirocco's London anchor grid")
    parser.add_argument("--anchors", type=int, default=30, help="how many anchor sites")
    parser.add_argument("--months", type=int, default=12, help="months of history to plan for")
    args = parser.parse_args()

    anchors = select_anchors(args.anchors)
    planned_calls = len(anchors) * args.months
    planned_credits = planned_calls * CREDITS_PER_CALL

    config = {
        "_comment": (
            "Sirocco's London analysis grid. Anchors are LAQN monitoring sites — the "
            "only places where FortyGuard's thermal context and real ground-truth "
            "pollution coexist, so they are where the heat-pollution interaction is "
            "fitted. Regenerate with: python -m ml.tools.build_grid"
        ),
        "city": {
            "id": "london",
            "name": "London",
            "country": "United Kingdom",
            "timezone": TIMEZONE,
            "anchor_bbox": ANCHOR_BBOX,
            "demo_bbox": DEMO_BBOX,
        },
        "aoi": aoi_polygon(DEMO_BBOX),
        "budget": {
            "credits_total": CREDITS_TOTAL,
            "credits_per_call": CREDITS_PER_CALL,
            "planned_backfill_calls": planned_calls,
            "planned_backfill_credits": planned_credits,
            "credits_left_for_live": CREDITS_TOTAL - planned_credits,
        },
        "anchors": anchors,
    }

    OUTPUT.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")

    types: dict[str, int] = {}
    ozone = 0
    for anchor in anchors:
        types[anchor["site_type"]] = types.get(anchor["site_type"], 0) + 1
        ozone += "O3" in anchor["species"]

    print(f"wrote {OUTPUT.name}: {len(anchors)} anchors")
    print(f"  site types      : {types}")
    print(f"  measuring O3    : {ozone}")
    print(f"  backfill plan   : {planned_calls} calls x {CREDITS_PER_CALL} = {planned_credits:,} credits")
    print(f"  left for live   : {CREDITS_TOTAL - planned_credits:,} credits")


if __name__ == "__main__":
    main()
