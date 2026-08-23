# Sirocco — Product Requirements

*FortyGuard Hackathon '26 · solo build · sprint 18–30 Aug 2026*

---

## 1. Problem

Heat and air pollution are tracked, forecast, and warned about **separately**,
by different agencies, on different maps — usually as a single city-wide
number. The health evidence says that separation is wrong three times over:

1. **Dose scales with heat.** Elevated temperature raises respiratory rate and
   ventilation, so the same pollutant concentration delivers a larger inhaled
   dose per hour of exposure.
2. **Heat creates ozone.** Ground-level ozone forms photochemically from
   precursors; formation accelerates with temperature and sunlight. Hot days
   don't just coincide with bad air — they cause it.
3. **Effects compound superadditively.** Epidemiological studies of concurrent
   heat and ozone exposure find excess mortality beyond the sum of the
   individual effects.

And the risk is **hyperlocal**. Within one city, surface temperature varies by
several degrees between tree-lined and treeless streets, and pollution varies
block-to-block with traffic and geometry. A city average actively hides the
places where both are worst at once — which are, systematically, lower-income
neighbourhoods with less shade and more traffic.

**Nobody planning an outdoor work shift, a school sports day, or a public
health advisory can currently see the one number that matters: compound risk,
here, in the next few hours.**

## 2. Product

**One risk surface.** A hyperlocal (~1 km grid, hourly) forecast of compound
heat + air-quality health risk over a city, with early warning when cells are
about to cross into high risk.

For each grid cell and hour, Sirocco answers:

- **How risky?** — a compound risk index on an interpretable scale
- **Why?** — the heat component, the pollution component, and the interaction
- **When?** — the risky hours ahead, so plans can shift rather than cancel
- **Who should care?** — thresholds framed for outdoor workers and
  heat/pollution-sensitive groups

### Target users

| User | Need |
|---|---|
| Outdoor workers & employers | Schedule heavy work outside compound-risk peak hours |
| Residents of low-shade, poor-air districts | Know their street's risk, not the city average |
| Local government / public health | See which neighbourhoods to target with advisories and cooling/clean-air interventions |

### Hackathon fit

- **Government & Environment** — public-health early warning and
  neighbourhood-level environmental-justice visibility.
- **Model Designing** — the hyperlocal risk forecast model, including the
  spatial-structure model that extends the horizon past 12 h.
- **Data Analysis & Correlation** — the empirical core: quantifying the
  heat–pollution interaction in this city's own data and validating it against
  the published superadditivity findings.

## 3. Core deliverables

### D1 — Compound risk index (the product's spine)

A per-cell, per-hour index combining:

- FortyGuard hyperlocal 2 m air temperature (geohash6, ~1.2 km × 0.6 km)
- Pollutant concentrations (ozone and PM2.5 as primaries) interpolated from
  the city's dense sensor network onto the same grid
- An **interaction term fitted from data**, not assumed: how historical
  temperature and pollutant fields co-vary and compound, benchmarked against
  published heat–ozone exposure–response relationships

Design constraints: monotone in both inputs, interpretable components
(heat / pollution / interaction reported separately), and stable under the
sensor density actually available.

### D2 — Hyperlocal 12 h forecast

FortyGuard's hourly 12 h forecast consumed directly, paired with a short-term
pollutant forecast per cell, feeding D1. This is the **complete, submittable
product** on its own.

### D3 — Early warning layer

Cell-level alerts when the index is forecast to cross a risk threshold:
which cells, when the window opens and closes, and what is driving it.

### D4 (stretch) — 72 h horizon extension

FortyGuard's forecast stops at 12 h. Sirocco learns the city's hyperlocal
spatial temperature structure from the FortyGuard historical archive, then
statistically downscales free coarse synoptic forecasts (NOAA GFS/HRRR or
ECMWF) onto that structure — established downscaling / bias-correction
methodology applied to their grid. This extends the product to 72 h and fills
a visible gap in FortyGuard's own offering. **It is explicitly off the
critical path: D1–D3 ship first.**

## 4. Scope decisions

- **One city, built deep.** Extra cities multiply data engineering and buy
  nothing with judges. City chosen after API recon confirms coverage; ranked
  preference: London (Breathe London hyperlocal AQ network — hyperlocal data
  on *both* axes) > Abu Dhabi (certain coverage, judges' home city) > Miami >
  Los Angeles (best heat–ozone story; coverage unconfirmed).
- **Web map is the demo surface.** A pan/zoom risk surface with a time
  scrubber; the ten-second visual is two single-variable maps versus the
  compound surface disagreeing with both.
- **No accounts required.** The forecast is public; alerting can be
  demonstrated without a login wall.

### Out of scope (this sprint)

Mobile apps · multi-city rollout · personal health profiles · indoor risk ·
non-ozone/PM secondary pollutants beyond what the sensor network provides.

## 5. Success criteria

1. **The interaction is real and shown.** A validated, quantified
   heat–pollution interaction term from this city's data — the analysis a
   judge can read and believe.
2. **The surface is genuinely hyperlocal.** Adjacent neighbourhoods visibly
   diverge; the demo names the streets, not the city.
3. **End-to-end automation.** Scheduled pipelines refresh the forecast without
   manual steps — infrastructure, not a notebook.
4. **The demo lands in ten seconds.** One map that neither a heat app nor an
   AQ app could draw.

## 6. Risks

| Risk | Mitigation |
|---|---|
| FortyGuard coverage excludes preferred city | City ranked list; decision gated on Day-1 recon |
| API rate limits too tight for a full grid | Size grid to measured limits; cache historical pulls in Postgres |
| Historical archive too shallow for seasonal signal | Interaction fitting falls back to open reanalysis + AQ history; FortyGuard still powers the live surface |
| 72 h extension overruns | It's D4/stretch; D1–D3 are submittable without it |
| Solo timeline | Build freeze Fri 29 Aug; final day reserved for video + submission |
