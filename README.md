# Sirocco — compound heat + air quality risk, Phoenix

> Heat and dirty air are one risk, not two. Sirocco measures how they compound,
> forecasts the result at 100 m resolution, and shows who it reaches.
>
> **FortyGuard Hackathon '26** · Government & Environment × Model Designing ×
> Data Analysis & Correlation

---

## The problem

Heat and air pollution are tracked, forecast and warned about **separately**, by
different agencies, usually as a single city-wide number. The evidence says that
separation is wrong three times over:

1. **Heat manufactures pollution.** Ground-level ozone forms photochemically;
   formation accelerates with temperature and sunlight.
2. **Heat increases the dose.** Elevated temperature raises respiratory rate, so
   the same concentration delivers more pollutant per hour of exposure.
3. **The combination is superadditive.** Concurrent heat and ozone exposure
   produces excess mortality beyond the sum of the separate effects.

And the risk is **hyperlocal**. Nobody planning an outdoor work shift can
currently see the one number that matters: compound risk, here, in the next few
hours.

## What we measured

Everything below is fitted on **125,185 paired hours** across **24 EPA
monitors** in the Phoenix metro, Aug 2025 – Jun 2026.

### Heat manufactures ozone — 0.77 µg/m³ per °C

| | slope | t | n |
|---|---|---|---|
| **Controlled** (hour, weekend, season, seasonal irradiance) | **0.77 ± 0.02** | 36.9 | 45,908 |
| Uncontrolled | 2.20 ± 0.01 | 193.1 | 45,908 |

Most of the naive association is confounding — sunny anticyclonic weather raises
both — and reporting the controlled figure is the point. Fitted on daylight
hours (09:00–18:00 local), because photochemistry needs sun.

### They arrive together — 5.9× more often than chance

Above **40 °C** (NWS Heat Advisory territory for Phoenix), ozone exceeds the WHO
guideline far more often than independence predicts:

| | value |
|---|---|
| Median lift across 19 monitors | **5.88×** |
| Range | 2.80× – 9.11× |

Every quoted monitor has ≥30 joint hours. Lift divides two small probabilities,
so thin evidence produces enormous unstable numbers — the raw joint counts ship
alongside every ratio, and anything below the threshold is flagged unreliable
rather than quietly included.

### Who it reaches — the composite index misses them

| Relationship | r | 95% CI | p |
|---|---|---|---|
| Night heat × **% households without a vehicle** | **+0.43** | [+0.02, +0.72] | **0.039** |
| Ozone × **population 65+** | **+0.48** | [+0.07, +0.76] | **0.026** |
| Night heat × SVI composite | +0.19 | [−0.24, +0.56] | 0.38 |
| Ozone × SVI composite | −0.29 | [−0.65, +0.17] | 0.21 |

**The summary vulnerability index predicts neither hazard.** Two specific
mechanisms do, and they point at *different neighbourhoods*: households without
cars are where nights stay hot; older residents are where ozone is worst.

The operational consequence is concrete — **a relief programme targeted by
composite vulnerability score would misallocate on both counts.** Target by
mechanism and by hazard, not by an index that averages them away.

> Exploratory: n = 20–24 monitors, and not corrected for multiple comparisons.
> Neither association survives a strict Bonferroni threshold. Treat as a
> direction worth confirming on a larger monitor set, not a settled result.

### The hyperlocal signal is nocturnal

Spread across ~8,300 tiles on 22 Aug 2025:

| Local hour | Spread |
|---|---|
| Midday | ~0.6 °C |
| 20:00 | 1.85 °C |
| **02:00** | **2.78 °C** |

Daytime air is well-mixed and near-uniform; after sunset built-up areas
re-radiate stored heat while open desert cools fast. This matters because
**overnight heat is what drives heat mortality** — it removes the body's
recovery window. The hours that matter most are the ones a daytime map misses.

## The product

**Today, and the hours ahead.** `env_params` returns the full local day per
location, so past hours are analysis and the remainder is forecast — asking
early morning gives ~20 hours of lead time across all 24 monitors, with the
observed/forecast boundary drawn explicitly on the chart. On top of that sits a
**shift planner**: pick a site and a shift length, get the window with the least
compound exposure. On the demo day an 8-hour shift starting 22:00 rather than
08:00 cuts exposure 27.6%.

Measured horizon, not assumed: today returns 24 hourly rows; **tomorrow's job
fails and the day after is rejected at submit**, so the horizon ends at local
midnight. The `/v1/heatmap` tile grid lags a further day — a request for today
returns `Completed` with zero features whether the hour asked for is past or
future — which is why the forward view is computed at monitor anchors rather
than as a tile surface.

An interactive risk surface over central Phoenix — 8,287 tiles at 100 m, 24
hours, for a documented compound event (22 Aug 2025: metro ozone averaging
103 µg/m³, above the WHO guideline all day, in 41 °C heat).

The demo's core moment is the layer toggle: **heat only** → what a heat app
shows; **pollution only** → what an air-quality app shows; **compound** → what
neither can. Every cell decomposes into its heat part, its pollution part, and
the part that exists *only because both are elevated at once*.

## Architecture

```
FortyGuard Temperature API      EPA AirData            CDC/ATSDR SVI
  100 m heat tiles              measured O3/PM2.5      census-tract
  atmospheric context           no API key             vulnerability
        │                            │                      │
        └──────────────┬─────────────┴──────────────────────┘
                       ▼
              ml/pipelines/backfill.py      paid, async, budget-guarded
              ml/pipelines/surfaces.py      hourly heat surfaces
              ml/pipelines/risk_surface.py  fuse -> compound index -> JSON
                       │
                       ▼
              web/  Next.js + canvas map, static, no backend
```

```
ml/clients/      fortyguard · epa · vulnerability
ml/common/       thermo (wet-bulb + inversion) · aqi · config
ml/analysis/     interaction (dO3/dT, exceedance) · risk_index
ml/features/     pairing (fuse both sources)
ml/pipelines/    backfill · surfaces · risk_surface
ml/tools/        build_grid (anchor selection)
docs/            API_NOTES.md — measured API behaviour
```

## Setup

```bash
cp .env.example .env          # add FORTYGUARD_API_KEY — the only credential
pip install -r requirements.txt

python -m ml.tools.build_grid                    # choose anchor monitors
python -m ml.pipelines.backfill --months 12      # paired archive
python -m ml.pipelines.surfaces --date 2025-08-22 --submit --watch
python -m ml.pipelines.risk_surface --date 2025-08-22

cd web && npm install && npm run dev
```

**One API key runs the whole project.** EPA AirData and CDC SVI both serve their
data with no key and no signup, so the pollution and vulnerability layers need
no credentials. There is no database: surfaces are precomputed and read-only, so
they ship as static files with nothing to fail on demo day.

## What this is honest about

- **Temperature is hyperlocal; pollution is not.** FortyGuard resolves heat to
  100 m. Pollution comes from ~20 EPA monitors spread by inverse-distance
  weighting, so the air field is smooth between stations. Every tile carries a
  confidence value that falls with distance to the nearest monitor.
- **The health interaction coefficient is cited, not fitted.** We hold no
  mortality or admissions data. The superadditive effect comes from published
  epidemiology and is applied with a sensitivity range. The *atmospheric*
  coupling is fitted, from Phoenix data.
- **FortyGuard coverage is United States only**, and `env_params` does not
  enforce it — it accepts non-US coordinates, returns plausible values from some
  fallback, and charges full price. Only `/v1/heatmap` reveals the truth, by
  returning zero cells. This cost us a day and a rebuild; it is written up in
  [docs/API_NOTES.md](docs/API_NOTES.md) so nobody repeats it.
- **The equity result is exploratory** — see the caveat above.

## Credit economics

An `env_params` call costs **2,900 credits regardless of the window requested** —
a single hour and a full month cost the same. `filter_type: 4` returns 744 hourly
records for that price, so the pipeline always requests the widest window
allowed. Heatmaps cost 4,220 and are billed on submission, so every `activity_id`
is persisted at submit time and recovered for free if collection is interrupted.

The backfill also refuses to buy context for months with no ground truth to pair
against, since EPA publishes with a lag.

---

*Sirocco: the hot desert wind that carries dust — heat and air quality in one word.*
