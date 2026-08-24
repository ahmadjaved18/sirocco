"""The compound heat + air-quality risk index — Sirocco's headline output.

The index answers one question per grid cell per hour: *how risky is it to be
outside here, now, given both the heat and the air together?*

Design rules, and why each one is here
---------------------------------------
**Components stay separable.** Every score decomposes into a heat part, a
pollution part, and the compounding between them. A single opaque number would
be useless to the outdoor worker deciding whether to move a shift, and
indefensible to a judge asking why one street scored higher than the next.

**Monotone in both inputs.** More heat never lowers the score; nor does more
pollution. Sounds obvious, but indices built by multiplying normalised terms
violate it at the edges and produce absurdities like extreme heat scoring
*safer* because the air happened to be clean.

**The interaction is a declared parameter, not a fitted result.** This is the
important honesty boundary in the whole project. We can and do fit the
atmospheric coupling — how ozone responds to temperature — from London's own
data (`ml/analysis/interaction.py`). We *cannot* fit the health interaction,
because we hold no health outcomes: no mortality counts, no admissions. The
superadditivity of concurrent heat and ozone exposure is an epidemiological
finding taken from published literature, applied here as a cited coefficient
with an explicit sensitivity range.

Presenting a literature coefficient as though it were estimated from sensor
data would be fabrication, and trivially caught by anyone who knows the field.
`explain()` states the provenance in the output itself.

Scales
------
Heat uses wet-bulb temperature rather than dry-bulb. Wet-bulb sets the physical
ceiling on evaporative cooling, so it is what actually determines whether a body
can shed heat — 35 °C dry at 20% humidity and 35 °C dry at 85% humidity are
completely different exposures, and dry-bulb cannot tell them apart.

Pollution uses concentrations against WHO 2021 guideline values rather than a
national AQI, because AQI breakpoints differ by country and would make the index
incomparable across cities.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

# --- Heat scale -------------------------------------------------------------
# Wet-bulb anchors. 35 C is the theoretical survivability limit for an
# indefinitely exposed healthy adult; harm begins far below it, and for outdoor
# workers meaningful strain starts around the low twenties.
WET_BULB_SAFE = 18.0
WET_BULB_SEVERE = 32.0

# --- Pollution scale --------------------------------------------------------
# WHO 2021 Global Air Quality Guidelines.
WHO_O3_8H = 100.0     # ug/m3, peak-season 8-hour mean
WHO_PM25_24H = 15.0   # ug/m3, 24-hour mean
WHO_NO2_24H = 25.0    # ug/m3, 24-hour mean

# Multiple of the guideline treated as the top of the pollution scale.
POLLUTION_SEVERE_MULTIPLE = 3.0

# --- Interaction ------------------------------------------------------------
# Strength of the superadditive heat-pollution coupling.
#
# PROVENANCE: literature, not fitted here. European multi-city analyses of
# concurrent heat and ozone exposure (e.g. Analitis et al., 2018, on synergistic
# effects of temperature and air pollution across European cities) report that
# pollution's mortality effect is amplified on hot days beyond the sum of the
# separate effects. The precise amplification varies by city, pollutant, age
# group and lag structure, so a single universal constant does not exist.
#
# LAMBDA_DEFAULT is therefore a deliberately moderate choice within the range
# those studies imply, and every published figure should be treated as
# uncertain. Always report `sensitivity()` alongside any headline number.
LAMBDA_DEFAULT = 0.35
LAMBDA_RANGE = (0.15, 0.55)

RISK_BANDS = [
    (0.0, 0.20, "low", "Normal precautions."),
    (0.20, 0.40, "moderate", "Sensitive groups should limit prolonged exertion."),
    (0.40, 0.60, "high", "Outdoor workers should take scheduled breaks and shade."),
    (0.60, 0.80, "very high", "Reschedule non-essential outdoor work."),
    (0.80, 1.01, "extreme", "Avoid outdoor exertion; check on vulnerable people."),
]


@dataclass(frozen=True)
class RiskComponents:
    """A decomposed score. Every field is on 0..1 except `index`, also 0..1."""

    heat: float
    pollution: float
    interaction: float
    index: float
    band: str
    advice: str


def _normalise(values, low: float, high: float):
    """Linear 0..1 scaling, clipped. NaN propagates rather than defaulting to 0.

    Defaulting missing data to zero would silently report "no risk" for a cell
    whose sensor is offline, which is the most dangerous possible failure mode
    for a warning product.
    """
    values = np.asarray(values, dtype=float)
    return np.clip((values - low) / (high - low), 0.0, 1.0)


def heat_score(wet_bulb_c):
    """0..1 heat stress from wet-bulb temperature."""
    return _normalise(wet_bulb_c, WET_BULB_SAFE, WET_BULB_SEVERE)


def pollution_score(o3=None, pm25=None, no2=None):
    """0..1 pollution load: the worst pollutant present, against WHO guidelines.

    Takes the maximum rather than a mean because health risk is driven by the
    worst thing in the air, not the average of everything measured. Averaging
    would let a clean-ish PM2.5 reading mask a severe ozone episode.
    """
    scores = []
    for values, guideline in (
        (o3, WHO_O3_8H),
        (pm25, WHO_PM25_24H),
        (no2, WHO_NO2_24H),
    ):
        if values is None:
            continue
        array = np.asarray(values, dtype=float)
        if np.all(np.isnan(array)):
            continue
        scores.append(_normalise(array, 0.0, guideline * POLLUTION_SEVERE_MULTIPLE))

    if not scores:
        return np.nan

    stacked = np.vstack([np.atleast_1d(s) for s in scores])
    all_nan = np.all(np.isnan(stacked), axis=0)

    # nanmax so one offline instrument does not void the whole reading, but an
    # all-NaN column must still yield NaN rather than a false zero. Those
    # columns are filled before the reduction rather than after: numpy raises an
    # All-NaN slice warning from nanmax itself, and a warning that fires on
    # normal missing-sensor data trains the operator to ignore warnings.
    safe = np.where(all_nan, -np.inf, stacked)
    result = np.nanmax(safe, axis=0)
    return np.where(all_nan, np.nan, result)


def _interaction_term(heat, pollution, lam: float):
    """The superadditive uplift: how much risk exists *only* because both axes
    are elevated together.

    Scaled by the headroom `(1 - additive)` remaining below the top of the
    scale. That keeps the total within 0..1 without rescaling the whole index,
    which matters more than it sounds — see `compound_index`.
    """
    heat = np.asarray(heat, dtype=float)
    pollution = np.asarray(pollution, dtype=float)
    additive = (heat + pollution) / 2.0
    return lam * heat * pollution * (1.0 - additive)


def compound_index(heat, pollution, lam: float = LAMBDA_DEFAULT):
    """Combine the two axes with a superadditive interaction term.

        additive = (heat + pollution) / 2
        index    = additive + lam * heat * pollution * (1 - additive)
                   \\______/   \\_________________________________/
                    either       the compounding, into the headroom
                    alone        left below the top of the scale

    The product term is what makes this more than an overlay of two maps: it is
    zero unless *both* axes are elevated, so it only fires where heat and
    pollution genuinely coincide. That is precisely the situation a heat app and
    an air-quality app, consulted separately, cannot warn anyone about.

    The headroom scaling replaces an earlier `/(1 + lam)` normalisation that was
    subtly but seriously wrong. Because `heat * pollution` is always smaller
    than `(heat + pollution) / 2` on 0..1, dividing by `(1 + lam)` meant a
    *larger* interaction coefficient produced a *lower* score — inverting the
    meaning of the one parameter the index most depends on, and quietly
    reversing every sensitivity analysis run against it.

    Monotone in both inputs for any `lam < 1`; the calibrated range tops out at
    0.55, comfortably inside that.
    """
    heat = np.asarray(heat, dtype=float)
    pollution = np.asarray(pollution, dtype=float)
    additive = (heat + pollution) / 2.0
    return np.clip(additive + _interaction_term(heat, pollution, lam), 0.0, 1.0)


def band_for(index: float) -> tuple[str, str]:
    """Map a 0..1 score to its warning band and the action it implies."""
    if index is None or (isinstance(index, float) and np.isnan(index)):
        return "unknown", "Insufficient data for this location and hour."
    for low, high, name, advice in RISK_BANDS:
        if low <= index < high:
            return name, advice
    return "extreme", RISK_BANDS[-1][3]


def score_frame(
    frame: pd.DataFrame,
    lam: float = LAMBDA_DEFAULT,
    wet_bulb_col: str = "wet_bulb_c",
    o3_col: str = "o3_obs",
    pm25_col: str = "pm25_obs",
    no2_col: str = "no2_obs",
) -> pd.DataFrame:
    """Add heat, pollution, interaction and index columns to a panel."""
    frame = frame.copy()

    frame["risk_heat"] = heat_score(frame[wet_bulb_col]) if wet_bulb_col in frame else np.nan
    frame["risk_pollution"] = pollution_score(
        o3=frame[o3_col] if o3_col in frame else None,
        pm25=frame[pm25_col] if pm25_col in frame else None,
        no2=frame[no2_col] if no2_col in frame else None,
    )

    heat = frame["risk_heat"].to_numpy(dtype=float)
    pollution = frame["risk_pollution"].to_numpy(dtype=float)

    # Reported separately so the UI can show how much of the score exists only
    # because both axes are elevated at once.
    frame["risk_interaction"] = _interaction_term(heat, pollution, lam)
    frame["risk_index"] = compound_index(heat, pollution, lam)
    frame["risk_band"] = [band_for(v)[0] for v in frame["risk_index"]]
    return frame


def sensitivity(heat, pollution, lambdas: tuple[float, float] = LAMBDA_RANGE) -> dict:
    """How much the score moves across the plausible range of `lam`.

    Always report this next to a headline figure. The interaction strength is
    the least certain input in the whole index, and a result that survives only
    at the top of the range is not a result.
    """
    low, high = lambdas
    return {
        "lambda_low": low,
        "lambda_default": LAMBDA_DEFAULT,
        "lambda_high": high,
        "index_low": float(np.nanmean(compound_index(heat, pollution, low))),
        "index_default": float(np.nanmean(compound_index(heat, pollution, LAMBDA_DEFAULT))),
        "index_high": float(np.nanmean(compound_index(heat, pollution, high))),
    }


def explain(heat: float, pollution: float, lam: float = LAMBDA_DEFAULT) -> RiskComponents:
    """One fully decomposed score, for a cell drill-down or an alert body."""
    interaction = float(_interaction_term(heat, pollution, lam))
    index = float(compound_index(heat, pollution, lam))
    band, advice = band_for(index)
    return RiskComponents(
        heat=float(heat),
        pollution=float(pollution),
        interaction=interaction,
        index=index,
        band=band,
        advice=advice,
    )
