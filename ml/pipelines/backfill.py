"""Build Sirocco's training archive: paired heat context and ground-truth pollution.

For every anchor monitor we assemble one hourly table holding both halves of the
compound risk — FortyGuard's atmospheric and thermal context alongside EPA's
measured pollutant concentrations — merged on the timestamp. That paired table
is what the interaction analysis is fitted on.

The two sources have opposite shapes, and the pipeline reflects that:

  FortyGuard  one paid async call per anchor-month. Batched on the async
              boundary so a batch of submissions is collected concurrently
              rather than waiting out each job in turn.

  EPA         free national bulk archives, downloaded once per pollutant-year
              and filtered locally. There is nothing per-anchor to fetch; the
              whole metro comes down in one file and is split afterwards.

**Budget discipline is the point.** Every anchor-month costs 2,900 credits of a
finite 2,000,000, and a re-run that silently re-bought data already on disk is
the one mistake this sprint cannot afford. Completed months are skipped, and the
run refuses to start if the plan exceeds the remaining allowance.

Run:
    python -m ml.pipelines.backfill --months 12
    python -m ml.pipelines.backfill --months 12 --dry-run   # cost only, no spend
    python -m ml.pipelines.backfill --epa-only              # free half only
"""
from __future__ import annotations

import argparse
import json
import time
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

from ml.clients import epa, fortyguard
from ml.clients.fortyguard import FortyGuardError

PROJECT_ROOT = Path(__file__).resolve().parents[2]
GRID_FILE = PROJECT_ROOT / "phoenix.json"
DATA_DIR = PROJECT_ROOT / "data" / "anchors"

# How many FortyGuard jobs to have in flight at once. Their queue depth is
# undocumented, so this is deliberately modest — a batch of 8 already collapses
# eight sequential waits into one, and an overrun that triggers throttling would
# cost far more than the extra concurrency buys.
BATCH_SIZE = 8

# Point queries completed in under 15s during recon, then slowed to minutes once
# the hackathon field started hammering the API. A timeout does not refund the
# call, so waiting too long only costs time while giving up too early costs
# 2,900 credits — hence the generous ceiling. `collect_pending` recovers
# anything that still overruns it.
ENV_POLL_TIMEOUT = 900

EPA_SPECIES = ["O3", "PM25", "NO2", "PM10"]


def load_grid() -> dict:
    if not GRID_FILE.exists():
        raise FileNotFoundError(
            f"{GRID_FILE.name} is missing. Build it first: python -m ml.tools.build_grid"
        )
    return json.loads(GRID_FILE.read_text(encoding="utf-8"))


def month_starts(months: int, end: date | None = None) -> list[date]:
    """First day of each of the last `months` complete months, oldest first.

    The current month is excluded: a partial month would be re-fetched on the
    next run and re-charged for data we already hold.
    """
    end = end or date.today()
    cursor = date(end.year, end.month, 1)
    starts = []
    for _ in range(months):
        cursor = (cursor - timedelta(days=1)).replace(day=1)
        starts.append(cursor)
    return sorted(starts)


def _env_path(site_id: str, start: date) -> Path:
    return DATA_DIR / site_id / f"env_{start:%Y%m}.parquet"


def _obs_path(site_id: str) -> Path:
    return DATA_DIR / site_id / "epa_observations.parquet"


def epa_covered_months(anchors: list[dict]) -> set[tuple[int, int]]:
    """(year, month) pairs for which we hold any EPA observation.

    EPA publishes its bulk archives with a lag — at time of writing the 2026
    ozone file ends 31 May and PM2.5 ends 31 March. FortyGuard context bought
    for a month outside that range can never be paired against ground truth, so
    it is 2,900 credits spent on a row that will be dropped at the join.
    """
    covered: set[tuple[int, int]] = set()
    for anchor in anchors:
        path = _obs_path(anchor["site_id"])
        if not path.exists():
            continue
        timestamps = pd.read_parquet(path, columns=["ts"])["ts"]
        timestamps = pd.to_datetime(timestamps, utc=True)
        covered.update(zip(timestamps.dt.year, timestamps.dt.month))
    return covered


def pending_env_months(
    anchors: list[dict],
    starts: list[date],
    covered: set[tuple[int, int]] | None = None,
) -> list[tuple[dict, date]]:
    """Anchor-months we have not already bought, restricted to pairable months.

    When `covered` is supplied, months with no EPA ground truth are excluded —
    the guard that stops us buying context we could never join against.
    """
    return [
        (anchor, start)
        for anchor in anchors
        for start in starts
        if not _env_path(anchor["site_id"], start).exists()
        and (covered is None or (start.year, start.month) in covered)
    ]


def _pending_marker(site_id: str, start: date) -> Path:
    """Path of the marker recording a submitted-but-uncollected job."""
    return DATA_DIR / site_id / f"pending_{start:%Y%m}.json"


def _record_pending(site_id: str, start: date, activity_id: str) -> None:
    """Remember a submitted-but-uncollected job so it is never re-bought.

    A job that times out has *already been charged*. Retrying it from scratch
    pays 2,900 credits a second time for data the server is still holding, and
    its `activity_id` stays valid — so the id is written to disk and
    `collect_pending` picks the result up on a later pass, for free.
    """
    path = _pending_marker(site_id, start)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({"activity_id": activity_id, "month": f"{start:%Y-%m}"}),
        encoding="utf-8",
    )


def collect_pending(anchors: list[dict]) -> int:
    """Retry every previously-timed-out job. Costs nothing — already paid for."""
    rows = 0
    for anchor in anchors:
        directory = DATA_DIR / anchor["site_id"]
        if not directory.exists():
            continue
        for path in sorted(directory.glob("pending_*.json")):
            record = json.loads(path.read_text(encoding="utf-8"))
            stamp = path.stem.replace("pending_", "")
            target = DATA_DIR / anchor["site_id"] / f"env_{stamp}.parquet"
            if target.exists():
                path.unlink()
                continue

            job = fortyguard.Job(activity_id=record["activity_id"], kind="env_params")
            try:
                frame = fortyguard.env_params_frame(
                    fortyguard.wait(job, timeout_seconds=ENV_POLL_TIMEOUT)
                )
            except FortyGuardError:
                continue  # still not ready; leave the marker for the next pass

            if frame.empty:
                continue
            frame["site_id"] = anchor["site_id"]
            frame.to_parquet(target, index=False)
            path.unlink()
            rows += len(frame)
            print(f"    ^ recovered {anchor['site_id']} {record['month']}: {len(frame)} hours")
    return rows


def fetch_env_batch(work: list[tuple[dict, date]]) -> int:
    """Submit a batch of env_params jobs, then collect them. Returns rows written."""
    submitted = []
    for anchor, start in work:
        _, end = fortyguard.month_window(start)
        try:
            job = fortyguard.submit_env_params(
                lat=anchor["lat"], lon=anchor["lon"], start=start, end=end
            )
            submitted.append((anchor, start, job))
            # Recorded at submit time, not on failure: if this process dies
            # between submitting and collecting, the credits are spent and only
            # this file can recover them.
            _record_pending(anchor["site_id"], start, job.activity_id)
        except FortyGuardError as exc:
            print(f"    ! submit failed {anchor['site_id']} {start:%Y-%m}: {exc}")
        time.sleep(0.4)  # gentle pacing; the API is async but the gateway is not

    rows = 0
    for anchor, start, job in submitted:
        try:
            result = fortyguard.wait(job, timeout_seconds=ENV_POLL_TIMEOUT)
            frame = fortyguard.env_params_frame(result)
        except FortyGuardError as exc:
            print(f"    ! {anchor['site_id']} {start:%Y-%m}: {exc}")
            print(f"      (paid for; activity_id saved, will be collected on the next run)")
            continue

        if frame.empty:
            print(f"    ! {anchor['site_id']} {start:%Y-%m}: empty result")
            continue

        frame["site_id"] = anchor["site_id"]
        path = _env_path(anchor["site_id"], start)
        path.parent.mkdir(parents=True, exist_ok=True)
        frame.to_parquet(path, index=False)
        # Clear the marker now the data is safely on disk. Without this the
        # pending count keeps counting collected months, and that count is the
        # signal for how much paid-for work still needs recovering — a wrong
        # number here means either wasted polling or an unnoticed gap.
        _pending_marker(anchor["site_id"], start).unlink(missing_ok=True)
        rows += len(frame)
        print(f"    + {anchor['site_id']} {start:%Y-%m}: {len(frame)} hours")

    return rows


def fetch_epa_observations(
    grid: dict, years: list[int], species_list: list[str] | None = None
) -> int:
    """Download EPA bulk archives once, then split them per anchor. Free.

    Unlike the FortyGuard half there is nothing per-anchor to request: each
    pollutant-year is a single national file. It is downloaded once, filtered to
    the metro bounding box, and written out per monitor so the pairing step can
    read one anchor at a time.
    """
    anchors = {a["site_id"]: a for a in grid["anchors"]}
    bbox = grid["city"]["anchor_bbox"]

    merged: dict[str, pd.DataFrame] = {}
    for species in (species_list or EPA_SPECIES):
        print(f"  {species}: loading {years}...")
        observations = epa.load_species(species, years, bbox)
        if observations.empty:
            print(f"    none in bbox")
            continue

        for site_id, group in observations.groupby("site_id"):
            if site_id not in anchors:
                continue
            column = epa.SPECIES_COLUMN[species]
            slim = group[["ts", column]].drop_duplicates(subset=["ts"])
            if site_id in merged:
                # Outer join: a monitor measuring PM2.5 but not ozone should
                # still contribute its PM2.5 history rather than be dropped.
                merged[site_id] = merged[site_id].merge(slim, on="ts", how="outer")
            else:
                merged[site_id] = slim

    rows = 0
    for site_id, frame in merged.items():
        path = _obs_path(site_id)
        # Always rewritten rather than skipped-if-present. These are assembled
        # from the local subset cache, so rewriting is nearly free, and skipping
        # would silently keep a narrower file when a species is added later.
        frame = frame.sort_values("ts").reset_index(drop=True)
        frame["site_id"] = site_id
        path.parent.mkdir(parents=True, exist_ok=True)
        frame.to_parquet(path, index=False)
        rows += len(frame)
        print(f"    + {site_id}: {len(frame):,} hours, {len(frame.columns) - 2} species")

    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description="Backfill Sirocco's paired archive")
    parser.add_argument("--months", type=int, default=12, help="months of history")
    parser.add_argument("--years", type=int, nargs="+", default=[2025, 2026])
    parser.add_argument(
        "--species", nargs="+", default=None,
        help="EPA species to load (default: all). Narrow it to skip slow downloads.",
    )
    parser.add_argument("--dry-run", action="store_true", help="report cost, fetch nothing")
    parser.add_argument("--epa-only", action="store_true", help="skip FortyGuard, spend nothing")
    parser.add_argument("--max-calls", type=int, default=None, help="cap credit spend this run")
    args = parser.parse_args()

    grid = load_grid()
    anchors = grid["anchors"]
    starts = month_starts(args.months)

    print(f"Sirocco backfill — {grid['city']['name']}, {len(anchors)} anchors x {args.months} months")
    print(f"  window: {starts[0]:%Y-%m} .. {starts[-1]:%Y-%m}")

    # Fetch the free half first: it defines which months are pairable, and so
    # which FortyGuard months are worth paying for.
    if not args.dry_run:
        print("\nEPA ground truth (free)...")
        epa_rows = fetch_epa_observations(grid, args.years, args.species)
        print(f"  {epa_rows:,} rows\n")

    covered = epa_covered_months(anchors)
    if covered:
        months = sorted(covered)
        print(f"  EPA covers      : {months[0][0]}-{months[0][1]:02d} .. {months[-1][0]}-{months[-1][1]:02d}")
        unpairable = [s for s in starts if (s.year, s.month) not in covered]
        if unpairable:
            saved = len(unpairable) * len(anchors) * fortyguard.CREDITS_PER_CALL
            print(
                f"  skipping        : {len(unpairable)} month(s) with no EPA ground truth "
                f"({', '.join(f'{s:%Y-%m}' for s in unpairable)}) — saves {saved:,} credits"
            )

    pending = pending_env_months(anchors, starts, covered or None)
    pairable = [s for s in starts if not covered or (s.year, s.month) in covered]
    cached = len(anchors) * len(pairable) - len(pending)

    # Report the cache hit before applying --max-calls, so a capped run never
    # reads as though the remaining months were already bought.
    print(f"  already on disk : {cached} anchor-months")
    if args.max_calls and len(pending) > args.max_calls:
        print(f"  outstanding     : {len(pending)}, capped to {args.max_calls} this run")
        pending = pending[: args.max_calls]

    cost = len(pending) * fortyguard.CREDITS_PER_CALL
    print(f"  to fetch        : {len(pending)} calls = {cost:,} credits")

    if not args.epa_only and pending:
        budget = fortyguard.credits_used()
        remaining = int(budget.get("cycle_remaining_credits", 0))
        print(f"  credits left    : {remaining:,}")
        if cost > remaining:
            raise SystemExit(
                f"Refusing to start: plan needs {cost:,} credits but only {remaining:,} remain. "
                f"Reduce --months or --max-calls."
            )

    if args.dry_run:
        print("  dry run — nothing fetched")
        return

    if args.epa_only:
        return

    # Free: collect anything already paid for but never retrieved.
    recovered = collect_pending(anchors)
    if recovered:
        print(f"\nrecovered {recovered:,} hours from previously-paid jobs")
        pending = pending_env_months(anchors, starts, covered or None)
        print(f"  remaining to buy: {len(pending)} calls")

    print(f"\nFortyGuard context ({len(pending)} calls, batches of {BATCH_SIZE})...")
    total = 0
    batches = -(-len(pending) // BATCH_SIZE)
    for index in range(0, len(pending), BATCH_SIZE):
        print(f"  batch {index // BATCH_SIZE + 1}/{batches}")
        total += fetch_env_batch(pending[index : index + BATCH_SIZE])

    print(f"\ndone — {total:,} FortyGuard hours written to {DATA_DIR}")
    print(f"credits now: {fortyguard.credits_used()}")


if __name__ == "__main__":
    main()
