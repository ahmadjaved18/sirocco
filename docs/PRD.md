# Sirocco — Product Requirements

*FortyGuard Hackathon '26 · Phoenix, Arizona · solo build*

Tracks: **Government & Environment** × **Model Designing** × **Data Analysis &
Correlation**

---

## 1. Problem

Phoenix is the hottest major city in the United States. Our own archive recorded
**47.8 °C (118 °F)** this summer. Maricopa County has run heat-death
surveillance since 2006 and logged **40 deaths by July 2026**, with outdoor
workers — construction, landscaping, delivery, agriculture — named as a primary
at-risk group in its own reports.

Arizona has **no state-level outdoor heat standard**, and the federal OSHA rule
is still phasing in. Employers schedule crews on guesswork.

Meanwhile heat and air pollution are tracked, forecast and warned about
separately, by different agencies, usually as one city-wide number. That
separation is wrong three ways:

1. **Heat manufactures pollution.** Ozone forms photochemically; formation
   accelerates with temperature and sunlight.
2. **Heat raises the dose.** Elevated temperature increases respiratory rate, so
   identical concentration delivers more pollutant per hour.
3. **The combination is superadditive.** Concurrent exposure produces excess
   mortality beyond the sum of the separate effects.

**Nobody scheduling outdoor work can see the one number that matters: compound
risk, at this site, in the hours ahead.**

## 2. Users

| User | Need | Why they'd adopt |
|---|---|---|
| Outdoor employers — construction, landscaping, utilities | Which hours to schedule a shift | Duty-of-care exposure with no state standard and no tooling |
| County / municipal public health | Where to place cooling relief | Targeting currently uses composite indices that we show don't predict exposure |
| Sensitive residents | When their own street is worst | City averages hide the block-level answer |

## 3. Deliverables

**D1 — Compound risk index.** Per tile, per hour, decomposing into heat,
pollution, and the interaction between them. Monotone in both inputs; the
interaction term fires only when both are elevated. *Built.*

**D2 — Hyperlocal risk surface.** 8,287 tiles at 100 m across 24 hours, fusing
FortyGuard temperature with EPA-measured pollution and census-tract
vulnerability. *Built.*

**D3 — Shift planner.** Given a site and shift length, the window with least
compound exposure. On the demo day, moving an 8-hour shift from 08:00 to 22:00
cuts exposure **27.6%**. *Built.*

**D4 — Forward view.** Today plus the remaining local hours across 23 monitors,
with the observed/forecast boundary drawn explicitly. *Built.*

**D5 — Interaction analysis.** The heat-ozone coupling and compound exceedance,
fitted on 125,185 paired hours. *Built.*

## 4. Results

| Finding | Value |
|---|---|
| Heat → ozone coupling, controlled | **0.77 ± 0.02 µg/m³/°C** (t=36.9, n=45,908) |
| Same, uncontrolled | 2.20 — most of it confounding |
| Compound exceedance above 40 °C | **5.9× median lift** across 19 monitors |
| Night heat × households without a vehicle | r = **+0.43**, p = 0.039 |
| Night heat × composite vulnerability index | r = +0.19, p = 0.38 — **no signal** |

Two results are worth stating as findings rather than features.

**The hyperlocal signal is nocturnal.** Spread across the surface is ~0.6 °C at
midday and up to 2.78 °C after midnight. Overnight heat is what drives heat
mortality, because it removes the body's recovery window — so the hours that
matter most are the ones a daytime map misses. Duration is sharper still:
FortyGuard's `persistence` layer shows blocks enduring **2.6 to 5.4 consecutive
hours above 40 °C** on a day when instantaneous temperature varied by under 1 °C.

**The standard vulnerability index predicts neither hazard.** Specific mechanisms
do, and they point at different neighbourhoods: households without cars are
where nights stay hot; older residents are where ozone is worst. A relief
programme targeted by composite score would misallocate on both counts.

> The equity result is exploratory — n = 20–24 monitors, uncorrected for
> multiple comparisons, and neither association survives a strict Bonferroni
> threshold. A direction worth confirming, not a settled result.

## 5. Scope

**In:** one metro, built deep. A 32 mi² demo AOI at 100 m, 24 anchor monitors
across the wider valley, twelve months of paired archive.

**Out:** multi-city rollout, mobile apps, personal health profiles, indoor risk,
accounts or auth. No database — surfaces are precomputed and read-only.

## 6. Constraints that shaped the build

| Constraint | Consequence |
|---|---|
| FortyGuard coverage is **US only**, unenforced by `env_params` | Cost a day and a city; see [API_NOTES.md](API_NOTES.md) |
| Credits are **per call**, not per datapoint | Always request the widest window |
| Heatmaps bill **on submission** | Persist every `activity_id` |
| Heatmap tiles **lag one day** | Forward view is at anchors, not tiles |
| EPA publishes **months in arrears** | Today's pollution uses FortyGuard's modelled AQI, flagged as such |
| No health outcome data | The interaction coefficient is cited, never presented as fitted |

## 7. Success criteria

1. **The interaction is measured, not asserted** — from Phoenix's own data, with
   controls, and with the uncontrolled figure shown beside it. ✅
2. **The surface is genuinely hyperlocal** — and where it isn't, the product says
   so, per cell. ✅
3. **It produces a decision, not a dashboard** — a shift window a foreman can
   act on. ✅
4. **It deploys** — one API key, no database, static files. ✅
