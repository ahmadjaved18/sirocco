"""Thermal stress calculations, and recovery of dry-bulb temperature.

Two jobs.

**Thermal stress metrics.** Heat index and wet-bulb temperature are what heat
physiology actually responds to. Dry-bulb temperature alone is a poor predictor
of harm: 35 °C at 20% humidity and 35 °C at 80% humidity are different events,
because sweat evaporates freely in one and barely at all in the other. Wet-bulb
is the honest ceiling — sustained wet-bulb above ~35 °C is survivable for
essentially no one, regardless of fitness or acclimatisation.

**Dry-bulb recovery.** This is the contingency for a real operational risk.
FortyGuard's `/v1/env_params` requires a temperature as *input* and returns its
own wet-bulb and relative humidity computed from an internal temperature it
never exposes. Meanwhile `/v1/heatmap` — the only endpoint that publishes
temperature directly — has proven extremely slow (jobs pending 95+ minutes).

Because Stull's wet-bulb formula is strictly increasing in dry-bulb temperature
at fixed humidity, the mapping inverts: given the wet-bulb and humidity that
`env_params` returns, we can solve back for the dry-bulb temperature FortyGuard
used. That turns a point query into a temperature source, so the analysis is not
hostage to the heatmap queue.

It recovers temperature *at anchor points*, not a continuous surface — the 60 m
surface still needs the heatmap. State that limit plainly rather than implying
the fallback is equivalent.

Reference:
    Stull, R. (2011). "Wet-Bulb Temperature from Relative Humidity and Air
    Temperature." Journal of Applied Meteorology and Climatology, 50(11).
    Valid roughly -20..50 °C and 5..99% RH, which covers London comfortably.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

# Stull's stated validity envelope. Outside it the approximation degrades, so
# results are returned as NaN rather than as a confidently wrong number.
STULL_TEMP_MIN, STULL_TEMP_MAX = -20.0, 50.0
STULL_RH_MIN, STULL_RH_MAX = 5.0, 99.0

# Bisection bounds for the inversion. Wider than any London hour to leave room
# at the extremes without wasting iterations.
SEARCH_TEMP_MIN, SEARCH_TEMP_MAX = -25.0, 60.0
SEARCH_ITERATIONS = 40  # 85 K span halved 40 times resolves far below 0.001 K


def wet_bulb_stull(temp_c, rh_pct):
    """Wet-bulb temperature (°C) from dry-bulb (°C) and relative humidity (%)."""
    temp_c = np.asarray(temp_c, dtype=float)
    rh_pct = np.asarray(rh_pct, dtype=float)

    wet_bulb = (
        temp_c * np.arctan(0.151977 * np.sqrt(rh_pct + 8.313659))
        + np.arctan(temp_c + rh_pct)
        - np.arctan(rh_pct - 1.676331)
        + 0.00391838 * np.power(rh_pct, 1.5) * np.arctan(0.023101 * rh_pct)
        - 4.686035
    )

    outside = (
        (temp_c < STULL_TEMP_MIN)
        | (temp_c > STULL_TEMP_MAX)
        | (rh_pct < STULL_RH_MIN)
        | (rh_pct > STULL_RH_MAX)
    )
    return np.where(outside, np.nan, wet_bulb)


def dry_bulb_from_wet_bulb(wet_bulb_c, rh_pct):
    """Invert Stull's formula: recover dry-bulb (°C) from wet-bulb and humidity.

    Vectorised bisection. Stull's wet-bulb is monotonically increasing in
    dry-bulb at fixed humidity, so a bracketed search converges without needing
    derivatives and cannot land on a spurious root.

    This is the fallback temperature source when `/v1/heatmap` is unavailable —
    see the module docstring. Returns NaN where inputs are missing or the
    solution falls outside Stull's validity envelope.
    """
    wet_bulb_c = np.asarray(wet_bulb_c, dtype=float)
    rh_pct = np.asarray(rh_pct, dtype=float)

    low = np.full(wet_bulb_c.shape, SEARCH_TEMP_MIN, dtype=float)
    high = np.full(wet_bulb_c.shape, SEARCH_TEMP_MAX, dtype=float)

    for _ in range(SEARCH_ITERATIONS):
        mid = (low + high) / 2.0
        # Evaluate the forward formula directly rather than via wet_bulb_stull,
        # whose validity mask would inject NaN mid-search and stall bisection.
        guess = (
            mid * np.arctan(0.151977 * np.sqrt(rh_pct + 8.313659))
            + np.arctan(mid + rh_pct)
            - np.arctan(rh_pct - 1.676331)
            + 0.00391838 * np.power(rh_pct, 1.5) * np.arctan(0.023101 * rh_pct)
            - 4.686035
        )
        too_low = guess < wet_bulb_c
        low = np.where(too_low, mid, low)
        high = np.where(too_low, high, mid)

    result = (low + high) / 2.0

    invalid = (
        np.isnan(wet_bulb_c)
        | np.isnan(rh_pct)
        | (rh_pct < STULL_RH_MIN)
        | (rh_pct > STULL_RH_MAX)
        | (result <= SEARCH_TEMP_MIN + 0.1)   # bisection pinned at a bound means
        | (result >= SEARCH_TEMP_MAX - 0.1)   # no solution exists in range
    )
    return np.where(invalid, np.nan, result)


def heat_index(temp_c, rh_pct):
    """NWS heat index ("feels like") in °C.

    The Rothfusz regression, which the US National Weather Service uses. It is
    only meaningful in warm conditions; below ~26.7 °C the NWS substitutes a
    simpler form, and this returns the dry-bulb temperature there rather than
    the regression's nonsense values.
    """
    temp_c = np.asarray(temp_c, dtype=float)
    rh_pct = np.asarray(rh_pct, dtype=float)
    temp_f = temp_c * 9.0 / 5.0 + 32.0

    hi_f = (
        -42.379
        + 2.04901523 * temp_f
        + 10.14333127 * rh_pct
        - 0.22475541 * temp_f * rh_pct
        - 0.00683783 * temp_f**2
        - 0.05481717 * rh_pct**2
        + 0.00122874 * temp_f**2 * rh_pct
        + 0.00085282 * temp_f * rh_pct**2
        - 0.00000199 * temp_f**2 * rh_pct**2
    )

    # Low-humidity and high-humidity corrections the NWS applies.
    # `np.where` evaluates both branches, so the radicand is clipped at zero
    # first — outside the correction's band it would otherwise go negative and
    # raise an invalid-value warning on values that are then discarded anyway.
    dry = (rh_pct < 13) & (temp_f >= 80) & (temp_f <= 112)
    radicand = np.clip((17 - np.abs(temp_f - 95)) / 17, 0.0, None)
    hi_f = np.where(dry, hi_f - ((13 - rh_pct) / 4) * np.sqrt(radicand), hi_f)
    humid = (rh_pct > 85) & (temp_f >= 80) & (temp_f <= 87)
    hi_f = np.where(humid, hi_f + ((rh_pct - 85) / 10) * ((87 - temp_f) / 5), hi_f)

    hi_c = (hi_f - 32.0) * 5.0 / 9.0
    return np.where(temp_c < 26.7, temp_c, hi_c)


def add_thermal_columns(frame: pd.DataFrame) -> pd.DataFrame:
    """Add recovered dry-bulb and derived thermal stress metrics to a panel.

    Recovers `temp_c` from FortyGuard's wet-bulb and humidity, then recomputes
    the heat index from it. We recompute rather than trusting the API's
    `heat_index_c`, because that field is calculated from whatever temperature
    the caller supplied — a nominal 25.0 during backfill — and is therefore
    meaningless in the archive.
    """
    frame = frame.copy()
    if "wet_bulb_c" not in frame or "humidity" not in frame:
        return frame

    frame["temp_c"] = dry_bulb_from_wet_bulb(frame["wet_bulb_c"], frame["humidity"])
    frame["heat_index_c"] = heat_index(frame["temp_c"], frame["humidity"])

    # Wet-bulb depression: how much evaporative cooling the air still allows.
    # Small values mean sweat stops working, which is the mechanism that makes
    # humid heat lethal well below the temperatures dry heat needs.
    frame["wet_bulb_depression"] = frame["temp_c"] - frame["wet_bulb_c"]
    return frame
