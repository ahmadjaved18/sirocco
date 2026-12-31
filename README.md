# Sirocco — compound heat + air quality risk, Phoenix

> Heat and dirty air are one risk, not two. Sirocco measures how they compound,
> maps the result at 100 m resolution, forecasts the hours ahead, and shows who
> it reaches.
>
> **FortyGuard Hackathon '26** · Government & Environment × Model Designing ×
> Data Analysis & Correlation · solo build

[![CI](https://github.com/ahmadjaved18/sirocco/actions/workflows/ci.yml/badge.svg)](https://github.com/ahmadjaved18/sirocco/actions/workflows/ci.yml)

![Sirocco risk explorer showing a 100 m compound-risk map of Phoenix at 2 AM, with a layer toggle, hour scrubber and risk-band legend](docs/images/risk-map.png)

*Compound heat and air-quality risk across central Phoenix at 02:00, when the spread between neighbourhoods is widest.*

Sirocco is a data pipeline and a static web app for Phoenix, Arizona. The
Python side joins FortyGuard's 100 m temperature tiles with EPA-measured ozone
and PM2.5 and CDC social-vulnerability data, fits how heat and ozone move
together, and exports an hourly compound risk surface. The Next.js side renders
that surface on a canvas map, with a shift planner that finds the lowest-exposure
work window for any tile.

The precomputed surfaces for the demo day are committed, so **the web app runs
with no API key** — see [Quick start](#quick-start).

## Contents

- [The problem](#the-problem)
- [What we measured](#what-we-measured)
- [The product](#the-product)
- [Architecture](#architecture)
- [Quick start](#quick-start)
- [Rebuilding the data](#rebuilding-the-data)
- [Configuration](#configuration)
- [Checks and CI](#checks-and-ci)
- [Limitations](#limitations)
- [Credit economics](#credit-economics)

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

Three views, all in `web/`:

| View | What it shows |
|---|---|
| **Risk explorer** | Central Phoenix as 8,287 tiles at 100 m, 24 hourly frames, with a time scrubber and a layer toggle |
| **Shift planner** | Click a tile (or use the city average), pick a 4, 6 or 8-hour shift, get the window with the least compound exposure |
| **Today and the hours ahead** | Hourly compound risk at the EPA monitor anchors, with the observed/forecast boundary drawn on the chart |

| Shift planner | Today and the hours ahead |
|---|---|
| ![Shift planner recommending a 10 PM to 6 AM window for a selected map cell, with an hourly compound-risk bar chart](docs/images/shift-planner.png) | ![Forecast card with hourly observed and forecast risk bars, a safest-shift recommendation and a ranked list of monitoring sites](docs/images/forecast.png) |

**The risk surface** covers a documented compound event, 22 Aug 2025: ozone
across the demo area averaged about 102 µg/m³ over the day and stayed above the
WHO guideline of 100 µg/m³ from 09:00 to 21:00, in 41 °C heat.

The demo's core moment is the layer toggle: **heat only** → what a heat app
shows; **pollution only** → what an air-quality app shows; **compound** → what
neither can. Every cell decomposes into its heat part, its pollution part, and
the part that exists *only because both are elevated at once*.

**The shift planner** scores every possible start hour by mean exposure over the
shift, and lets windows wrap past midnight. On the demo day, city-wide, an
8-hour shift starting 22:00 rather than 08:00 cuts exposure 27.6%.

**Today, and the hours ahead.** `env_params` returns the full local day per
location, so past hours are analysis and the remainder is forecast — asking
early morning gives ~20 hours of lead time. The committed snapshot
(`forecast_today.json`, generated 29 Aug 2026 at 04:00 local) covers 22 of the
24 anchors. It is a static file: it shows that day until the forecast pipeline
is run again.

Measured horizon, not assumed: today returns 24 hourly rows; **tomorrow's job
fails and the day after is rejected at submit**, so the horizon ends at local
midnight. The `/v1/heatmap` tile grid lags a further day — a request for today
returns `Completed` with zero features whether the hour asked for is past or
future — which is why the forward view is computed at monitor anchors rather
than as a tile surface.

## Architecture

Everything is precomputed offline and served as static files. There is no
database and no API layer.

```
FortyGuard Temperature API      EPA AirData            CDC/ATSDR SVI
  100 m heat tiles              measured O3/PM2.5      census-tract
  atmospheric context           no API key             vulnerability
        │                            │                      │
        └──────────────┬─────────────┴──────────────────────┘
                       ▼
              ml/tools/build_grid.py          choose anchor monitors
              ml/pipelines/backfill.py        paid, async, budget-guarded
              ml/pipelines/surfaces.py        hourly heat surfaces
              ml/pipelines/risk_surface.py    fuse -> compound index -> JSON
              ml/pipelines/shift_planner.py   per-tile 24 h profiles + best windows
              ml/pipelines/forecast.py        today + forward hours at anchors
                       │
                       ▼
              web/public/surfaces/*.json  ->  Next.js + canvas map, no backend
```

The compound index combines a 0–1 heat score and a 0–1 pollution score:

```
additive = (heat + pollution) / 2
index    = additive + λ · heat · pollution · (1 − additive)
```

It is monotone in heat, pollution and λ and bounded to 0–1. The product term is
non-zero only when both inputs are elevated. λ defaults to 0.35, with a
sensitivity range of 0.15–0.55 (`ml/analysis/risk_index.py`).

**Stack:** Python 3.11 with pandas and NumPy for the pipelines; Next.js 16,
React 19, TypeScript and Tailwind CSS 4 for the web app; the map is drawn
directly on a `<canvas>`, with no mapping library.

```
ml/clients/      fortyguard · epa · vulnerability
ml/common/       thermo (wet-bulb + inversion) · aqi · config
ml/analysis/     interaction (dO3/dT, exceedance) · risk_index
ml/features/     pairing (fuse both sources)
ml/pipelines/    backfill · surfaces · risk_surface · shift_planner · forecast
ml/tools/        build_grid (anchor selection)
web/             Next.js app; web/public/surfaces/ holds the exported JSON
docs/            PRD.md · ARCHITECTURE.md · API_NOTES.md (measured API behaviour)
phoenix.json     the 24 anchor monitors, demo bounding box and credit budget
```

More detail: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the design
decisions, [docs/PRD.md](docs/PRD.md) for scope and results.

## Quick start

The web app needs only Node.js 20.9 or later. No API key, no Python.

```bash
cd web
npm install
npm run dev        # http://localhost:3000
```

It reads the committed files in `web/public/surfaces/` (about 18 MB: 24 hourly
surfaces, shift profiles and one forecast snapshot). `web/vercel.json` is set up
for a Vercel deployment with `web/` as the project root.

## Rebuilding the data

Regenerating the surfaces needs Python 3.10+ (CI uses 3.11), a FortyGuard API
key, and credits: 2,900 per `env_params` call and 4,220 per heatmap.

```bash
cp .env.example .env          # add FORTYGUARD_API_KEY — the only credential
pip install -r requirements.txt

python -m ml.tools.build_grid                    # choose anchor monitors -> phoenix.json (EPA only, free)
python -m ml.pipelines.backfill --dry-run        # report the credit cost, fetch nothing
python -m ml.pipelines.backfill --months 12      # paired archive -> data/anchors/
python -m ml.pipelines.surfaces --date 2025-08-22 --submit --watch
python -m ml.pipelines.risk_surface --date 2025-08-22
python -m ml.pipelines.shift_planner --date 2025-08-22
python -m ml.pipelines.forecast                  # today's view -> forecast_today.json
```

Intermediate data lands in `data/`, which is gitignored. The last three commands
write JSON into `web/public/surfaces/`. `backfill` also takes `--epa-only`
(spend nothing) and `--max-calls N` (cap spend for one run).

The web app is pinned to the demo day in `web/src/components/RiskExplorer.tsx`
(`DEMO_DATE`); change it there to show a different date.

## Configuration

**One API key runs the whole project.** EPA AirData and CDC SVI both serve their
data with no key and no signup, so the pollution and vulnerability layers need
no credentials.

| Variable | Required | Purpose |
|---|---|---|
| `FORTYGUARD_API_KEY` | Yes, for the pipelines | FortyGuard Temperature API key |
| `FORTYGUARD_BASE_URL` | No | API base URL; defaults to `https://api.fortyguard.com` |
| `AQS_API_EMAIL`, `AQS_API_KEY` | No | EPA AQS API, for pollution data newer than the bulk archive. Read into settings but not used by any pipeline yet |
| `AIRNOW_API_KEY` | No | AirNow real-time air quality. Read into settings but not used yet |
| `SUPABASE_URL`, `SUPABASE_ANON_KEY`, `SUPABASE_SERVICE_KEY`, `SUPABASE_DB_URL` | No | Left over from an earlier project. Nothing in this repository reads them; leave blank |

## Checks and CI

There is no test suite directory. The GitHub Actions workflow
(`.github/workflows/ci.yml`) runs on every push and pull request to `main`. It
needs no secrets and makes no API calls, and does four things:

1. installs `requirements.txt` on Python 3.11;
2. byte-compiles every module under `ml/`;
3. imports the client, analysis and pipeline modules;
4. runs two smoke tests: the wet-bulb formula and its inversion round-trip to
   within 0.001 °C, and the risk index is monotone in heat, pollution and λ and
   stays within 0–1.

It does not build or lint the web app. To lint it locally: `cd web && npm run lint`.

## Limitations

- **The headline statistics cannot be re-derived from this repository alone.**
  The paired archive lives in `data/`, which is gitignored, and no results file
  is committed. The figures above are the ones recorded in
  [docs/PRD.md](docs/PRD.md). The coupling and exceedance functions are in
  `ml/analysis/interaction.py`; the script that computed the equity
  correlations is not in the repository.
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
- **One city, one demo day.** The tile surface covers a 32 mi² area of central
  Phoenix on 22 Aug 2025. The forecast view is a snapshot, not a live feed, and
  uses FortyGuard's modelled AQI because EPA publishes months in arrears.
- **Hackathon prototype.** No accounts, no database, no scheduled refresh.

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

## License

MIT. See [LICENSE](LICENSE).
