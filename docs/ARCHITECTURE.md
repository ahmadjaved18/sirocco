# Sirocco — System Architecture

*How the pieces fit, and why. Companion to [PRD.md](PRD.md) and
[API_NOTES.md](API_NOTES.md).*

---

## 1. Shape of the system

Everything is **precomputed offline and served as static files**. There is no
database and no API layer. That is a deliberate choice, not a shortcut — the
output is read-only risk surfaces that change only when a pipeline runs, so a
backend would add a failure mode on demo day and buy nothing.

```
  FortyGuard Temperature API        EPA AirData           CDC SVI + Census TIGER
  ├─ /v1/heatmap   100 m tiles      hourly O3/PM2.5       tract vulnerability
  └─ /v1/env_params point series     national bulk ZIP     + tract boundaries
     (async submit → poll)           no key                no key
            │                            │                        │
            └──────────────┬─────────────┴────────────────────────┘
                           ▼
   ml/tools/build_grid          choose anchor monitors on measured coverage
   ml/pipelines/backfill        paired archive   (paid, budget-guarded)
   ml/pipelines/surfaces        hourly heat tiles (paid, async)
   ml/pipelines/risk_surface    fuse → compound index → columnar JSON
   ml/pipelines/shift_planner   per-tile 24 h profiles + safest windows
   ml/pipelines/forecast        today + forward hours at anchors
                           │
                           ▼
        web/public/surfaces/*.json   →   Next.js + canvas  (Vercel)
```

## 2. The two FortyGuard endpoints do different jobs

| | `/v1/heatmap` | `/v1/env_params` |
|---|---|---|
| Returns | ~8,300 tiles at 100 m | one point, hourly series |
| Cost | 4,220 credits | 2,900 credits |
| Latency | minutes to hours | seconds |
| Time basis | **local** | **UTC** |
| Horizon | lags one day | through end of local day |

Both are submit-then-poll: nothing returns data on the first call.

That table encodes three traps. The endpoints **disagree about time**, so a
naive join shifts every surface by the UTC offset — seven hours in Phoenix,
which turns mid-afternoon into pre-dawn without erroring. The heatmap **lags a
day**, so the forward view has to be built at anchor points rather than as a
tile surface. And a heatmap is **billed on submission**, so every `activity_id`
is written to disk before anything else can fail.

## 3. Credit economics shape the pipeline

An `env_params` call costs the same whether it covers one hour or a month, so
`month_window()` makes the widest window the default path rather than something
a caller must remember. That single fact is the difference between ~690 hours of
archive and ~512,000.

Three guards follow from it:

- **Resumability.** Completed anchor-months are skipped; a re-run never re-buys.
- **Pairability.** The backfill refuses to buy context for months with no EPA
  ground truth, since EPA publishes months in arrears. A row that cannot be
  joined is 2,900 credits spent on something the analysis will drop.
- **Recovery.** A timed-out job is already paid for, so its `activity_id` is
  persisted and collected free on the next run.

## 4. The data layers, and how hyperlocal each really is

| Layer | Source | Resolution | Honest description |
|---|---|---|---|
| Temperature | FortyGuard heatmap | 100 m | genuinely hyperlocal |
| Humidity | FortyGuard env_params | anchors → IDW | regional |
| Pollution | EPA monitors | ~20 stations → IDW | regional, measured |
| Vulnerability | CDC SVI | census tract | tract-level |

Only temperature resolves to 100 m. Pollution is spread from about twenty
monitors by inverse-distance weighting, so the field is smooth between stations.
Every tile therefore carries `pollution_confidence`, falling with distance to
the nearest monitor — rendering a smooth field at 100 m without that would be
lying with a colour ramp.

`ml/common/thermo.py` recovers dry-bulb temperature by inverting Stull's
wet-bulb formula, because `env_params` echoes back whatever temperature you sent
and never exposes its own. It round-trips to machine precision and was built as
a contingency when the heatmap queue looked unreliable.

## 5. Analysis

`ml/analysis/interaction.py` fits the heat-ozone coupling on the paired panel,
conditioning on hour-of-day (harmonic pair), weekend, season and a seasonal
irradiance term. It also measures compound exceedance — how often heat and
pollution cross their thresholds together versus chance — and ships raw joint
counts beside every lift ratio, because lift divides two small probabilities and
becomes spectacular on thin evidence.

`ml/analysis/risk_index.py` combines the axes:

```
additive = (heat + pollution) / 2
index    = additive + λ · heat · pollution · (1 − additive)
```

Monotone in heat, pollution and λ; bounded to 0..1. The product term fires only
when both axes are elevated, which is the situation two separate apps cannot
warn about between them.

**λ is a cited literature coefficient, not a fitted one.** We hold no mortality
or admissions data, so the superadditive health effect comes from published
epidemiology and is applied with a sensitivity range. The *atmospheric* coupling
above is fitted, from Phoenix data. That boundary is the most important honesty
line in the project.

## 6. Serving

Surfaces export as **columnar JSON** — parallel arrays, not an array of objects.
At 8,300 tiles the repeated key names dominate: 1.1 MB per hour as objects
against 546 KB columnar.

The map renders on **canvas**. 8,300 tiles as DOM nodes stalls the scrubber, and
every JS mapping library needs either a CDN or a tile key. Canvas draws the
surface in one pass and adds no dependency that can fail at deploy time.

## 7. Decisions log

| Decision | Why |
|---|---|
| Static files, no database | Output is read-only and precomputed; a backend only adds demo-day risk |
| Anchors are EPA monitors | The only places the heat-pollution relationship can be *measured* rather than assumed |
| Select anchors on measured hours | Site metadata overstates coverage — six of nineteen claimed ozone sites returned nothing |
| Widest-window API calls | Cost is per call, not per datapoint |
| Persist every `activity_id` | Jobs bill on submission; the id is the only way to recover a paid job |
| Canvas over a map library | No CDN, no tile key, no stall at 8,300 tiles |
| Colour ramp stretched, bands absolute | The ramp shows structure; the bands drive advice and must mean the same thing everywhere |
| Forward view at anchors, not tiles | The tile product lags a day |

## 8. What was inherited

The Next.js shell, its design language, and `ml/common/aqi.py` (US EPA AQI
breakpoints) come from the author's earlier forecasting work. Every data client,
pipeline, model and document here is new. The earlier build targeted London;
FortyGuard's coverage turned out to be United States only, which is recorded in
[API_NOTES.md](API_NOTES.md) along with how the API failed to say so.
