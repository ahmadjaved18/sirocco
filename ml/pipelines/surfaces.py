"""Generate hyperlocal temperature surfaces for a demo day, and cache them.

`/v1/heatmap` is the only endpoint that publishes FortyGuard's 100 m temperature
field, and it is slow — jobs have taken anywhere from a few minutes to over two
hours, apparently driven by queue contention rather than area. That single fact
dictates the design:

  * **Submit the whole day at once, collect afterwards.** Twenty-four sequential
    waits would take longer than the hackathon. Submitting all hours up front
    turns a serial wait into one concurrent one.
  * **Persist every activity_id at submit time.** A heatmap costs 4,220 credits
    and is billed on submission, not on collection. If this process dies before
    collecting, the id on disk is the only way to retrieve data we have already
    paid for.
  * **Nothing here runs at request time.** Surfaces are built offline and served
    as static files. A demo that calls this endpoint live would hang.

Hours are **local**, deliberately. `/v1/heatmap` interprets `start_time` in local
time while `/v1/env_params` returns UTC — the one API inconsistency most likely
to silently ruin a result, since Phoenix is UTC-7 and a seven-hour shift turns
the overnight heat peak into mid-morning. See docs/API_NOTES.md.
"""
from __future__ import annotations

import argparse
import json
import time
from datetime import date
from pathlib import Path

import pandas as pd

from ml.clients import fortyguard
from ml.clients.fortyguard import FortyGuardError, Job

PROJECT_ROOT = Path(__file__).resolve().parents[2]
GRID_FILE = PROJECT_ROOT / "phoenix.json"
SURFACE_DIR = PROJECT_ROOT / "data" / "surfaces"

CREDITS_PER_HEATMAP = 4_220

# Metres per tile. 100 m keeps a ~35 mi2 AOI near 8,000 tiles — fine to render
# and fine to ship as JSON. 60 m nearly triples that for detail no map viewer
# resolves at city zoom.
GRANULARITY = 100

# Generous: heatmaps have overrun an hour. A job that outlives this is not lost,
# only deferred — `collect` picks it up on the next pass at no extra cost.
POLL_TIMEOUT = 2_400

SUBMIT_PACING_SECONDS = 1.0


def load_grid() -> dict:
    return json.loads(GRID_FILE.read_text(encoding="utf-8"))


def _day_dir(day: date) -> Path:
    return SURFACE_DIR / f"{day:%Y%m%d}"


def _tiles_path(day: date, local_hour: int) -> Path:
    return _day_dir(day) / f"tiles_{local_hour:02d}.parquet"


def _pending_path(day: date, local_hour: int) -> Path:
    return _day_dir(day) / f"pending_{local_hour:02d}.json"


def submit_day(day: date, hours: list[int] | None = None) -> int:
    """Submit one heatmap per requested local hour. Returns jobs submitted.

    Skips hours already cached or already in flight, so re-running never
    re-buys a surface.
    """
    grid = load_grid()
    aoi = grid["aoi"]
    hours = hours if hours is not None else list(range(24))

    todo = [
        hour
        for hour in hours
        if not _tiles_path(day, hour).exists() and not _pending_path(day, hour).exists()
    ]
    if not todo:
        print("  nothing to submit — all hours cached or already in flight")
        return 0

    print(f"  submitting {len(todo)} hours = {len(todo) * CREDITS_PER_HEATMAP:,} credits")
    _day_dir(day).mkdir(parents=True, exist_ok=True)

    submitted = 0
    for hour in todo:
        try:
            job = fortyguard.submit_heatmap(
                polygon=aoi,
                start=day,
                start_time=f"{hour:02d}:00",   # LOCAL time — see module docstring
                granularity=GRANULARITY,
                analytic_type="tcm",
            )
        except FortyGuardError as exc:
            print(f"    ! {hour:02d}:00 submit failed: {exc}")
            continue

        # Written before anything else can fail: the credits are already spent.
        _pending_path(day, hour).write_text(
            json.dumps({"activity_id": job.activity_id, "local_hour": hour}),
            encoding="utf-8",
        )
        submitted += 1
        print(f"    -> {hour:02d}:00 local  {job.activity_id}")
        time.sleep(SUBMIT_PACING_SECONDS)

    return submitted


def collect_day(day: date, poll_timeout: int = POLL_TIMEOUT) -> int:
    """Collect every submitted surface for a day. Free — already paid for."""
    directory = _day_dir(day)
    if not directory.exists():
        return 0

    collected = 0
    for path in sorted(directory.glob("pending_*.json")):
        record = json.loads(path.read_text(encoding="utf-8"))
        hour = int(record["local_hour"])
        if _tiles_path(day, hour).exists():
            path.unlink()
            continue

        job = Job(activity_id=record["activity_id"], kind="heatmap")
        try:
            result = fortyguard.wait(job, timeout_seconds=poll_timeout)
        except FortyGuardError as exc:
            print(f"    . {hour:02d}:00 not ready ({str(exc)[:60]}) — will retry")
            continue

        tiles = fortyguard.heatmap_tiles_frame(result)
        if tiles.empty:
            # An empty surface means out-of-coverage, not a transient failure.
            # Recorded rather than silently retried forever.
            print(f"    ! {hour:02d}:00 returned 0 tiles — check AOI coverage")
            path.unlink()
            continue

        tiles = _normalise_tiles(tiles, day, hour)
        tiles.to_parquet(_tiles_path(day, hour), index=False)
        path.unlink()
        collected += 1
        spread = tiles["temp_c"].max() - tiles["temp_c"].min()
        print(f"    + {hour:02d}:00 local: {len(tiles):,} tiles, spread {spread:.2f}C")

    return collected


def _normalise_tiles(tiles: pd.DataFrame, day: date, local_hour: int) -> pd.DataFrame:
    """Reduce a heatmap result to the columns the risk surface needs.

    Tile polygons are kept as GeoJSON so the map can draw real cell shapes
    rather than approximating them from centroids.
    """
    frame = pd.DataFrame(
        {
            "tile_id": range(len(tiles)),
            "lat": tiles["lat"],
            "lon": tiles["lon"],
            "temp_c": pd.to_numeric(
                tiles.get("average_temperature", tiles.get("value")), errors="coerce"
            ),
        }
    )
    if "geometry" in tiles:
        frame["geometry"] = tiles["geometry"].apply(json.dumps)

    frame["local_hour"] = local_hour
    frame["date"] = str(day)
    return frame.dropna(subset=["temp_c"]).reset_index(drop=True)


def status(day: date) -> dict:
    directory = _day_dir(day)
    cached = sorted(int(p.stem.split("_")[1]) for p in directory.glob("tiles_*.parquet")) if directory.exists() else []
    pending = sorted(int(p.stem.split("_")[1]) for p in directory.glob("pending_*.json")) if directory.exists() else []
    return {"cached_hours": cached, "pending_hours": pending}


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate Sirocco temperature surfaces")
    parser.add_argument("--date", required=True, help="demo day, YYYY-MM-DD")
    parser.add_argument("--hours", type=int, nargs="+", default=None, help="local hours (default all 24)")
    parser.add_argument("--submit", action="store_true", help="submit jobs")
    parser.add_argument("--collect", action="store_true", help="collect finished jobs")
    parser.add_argument("--watch", action="store_true", help="collect repeatedly until all are in")
    args = parser.parse_args()

    day = date.fromisoformat(args.date)
    grid = load_grid()
    print(f"Sirocco surfaces — {grid['city']['name']} {day} ({grid['city']['demo_area_sq_miles']} mi2)")

    if args.submit:
        submit_day(day, args.hours)

    if args.collect or args.watch:
        rounds = 40 if args.watch else 1
        for attempt in range(rounds):
            got = collect_day(day)
            state = status(day)
            print(f"  round {attempt + 1}: +{got} | cached {len(state['cached_hours'])}/24 | pending {len(state['pending_hours'])}")
            if not state["pending_hours"]:
                break
            if args.watch:
                time.sleep(60)

    print(f"  final: {status(day)}")


if __name__ == "__main__":
    main()
