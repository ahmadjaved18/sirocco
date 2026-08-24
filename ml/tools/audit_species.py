"""Measure what LAQN sites actually record, as opposed to what they claim.

The site metadata lists which species an instrument is *configured* for, and
that list is not a promise of data. Auditing the network revealed both failure
modes:

  BT4  advertises O3 and has delivered ~1% of hours in every period tested —
       a phantom instrument that would silently consume an anchor slot
  GN3  delivered 85-100% of hours through May 2026, then dropped to zero in
       July when the instrument failed

Selecting anchors on the metadata claim would have spent real credits pairing
FortyGuard context against columns that are almost entirely null. Since ozone
exists at only 19 sites in the whole network, losing even a few slots to
phantoms materially weakens the heat-ozone analysis.

This audit is free — LAQN needs no key — so it runs before any paid backfill
and feeds measured completeness into `build_grid`.

Run:  python -m ml.tools.audit_species --months 12
"""
from __future__ import annotations

import argparse
import json
from datetime import date, timedelta
from pathlib import Path

from ml.clients import laqn

OUTPUT = Path(__file__).resolve().parents[2] / "data" / "species_audit.json"

# Sampling months rather than pulling the whole window keeps the audit quick
# while still catching instruments that die partway through the period.
PROBE_MONTHS = 4


def _probe_windows(months: int) -> list[tuple[date, date]]:
    """Evenly spaced month-long probes across the backfill window."""
    today = date.today()
    first_of_month = date(today.year, today.month, 1)

    windows = []
    step = max(1, months // PROBE_MONTHS)
    for index in range(PROBE_MONTHS):
        months_back = months - (index * step)
        cursor = first_of_month
        for _ in range(months_back):
            cursor = (cursor - timedelta(days=1)).replace(day=1)
        # End of that month.
        if cursor.month == 12:
            end = date(cursor.year + 1, 1, 1) - timedelta(days=1)
        else:
            end = date(cursor.year, cursor.month + 1, 1) - timedelta(days=1)
        windows.append((cursor, end))
    return windows


def audit(species_list: list[str], months: int) -> dict:
    """For each site and species, the fraction of hours actually returned."""
    sites = {site.code: site for site in laqn.list_sites()}
    windows = _probe_windows(months)

    results: dict[str, dict] = {}
    for species in species_list:
        codes = laqn.sites_measuring(species)
        print(f"{species}: auditing {len(codes)} claimed sites across {len(windows)} probe months")

        for code in codes:
            site = sites.get(code)
            if site is None:
                continue

            valid = 0
            possible = 0
            per_window = []
            for start, end in windows:
                hours = ((end - start).days + 1) * 24
                possible += hours
                try:
                    frame = laqn.fetch_series(code, species, start, end)
                    count = len(frame)
                except Exception:
                    count = 0
                valid += count
                per_window.append({"month": f"{start:%Y-%m}", "pct": round(100 * count / hours, 1)})

            completeness = round(100 * valid / possible, 1) if possible else 0.0
            entry = results.setdefault(
                code,
                {
                    "site_code": code,
                    "name": site.name,
                    "site_type": site.site_type,
                    "lat": site.lat,
                    "lon": site.lon,
                    "species": {},
                },
            )
            entry["species"][species] = {
                "completeness_pct": completeness,
                "by_month": per_window,
                # A site can average well yet be dead in recent months, which
                # matters for a live product. Track the newest probe separately.
                "latest_pct": per_window[-1]["pct"] if per_window else 0.0,
            }
            flag = "" if completeness >= 50 else "  <-- sparse"
            print(f"   {code:5} {completeness:5.1f}%  latest {entry['species'][species]['latest_pct']:5.1f}%{flag}")

    return results


def main() -> None:
    parser = argparse.ArgumentParser(description="Audit LAQN species availability")
    parser.add_argument("--months", type=int, default=12)
    parser.add_argument("--species", nargs="+", default=["O3", "PM25", "NO2", "PM10"])
    args = parser.parse_args()

    results = audit(args.species, args.months)

    # Merge into any existing audit rather than replacing it. Auditing one
    # species at a time is the normal workflow, since each pass is slow, and a
    # plain overwrite would silently discard the previous species' findings.
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    if OUTPUT.exists():
        existing = json.loads(OUTPUT.read_text(encoding="utf-8"))
        for code, entry in results.items():
            if code in existing:
                existing[code]["species"].update(entry["species"])
            else:
                existing[code] = entry
        results = existing

    OUTPUT.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")

    print(f"\nwrote {OUTPUT}")
    for species in args.species:
        usable = [
            code
            for code, entry in results.items()
            if entry["species"].get(species, {}).get("completeness_pct", 0) >= 50
        ]
        claimed = [code for code, entry in results.items() if species in entry["species"]]
        print(f"  {species}: {len(usable)} usable (>=50%) of {len(claimed)} claimed")


if __name__ == "__main__":
    main()
