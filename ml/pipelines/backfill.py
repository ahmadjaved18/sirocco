"""Build Sirocco's training archive: paired heat context and ground-truth pollution.

For every anchor site we assemble one hourly table holding both halves of the
compound risk — FortyGuard's atmospheric and thermal context alongside LAQN's
measured pollutant concentrations — merged on the timestamp. That paired table
is what the interaction analysis is fitted on.

Two properties matter more than anything else here.

**It batches on the async boundary.** FortyGuard jobs are submit-then-poll, so
waiting for each one in turn would spend the whole sprint idle on the network.
We submit a batch, then collect it, turning a serial wait into a concurrent one.

**It is resumable and budget-guarded.** Every anchor-month costs 2,900 credits
of a finite 2,000,000, and a re-run that silently re-bought data already on disk
is the one mistake this sprint cannot afford. Completed months are skipped, and
the run refuses to start if the plan exceeds the remaining allowance.

Run:
    python -m ml.pipelines.backfill --months 12
    python -m ml.pipelines.backfill --months 12 --dry-run   # show cost, fetch nothing
"""
from __future__ import annotations

import argparse
import json
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

from ml.clients import fortyguard, laqn
from ml.clients.fortyguard import FortyGuardError

PROJECT_ROOT = Path(__file__).resolve().parents[2]
GRID_FILE = PROJECT_ROOT / "london.json"
DATA_DIR = PROJECT_ROOT / "data" / "anchors"

# How many FortyGuard jobs to have in flight at once. Their queue depth is
# undocumented, so this is deliberately modest — the win is already large
# (a batch of 8 collapses 8 sequential waits into one) and an overrun that
# triggers throttling would cost far more than the extra concurrency buys.
BATCH_SIZE = 8

# Point-query jobs have completed in seconds throughout testing; heatmaps are
# the slow ones. Keep this tight so a genuinely stuck job surfaces quickly
# rather than stalling a 384-call backfill.
ENV_POLL_TIMEOUT = 240

LAQN_SPECIES = ["O3", "PM25", "NO2", "PM10"]

# Parallelism for the LAQN pull. It is free and purely I/O bound, so the only
# reason not to raise this is politeness to a public service we rely on.
LAQN_WORKERS = 8


def load_grid() -> dict:
    if not GRID_FILE.exists():
        raise FileNotFoundError(
            f"{GRID_FILE.name} is missing. Build it first: python -m ml.tools.build_grid"
        )
    return json.loads(GRID_FILE.read_text(encoding="utf-8"))


def month_starts(months: int, end: date | None = None) -> list[date]:
    """The first day of each of the last `months` complete months, oldest first.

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


def _env_path(site_code: str, start: date) -> Path:
    return DATA_DIR / site_code / f"env_{start:%Y%m}.parquet"


def _laqn_path(site_code: str, start: date) -> Path:
    return DATA_DIR / site_code / f"laqn_{start:%Y%m}.parquet"


def pending_env_months(anchors: list[dict], starts: list[date]) -> list[tuple[dict, date]]:
    """Anchor-months we have not already bought."""
    return [
        (anchor, start)
        for anchor in anchors
        for start in starts
        if not _env_path(anchor["site_code"], start).exists()
    ]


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
        except FortyGuardError as exc:
            print(f"    ! submit failed {anchor['site_code']} {start:%Y-%m}: {exc}")
        time.sleep(0.4)  # gentle pacing; the API is async but the gateway is not

    rows = 0
    for anchor, start, job in submitted:
        try:
            result = fortyguard.wait(job, timeout_seconds=ENV_POLL_TIMEOUT)
            frame = fortyguard.env_params_frame(result)
        except FortyGuardError as exc:
            print(f"    ! {anchor['site_code']} {start:%Y-%m}: {exc}")
            continue

        if frame.empty:
            print(f"    ! {anchor['site_code']} {start:%Y-%m}: empty result")
            continue

        frame["site_code"] = anchor["site_code"]
        path = _env_path(anchor["site_code"], start)
        path.parent.mkdir(parents=True, exist_ok=True)
        frame.to_parquet(path, index=False)
        rows += len(frame)
        print(f"    + {anchor['site_code']} {start:%Y-%m}: {len(frame)} hours")

    return rows


def _fetch_one_laqn(anchor: dict, start: date) -> int:
    """Pull and persist one anchor-month of LAQN data. Returns rows written."""
    species = [s for s in LAQN_SPECIES if s in anchor["species"]]
    if not species:
        return 0

    path = _laqn_path(anchor["site_code"], start)
    if path.exists():
        return 0

    _, end = fortyguard.month_window(start)
    try:
        # LAQN's EndDate is exclusive, so ask for the following day.
        frame = laqn.fetch_site_species(
            anchor["site_code"], species, start, end + timedelta(days=1)
        )
    except Exception as exc:  # network flakiness shouldn't kill the whole run
        print(f"    ! LAQN {anchor['site_code']} {start:%Y-%m}: {exc}")
        return 0

    if frame.empty:
        return 0
    path.parent.mkdir(parents=True, exist_ok=True)
    frame.to_parquet(path, index=False)
    return len(frame)


def fetch_laqn_months(anchors: list[dict], starts: list[date]) -> int:
    """Pull LAQN ground truth for every anchor-month we're missing.

    Free — no credits — but it is one request per site-month-species, which runs
    to well over a thousand calls for a year of anchors. Sequentially that is
    the slowest step in the whole backfill despite costing nothing, so it runs
    on a thread pool: the work is pure network I/O, and LAQN is a public
    read-only API serving cached observations.

    Concurrency is kept modest out of courtesy to a free public service that
    this project depends on.
    """
    work = [(anchor, start) for anchor in anchors for start in starts]
    todo = [(a, s) for a, s in work if not _laqn_path(a["site_code"], s).exists()]
    if not todo:
        return 0

    print(f"  {len(todo)} anchor-months to pull ({len(work) - len(todo)} cached)")

    rows = 0
    done = 0
    with ThreadPoolExecutor(max_workers=LAQN_WORKERS) as pool:
        futures = {pool.submit(_fetch_one_laqn, a, s): (a, s) for a, s in todo}
        for future in as_completed(futures):
            rows += future.result()
            done += 1
            if done % 50 == 0:
                print(f"    {done}/{len(todo)} anchor-months, {rows:,} rows")
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description="Backfill Sirocco's paired archive")
    parser.add_argument("--months", type=int, default=12, help="months of history")
    parser.add_argument("--dry-run", action="store_true", help="report cost, fetch nothing")
    parser.add_argument("--laqn-only", action="store_true", help="skip FortyGuard, spend no credits")
    parser.add_argument("--max-calls", type=int, default=None, help="cap credit spend this run")
    args = parser.parse_args()

    grid = load_grid()
    anchors = grid["anchors"]
    starts = month_starts(args.months)

    print(f"Sirocco backfill — {len(anchors)} anchors x {args.months} months")
    print(f"  window: {starts[0]:%Y-%m} .. {starts[-1]:%Y-%m}")

    pending = pending_env_months(anchors, starts)
    cached = len(anchors) * len(starts) - len(pending)

    # Report the cache hit before applying --max-calls, so a capped run never
    # reads as though the remaining months were already bought.
    print(f"  already on disk : {cached} anchor-months")
    if args.max_calls and len(pending) > args.max_calls:
        print(f"  outstanding     : {len(pending)} anchor-months, capped to {args.max_calls} this run")
        pending = pending[: args.max_calls]

    cost = len(pending) * fortyguard.CREDITS_PER_CALL
    print(f"  to fetch        : {len(pending)} calls = {cost:,} credits")

    if not args.laqn_only and pending:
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

    print("\nLAQN ground truth (free)...")
    laqn_rows = fetch_laqn_months(anchors, starts)
    print(f"  {laqn_rows:,} rows")

    if args.laqn_only:
        return

    print(f"\nFortyGuard context ({len(pending)} calls, batches of {BATCH_SIZE})...")
    total = 0
    for index in range(0, len(pending), BATCH_SIZE):
        batch = pending[index : index + BATCH_SIZE]
        print(f"  batch {index // BATCH_SIZE + 1}/{-(-len(pending) // BATCH_SIZE)}")
        total += fetch_env_batch(batch)

    print(f"\ndone — {total:,} FortyGuard hours written to {DATA_DIR}")
    print(f"credits now: {fortyguard.credits_used()}")


if __name__ == "__main__":
    main()
