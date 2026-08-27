# FortyGuard Temperature API — measured behaviour

Everything here was verified against a live Hackathon key on 24 Aug 2026, not
read off a spec. Where the published docs and observed behaviour disagree, the
observation wins and the disagreement is noted.

---

## Read this first: coverage is United States only

The plan comparison table states **"Regional coverage: United States only"** for
every tier, and the input constraints say plainly:

> During the current release, coordinates must fall within the United States.

**This is not enforced consistently, and that inconsistency cost us a day.**

`POST /v1/env_params` **accepts non-US coordinates, returns plausible-looking
data, and charges full price for it.** A London pull came back with sensible
values — June mean 18.9 °C, July 22.1 °C, a correct-looking ozone diurnal
curve — which read as confirmation that London was covered. It was not. Those
numbers come from some global fallback, not from the Large Temperature Models
the product is built on.

The endpoint that tells the truth is `/v1/heatmap`. For a London polygon it
processed for 2 h 20 m and returned:

```json
{"map_data": {"type": "FeatureCollection", "features": []},
 "stats_data": {"n_cells": 0}}
```

Empty. Not an error, not a 400 — a successful, empty surface.

Note also that their documented behaviour for out-of-range input is `400 Bad
Request` **and not charged against your credit balance**. Out-of-coverage
`env_params` calls were charged at the full 2,900 credits each.

**Lesson: validate coverage with `/v1/heatmap` and check `n_cells > 0` before
spending anything.** A successful `env_params` response proves nothing about
whether a location is really supported.

## The two endpoints disagree about time

**`env_params` returns UTC. `heatmap` takes `start_time` in local time.**

Verified by pulling a full day for downtown Phoenix (UTC-7, no DST) and reading
the diurnal curve off `env_params`:

| | UTC hour | local hour | plausible? |
|---|---|---|---|
| daily minimum, 32.4 °C | 13:00 | 06:00 | yes — dawn |
| daily maximum, 41.9 °C | 22:00 | 15:00 | yes — mid-afternoon |

So `env_params` timestamps are genuinely UTC. Cross-checking heatmap requests
against that same curve:

| heatmap `start_time` | heatmap mean | `env_params` same UTC | `env_params` same **local** |
|---|---|---|---|
| `23:00` | 28.16 °C | 38.37 °C ✗ | **28.95 °C** ✓ |
| `12:00` | 40.22 °C | 32.79 °C ✗ | **39.44 °C** ✓ |

Both heatmaps match the *local* interpretation to within ~0.8 °C and miss the
UTC one by ~7-10 °C.

Get this wrong and every surface shifts by the UTC offset — for Phoenix, seven
hours, which turns mid-afternoon into pre-dawn. Nothing errors; the numbers are
simply for a different time of day. Convert local -> UTC when joining heatmap
tiles to `env_params` series.

## Credit cost per endpoint (measured)

| Endpoint | Credits per call |
|---|---|
| `env_params` | 2,900 |
| `heatmap` | **4,220** |

Heatmaps are charged **even when they return zero cells** — the out-of-coverage
London jobs were billed in full. Their documented promise that invalid requests
are "not charged against your credit balance" did not hold for either case we
hit.

## Plan limits

| Capability | API Basic | API Premium | API Startup |
|---|---|---|---|
| Monthly credits | 1,000,000 | 5,000,000 | 1,000,000 |
| Heatmap max area | 10 mi² | **50 mi²** | 10 mi² |
| Environmental parameters | 3 per request | **all** | 3 per request |
| Satellite / street-view segmentation | no | yes | no |
| Regional coverage | US only | US only | US only |

The Hackathon plan carries 2,000,000 credits and returned all 15 environmental
parameters, so it behaves at Premium level for our purposes.

**The 50 mi² heatmap cap is easy to blow past.** A 0.25° × 0.13° bounding box is
roughly 92 mi² — nearly double the ceiling — so an AOI that looks modest on a
map may still be rejected or truncated. Size AOIs in mi², not degrees.

The docs site (`docs-api.fortyguard.com`) is an Angular SPA with no reachable
OpenAPI document — every `/openapi.json`-style path returns the app shell. The
endpoint reference below was recovered from the client bundle and then confirmed
by calling each endpoint.

---

## Authentication

Header is **`api-key`**. Not `x-api-key`, not `Authorization: Bearer`.

```
api-key: <key>
Content-Type: application/json
```

Sending the wrong header name returns `401` with a message naming the right one.

## The async contract

Every data endpoint is submit-then-poll. Nothing returns data on the first call.

```
POST /v1/env_params      -> {"data": {"activity_id": "<uuid>"}}
GET  /v1/status/<uuid>   -> {"data": {"status": "Processing"}}
GET  /v1/status/<uuid>   -> {"data": {"status": "Completed", "result": {...}}}
```

`status` is one of `Processing`, `Completed`, `Failed`. `Failed` is terminal.

Observed timings: `env_params` completes in **under 15 seconds**. `heatmap` is
far slower — see the warning below.

## Endpoints

| Endpoint | Purpose |
|---|---|
| `POST /v1/env_params` | Point query: atmospheric + air-quality context |
| `POST /v1/heatmap` | Area query: hyperlocal temperature tiles over a polygon |
| `POST /v1/heat_intelligence` | PDF report generation (minutes; unused by Sirocco) |
| `POST /v1/satellite` | Satellite image segmentation, base64 mask |
| `POST /v1/streetview` | Street-level image segmentation |
| `GET /v1/status/{id}` | Poll any submitted job |
| `POST /v1/system/fetch-api-key-usage` | Credit balance — **free, takes `api_key` in the body** |

---

## Credits: the constraint that shapes everything

**One `env_params` call costs 2,900 credits regardless of how much time it
covers.** A single hour and a full month cost exactly the same.

The Hackathon plan carries **2,000,000 credits** (expires 2026-09-28), so the
budget is roughly **689 calls** — not 689 hours, 689 *calls*.

That makes `filter_type: 4` the only economical way to backfill:

| Request | Records returned | Cost |
|---|---|---|
| `filter_type: 1` (single hour) | 1 | 2,900 |
| `filter_type: 3` (single day) | 24 | 2,900 |
| **`filter_type: 4` (one month)** | **744** | **2,900** |

Same price, 744× the data. `ml/clients/fortyguard.py::month_window()` exists to
make the wide window the default path rather than something you must remember.

There is **no multi-location batching** — passing a `locations` array is
rejected; latitude/longitude are required scalars. So the unit of purchase is
one location × one month.

Ceiling: 689 calls × 744 hours ≈ **512,000 location-hours**.

---

## `POST /v1/env_params`

```json
{
  "latitude": 51.5074,
  "longitude": -0.1278,
  "temperature": 25.0,
  "date_time": {"start_date": "2026-07-01", "end_date": "2026-07-31", "filter_type": 4},
  "analysis": ["air_quality_o3:idx"]
}
```

`filter_type`: `1` single hour (needs `start_time`), `2` hour range (needs
`start_time` + `end_time`), `3` single day, `4` day range (≤ 1 month).

> **Omitting `start_time` for `filter_type` 1 or 2 returns `500 Internal Server
> Error`, not a validation error.** This cost an hour of debugging — a 500 here
> usually means a malformed `date_time`, not a server fault.

Returns, per hour: `heat_index_celsius`, `apparent_temperature_celsius`,
`wet_bulb_temperature_celsius`, `relative_humidity_percent`, `precipitation_mm`,
`cloud_cover_octas`, `elevation`, US-AQI values for PM2.5 / PM10 / NO2 / O3 /
SO2 / CO plus an overall `air_quality:idx`, `methane_ppb`, `co2_ppm`, and a
clear-sky solar triple (GHI/DNI/DHI).

`analysis` restricts which are returned. Basic and Startup plans cap this at 3
parameters; **the Hackathon plan returns all 15**, verified.

### `temperature` is an input, and only one field depends on it

The endpoint *requires* you to supply a temperature. Testing the same location
and hour at 25 °C and 40 °C:

| Field | T=25 | T=40 |
|---|---|---|
| `heat_index_celsius` | 25.9 | **59.5** |
| `wet_bulb_temperature_celsius` | 16.1 | 16.1 |
| `apparent_temperature_celsius` | 21.6 | 21.6 |
| every air-quality value | identical | identical |

Only `heat_index_celsius` is computed from your input — it is a calculator, not
a measurement. Wet-bulb and apparent temperature come from FortyGuard's own
internal temperature, which the endpoint never exposes directly.

Two consequences. First, one pull with a nominal temperature harvests the
complete pollution and humidity context, so backfill need not know the real
temperature in advance. Second, if `/v1/heatmap` proves unreliable, dry-bulb
temperature can be recovered numerically from the returned wet-bulb and relative
humidity — a usable fallback for the hyperlocal temperature layer.

### Air quality is *not* hyperlocal

> Measured in London, i.e. **outside the supported region** — see the coverage
> warning at the top. The conclusion is very likely to hold inside the US too,
> since identical CO2 across kilometres indicates a coarse gridded model rather
> than anything local, but it should be re-measured on US coordinates before
> being relied on.

Two London points 5 km apart, same hour:

| | Westminster | Hackney | Δ |
|---|---|---|---|
| `air_quality:idx` | 25.6 | 26.1 | 0.5 |
| `air_quality_o3:idx` | 24.2 | 23.7 | −0.5 |
| `co2_ppm` | 435.0 | 435.0 | **0.0** |
| `methane_ppb` | 2029.4 | 2029.4 | **0.0** |
| `cloud_cover_octas` | 50.0 | 22.0 | 28.0 |

Identical CO2 and methane across 5 km give it away: the air-quality layer is a
coarse atmospheric model, useful as a background field and not as street-level
pollution. **This is the gap Sirocco fills** — see `docs/PRD.md`. Hyperlocal
pollution comes from LAQN's ground sensors instead (`ml/clients/laqn.py`).

Temperature, via `/v1/heatmap`, *is* genuinely hyperlocal at 60 m.

---

## `POST /v1/heatmap`

```json
{
  "polygon_aoi": {"type": "FeatureCollection", "features": [{"type": "Feature",
    "properties": {}, "geometry": {"type": "Polygon", "coordinates": [[[...]]]}}]},
  "date_time": {"start_date": "2026-08-19", "start_time": "14:00", "filter_type": 1},
  "granularity": 100,
  "analytic_type": "tcm"
}
```

`granularity` is metres per tile: **60, 80 or 100**. (The marketing site claims
20 m²; the API accepts only these three.)

### `analytic_type` — the layers most entrants will miss

| Value | Returns |
|---|---|
| `tcm` *(default)* | Temperature snapshot, °C per tile |
| `time_of_measure` | Hour of day (0–23 UTC) at which peak temperature occurs |
| `exceedance` | Count of hours above `threshold` |
| `persistence` | Longest unbroken run of hours above `threshold` |

With `threshold` (default 30 °C) and `direction` (`above` / `below`).

`exceedance` and `persistence` measure heat **duration**, which is what
heat-health outcomes track — a brief spike and an eight-hour plateau are not the
same exposure. These are free extra layers on the same endpoint.

> ### Warning: heatmap jobs are very slow
>
> Both test jobs submitted on 24 Aug were still `Processing` after **50+
> minutes** — including one over a ~400 m × 440 m polygon (roughly 20 tiles at
> 100 m). Job size did not appear to matter, which points at queue contention
> rather than compute cost.
>
> Jobs are **not billed until they complete**, so a stuck job costs nothing but
> time. Treat heatmaps as offline batch work, cache every completed surface
> permanently, and never place one on a request path. If they stay unreliable,
> the wet-bulb inversion described above is the fallback.

---

## The `persistence` layer is the most useful thing here

`analytic_type: "persistence"` returns, per tile, the **longest unbroken run of
hours above `threshold`**, in hours. Measured over the central-Phoenix AOI on
2026-08-24 with `threshold: 40`:

```
min 2.64 h    max 5.38 h    mean 4.60 h    units: "hour"    n_cells: 8287
```

Some blocks endure **5.4 consecutive hours above 40 °C while others get 2.6** —
a 2× difference in continuous exposure, on a day when instantaneous temperature
varied across the same tiles by well under 1 °C.

That matters more than it first looks. The `tcm` temperature snapshot is nearly
flat across a metro at any given hour, which makes a hyperlocal claim built on
it hard to defend. **Duration is where the hyperlocal signal actually lives**,
and duration is what heat-health outcomes track — a brief spike and a five-hour
plateau are not the same exposure.

`exceedance` (total hours above threshold, not necessarily consecutive) behaves
the same way. Both take `threshold` (default 30 °C) and `direction`
(`above`/`below`), and both cost the same 4,220 credits as a plain snapshot.

Note the response shape differs: `stats_data` carries `analytic_type`, `units`,
`min`/`max`/`mean` and `n_cells` rather than the `temperature_stats` block, and
each feature's property is `value` rather than `average_temperature`.

## Heatmap data lags one day

Requests for **today** return `Completed` with **zero features**. Yesterday and
earlier return a full surface. Measured:

| Requested date | Features |
|---|---|
| today (2026-08-27) | **0** |
| 2026-08-26 | 8,287 |
| 2026-08-25 | 8,287 |
| 2026-08-24 | 8,287 |

The docs advertise forecasting to `now + 12 hours`, and a forecast request is
*accepted* — it returns an `activity_id` and completes normally — it simply
yields an empty surface. So the advertised forward horizon is not usable through
this endpoint at present, and "today" is not either.

Plan around it: the freshest usable surface is **yesterday**. An empty result is
indistinguishable from an out-of-coverage region, so always check feature count
rather than trusting `Completed`.

## Archive window

**2019-01-01 through 12 hours past the current time.** Outside that range the
API returns `400`.

That is ~7.5 years of hourly history — far deeper than this project assumed when
it was scoped, and enough for genuine seasonal and multi-year analysis. The 12 h
forward limit is what Sirocco's horizon-extension work targets.

---

## Gotchas, collected

0. **Coverage is US-only, and `env_params` does not enforce it.** Validate any
   new city with a small `/v1/heatmap` call and require `n_cells > 0` before
   committing spend.
1. Header is `api-key`.
2. A `500` on `env_params` almost always means a malformed `date_time` — most
   often a missing `start_time` — not a server fault.
3. `filter_type: 4` costs the same as a single hour. Always use it for backfill.
4. No multi-location batching.
5. The usage endpoint is a **POST** with the key in the JSON body, not a header,
   and it is free — call it to guard spend before any large run.
6. Heatmap jobs may take a very long time; poll with backoff and a long ceiling.
7. Air quality is coarse; temperature is hyperlocal. Do not claim otherwise.
