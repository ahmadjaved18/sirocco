"""Answer the question an outdoor crew actually has: when should we work?

A risk map tells you today is dangerous. It does not tell you what to *do*
about it, and "don't go outside" is not advice you can give a roofing crew or a
landscaping contractor — the work still has to happen. The useful question is
narrower and answerable: **given this location and an N-hour shift, which window
today carries the least compound exposure?**

That reframing is what makes this deployable rather than informational. Phoenix
has no state-level outdoor heat standard and federal OSHA's rule is still
phasing in, so employers are making these calls with no tooling at all.

Two design decisions worth stating
-----------------------------------
**Mean exposure over the window, not peak.** A shift that touches a severe hour
briefly is different from one that sits in moderate risk for eight hours, and
the health literature tracks cumulative exposure. The peak is reported alongside
so a caller can apply their own ceiling rule.

**Windows may wrap past midnight.** Phoenix's hyperlocal heat signal is
nocturnal, so the safest window for some cells genuinely starts in the evening.
Refusing to wrap would silently exclude the answer the data actually supports.

Output feeds the web app, which lets a user click any tile and see its own
24-hour curve with the recommendation marked.
"""
from __future__ import annotations

import argparse
import json
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SURFACE_JSON = PROJECT_ROOT / "web" / "public" / "surfaces"

# Shift lengths a real crew schedules. 4 is a half-shift, 8 a full one, 6 the
# common compromise on heat-restricted days.
SHIFT_LENGTHS = (4, 6, 8)

HOURS_IN_DAY = 24


def load_day(day: date) -> tuple[pd.DataFrame, dict]:
    """Rebuild a tile x hour matrix from the exported hourly surfaces."""
    stamp = f"{day:%Y%m%d}"
    risk_rows, temp_rows, hours = [], [], []
    lat = lon = None
    meta: dict = {}

    for hour in range(HOURS_IN_DAY):
        path = SURFACE_JSON / f"{stamp}_{hour:02d}.json"
        if not path.exists():
            continue
        payload = json.loads(path.read_text(encoding="utf-8"))
        if lat is None:
            lat, lon = payload["lat"], payload["lon"]
            meta = {
                "date": payload["date"],
                "timezone": payload["timezone"],
                "n_tiles": payload["n_tiles"],
            }
        elif len(payload["lat"]) != len(lat):
            # Grid changed between hours: joining by index would silently pair
            # different places together.
            raise ValueError(f"hour {hour} has {len(payload['lat'])} tiles, expected {len(lat)}")

        hours.append(hour)
        risk_rows.append([np.nan if v is None else v for v in payload["r"]])
        temp_rows.append([np.nan if v is None else v for v in payload["t"]])

    if not hours:
        raise FileNotFoundError(f"no exported surfaces for {day} — run risk_surface first")

    # (tiles x hours)
    risk = np.array(risk_rows, dtype=float).T
    temp = np.array(temp_rows, dtype=float).T
    frame = pd.DataFrame({"lat": lat, "lon": lon})
    meta["hours"] = hours
    return frame, {"risk": risk, "temp": temp, "hours": hours, **meta}


def best_window(series: np.ndarray, length: int) -> tuple[int, float, float]:
    """Lowest-mean-exposure window of `length` hours. Returns (start, mean, peak).

    Wraps past midnight on purpose — see the module docstring. A window whose
    hours are all missing scores as NaN rather than winning by default, which is
    the failure mode that would send a crew out into unmeasured conditions.
    """
    doubled = np.concatenate([series, series])
    best_start, best_mean, best_peak = 0, np.inf, np.nan

    for start in range(HOURS_IN_DAY):
        window = doubled[start : start + length]
        if np.all(np.isnan(window)):
            continue
        mean = float(np.nanmean(window))
        if mean < best_mean:
            best_start, best_mean, best_peak = start, mean, float(np.nanmax(window))

    if not np.isfinite(best_mean):
        return 0, float("nan"), float("nan")
    return best_start, best_mean, best_peak


def worst_window(series: np.ndarray, length: int) -> tuple[int, float]:
    """Highest-mean-exposure window — the contrast that makes the advice land."""
    doubled = np.concatenate([series, series])
    worst_start, worst_mean = 0, -np.inf
    for start in range(HOURS_IN_DAY):
        window = doubled[start : start + length]
        if np.all(np.isnan(window)):
            continue
        mean = float(np.nanmean(window))
        if mean > worst_mean:
            worst_start, worst_mean = start, mean
    return worst_start, (worst_mean if np.isfinite(worst_mean) else float("nan"))


def plan_tile(risk_series: np.ndarray, length: int) -> dict:
    """The recommendation for one tile and one shift length."""
    start, mean, peak = best_window(risk_series, length)
    w_start, w_mean = worst_window(risk_series, length)

    # How much exposure a crew avoids by moving off the worst window. Reported
    # as a reduction against the worst rather than against the daily average,
    # because the worst window is what an unplanned shift tends to land on.
    reduction = (
        round(100 * (w_mean - mean) / w_mean, 1)
        if np.isfinite(mean) and np.isfinite(w_mean) and w_mean > 0
        else None
    )

    return {
        "shift_hours": length,
        "best_start": start,
        "best_end": (start + length) % HOURS_IN_DAY,
        "best_mean_risk": None if not np.isfinite(mean) else round(mean, 3),
        "best_peak_risk": None if not np.isfinite(peak) else round(peak, 3),
        "worst_start": w_start,
        "worst_mean_risk": None if not np.isfinite(w_mean) else round(w_mean, 3),
        "reduction_pct": reduction,
    }


def build(day: date) -> dict:
    """Per-tile 24-hour profiles plus precomputed recommendations."""
    frame, data = load_day(day)
    risk, temp = data["risk"], data["temp"]
    n_tiles = risk.shape[0]

    # Flattened tile-major so the client can slice tile i as [i*24:(i+1)*24]
    # without shipping a nested array's punctuation.
    flat_risk = [None if np.isnan(v) else round(float(v), 3) for v in risk.reshape(-1)]
    flat_temp = [None if np.isnan(v) else round(float(v), 1) for v in temp.reshape(-1)]

    plans: dict[str, list] = {}
    for length in SHIFT_LENGTHS:
        starts, means, reductions = [], [], []
        for i in range(n_tiles):
            plan = plan_tile(risk[i], length)
            starts.append(plan["best_start"])
            means.append(plan["best_mean_risk"])
            reductions.append(plan["reduction_pct"])
        plans[str(length)] = {
            "best_start": starts,
            "best_mean_risk": means,
            "reduction_pct": reductions,
        }

    # City-wide summary, for the headline the UI shows before anything is clicked.
    citywide = np.nanmean(risk, axis=0)
    summary = {str(length): plan_tile(citywide, length) for length in SHIFT_LENGTHS}

    return {
        "date": data["date"],
        "timezone": data["timezone"],
        "n_tiles": n_tiles,
        "hours": data["hours"],
        "note": "risk/temp are flattened tile-major: tile i occupies [i*24, i*24+24)",
        "lat": [round(float(v), 5) for v in frame["lat"]],
        "lon": [round(float(v), 5) for v in frame["lon"]],
        "risk": flat_risk,
        "temp": flat_temp,
        "citywide_hourly": [None if np.isnan(v) else round(float(v), 3) for v in citywide],
        "citywide_plans": summary,
        "plans": plans,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Build Sirocco shift-planning profiles")
    parser.add_argument("--date", required=True)
    args = parser.parse_args()

    day = date.fromisoformat(args.date)
    payload = build(day)

    path = SURFACE_JSON / f"{day:%Y%m%d}_profiles.json"
    path.write_text(json.dumps(payload, separators=(",", ":")), encoding="utf-8")

    size_mb = path.stat().st_size / 1_048_576
    print(f"wrote {path.name}: {payload['n_tiles']:,} tiles x {len(payload['hours'])}h ({size_mb:.1f} MB)")
    print()
    for length, plan in payload["citywide_plans"].items():
        print(
            f"  {length}h shift — safest {plan['best_start']:02d}:00-{plan['best_end']:02d}:00 "
            f"(mean risk {plan['best_mean_risk']}), worst starts {plan['worst_start']:02d}:00 "
            f"(mean {plan['worst_mean_risk']}) — avoids {plan['reduction_pct']}%"
        )


if __name__ == "__main__":
    main()
