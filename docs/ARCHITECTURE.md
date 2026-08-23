# Sirocco — System Architecture

*How the pieces fit, and why they were chosen. Companion to [PRD.md](PRD.md).*

---

## 1. Shape of the system

Three decoupled pipeline stages meet only in the database. Nothing calls
anything else directly; each stage reads what the previous stage wrote to
Postgres and writes its own output back. This is what lets everything run on
free tiers, on a schedule, with no servers to keep alive.

```
        ┌─────────────────────────────────────────────────────┐
        │                    DATA SOURCES                     │
        │  FortyGuard API          City AQ sensor network     │
        │  (geohash6 temp:         (hyperlocal O3 / PM2.5)    │
        │   historic · live ·                                 │
        │   12h forecast)          Synoptic NWP (GFS/ECMWF)   │
        └───────────┬─────────────────────┬───────────────────┘
                    │                     │
              ┌─────▼─────────────────────▼─────┐
              │        FEATURE PIPELINE         │  GitHub Actions, hourly
              │  fetch → align to geohash6 grid │
              │  → engineer → feature store     │
              └───────────────┬─────────────────┘
                              │
        ┌─────────────────────▼─────────────────────┐
        │            Supabase Postgres              │
        │  features · model registry · forecasts ·  │
        │  risk surfaces · alerts                   │
        └───────┬───────────────────────────┬───────┘
                │                           │
   ┌────────────▼────────────┐   ┌──────────▼──────────────┐
   │    TRAINING PIPELINE    │   │   INFERENCE PIPELINE    │  hourly
   │  fit interaction terms, │   │  12h risk surface →     │
   │  spatial downscaler;    │   │  (stretch: 72h) →       │
   │  backtest → promote     │   │  early-warning alerts   │
   │  (scheduled, daily)     │   └──────────┬──────────────┘
   └─────────────────────────┘              │
                                 ┌──────────▼──────────────┐
                                 │   FastAPI (read-only)   │
                                 │   /risk /grid /alerts   │
                                 └──────────┬──────────────┘
                                            │
                                 ┌──────────▼──────────────┐
                                 │   Next.js web app       │
                                 │   map · time scrubber · │
                                 │   warnings   (Vercel)   │
                                 └─────────────────────────┘
```

## 2. The grid

Everything is keyed on **geohash6 cells** (~1.2 km × 0.6 km) — FortyGuard's
native resolution. One grid, one join key, end to end:

- FortyGuard temperature arrives already keyed by geohash6.
- AQ sensor readings are interpolated onto cell centroids (IDW baseline;
  upgraded only if validation demands it).
- Risk surfaces, alerts, and every API response are keyed
  `(geohash6, valid_hour)`.

Grid extent is decided by measured API rate limits, not ambition: the sprint
covers the chosen city's core — enough cells that adjacent neighbourhoods
visibly diverge, few enough that an hourly refresh fits the quota with
headroom.

## 3. Data layer

**Supabase Postgres** holds five families of tables:

| Family | Contents |
|---|---|
| `features` | Aligned hourly per-cell observations: temp, pollutants, met covariates, engineered features |
| `registry` | Trained model artifacts + metrics; a promotion flag marks what inference uses |
| `forecasts` | Per-cell, per-hour predicted temp/pollutants with horizon + issue time |
| `risk` | The computed compound index per cell-hour, with components (heat / pollution / interaction) stored separately for explainability |
| `alerts` | Threshold crossings: cell, window open/close, driver |

Historical FortyGuard pulls are cached here permanently — the archive is
paid for once per cell-hour, then re-read for free. This is also the rate-limit
strategy: the API is only ever asked for what Postgres doesn't already hold.

## 4. Modelling

Three model components, in order of product importance:

### 4.1 Interaction analysis (Data Analysis & Correlation track)

The empirical spine. From the city's paired temperature/pollutant history:

- co-variation of heat and ozone/PM fields in time and space
- a fitted interaction term for the risk index — cross-validated, and
  benchmarked against published heat–ozone exposure–response relationships
- honest reporting: effect sizes with uncertainty, not just a heatmap

Ships as both a document (analysis judges can read) and code (the term the
index actually uses).

### 4.2 Compound risk index

`risk(cell, hour) = f(heat load, pollutant load, fitted interaction)`

Design rules: monotone in both inputs; components reported separately so every
score decomposes into *heat + air + compounding*; thresholds mapped to an
interpretable banded scale for the warning layer.

### 4.3 Forecast models (Model Designing track)

- **12 h (core):** FortyGuard's forecast consumed directly for temperature; a
  light per-cell statistical model forecasts pollutants (persistence +
  met-driven correction beats naive baselines; complexity added only if
  backtests justify it).
- **72 h (stretch):** a downscaler learns each cell's systematic offset from
  the synoptic-scale signal (by hour-of-day, season, weather regime) from the
  FortyGuard archive, then applies that structure to free coarse NWP output
  (GFS/HRRR or ECMWF). Classic statistical downscaling; validated by
  backtesting 12–72 h predictions against held-out archive data.

Training runs daily via GitHub Actions; a candidate model is **promoted only
if it beats the incumbent in backtest** — the registry keeps inference honest.

## 5. Serving

**FastAPI, read-only.** It computes nothing at request time: every endpoint is
an indexed read of what the pipelines wrote. That keeps latency flat and
free-tier friendly.

Planned surface: `/risk/{geohash6}` · `/grid?bbox&hour` · `/alerts` ·
`/health` · `/models` (registry metadata for transparency).

**Next.js web app (Vercel).** The demo surface:

- Map with the risk surface rendered per cell, time scrubber for the horizon
- Toggle: temperature-only / pollution-only / **compound** — the ten-second
  demo is the compound layer disagreeing with both single-variable views
- Cell drill-down: risk decomposition + hour-by-hour sparkline
- Early-warning banner listing cells whose window opens soon

## 6. Scheduling

GitHub Actions is the only scheduler:

| Workflow | Cadence | Job |
|---|---|---|
| `feature-inference` | hourly | fetch → features → risk surface → alerts |
| `training` | daily | retrain, backtest, promote-if-better |
| `benchmark` | on demand | horizon-extension validation vs held-out archive |
| `ci` | on push | lint + tests |

Async FortyGuard calls (submit-and-poll) live inside pipeline steps with
bounded polling and retry; a missed hour degrades to the previous surface
rather than failing the site.

## 7. Decisions log

| Decision | Why |
|---|---|
| Geohash6 as the universal key | FortyGuard's native grid; one join key everywhere beats reprojection bugs |
| DB-mediated pipeline decoupling | Free-tier serverless; each stage is independently rerunnable and testable |
| Cache-first API usage | Rate limits are the scarcest resource; never pay for the same cell-hour twice |
| Read-only serving layer | Model calls at request time are slow, expensive, and unnecessary — forecasts are precomputed |
| Promotion-gated training | A worse retrain must never silently reach production |
| 12 h core before 72 h stretch | Solo timeline; the ambitious piece stays off the critical path |
| One city | Depth over breadth; hyperlocal claims need dense validation, not coverage |

## 8. Inherited scaffolding

The pipeline skeleton (feature store, registry, pipeline structure, serving
shell, workflow definitions) is proven infrastructure reused from the
author's earlier forecasting work; every data client, model, city config, and
document is new for Sirocco. Current `cities.json` entries are placeholders
until Day-1 API recon fixes the city grid.
