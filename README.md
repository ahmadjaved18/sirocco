# Sirocco — hyperlocal heat + air quality risk

> Heat and dirty air are one risk, not two. Sirocco forecasts their compound
> health risk street by street, with early warning — built for the
> **FortyGuard Hackathon '26**.

**Tracks:** Government & Environment × Model Designing × Data Analysis & Correlation

## The premise

Every heat tool shows temperature. Every air-quality tool shows pollution.
Nobody shows what the epidemiology actually says matters — the two together:

1. **Heat makes you inhale more pollution.** Higher temperature raises
   respiratory rate, so at identical concentration, more pollutant enters
   the lungs per hour.
2. **Heat manufactures pollution.** Ozone forms photochemically; hot, sunny
   days create the pollutant on the spot.
3. **The combination is superadditive.** Documented heat + ozone mortality
   effects are worse than either alone — and worse than their sum.

City-wide averages hide the neighbourhoods where both peak at once. Sirocco
puts **one compound risk surface** on a hyperlocal city grid (~1 km cells,
hourly): which cells, which hours, who should change their plans. Built for
outdoor workers and residents of low-shade, poor-air neighbourhoods.

## What it does

- **Compound risk index** — an empirically fitted heat × pollution interaction,
  not a naive overlay of two maps (see [docs/PRD.md](docs/PRD.md)).
- **Hyperlocal forecast** — FortyGuard geohash6 temperature intelligence paired
  with a dense urban air-quality sensor network.
- **Early warning** — flags grid cells before they cross into high-risk hours.
- **Extended horizon (stretch)** — FortyGuard forecasts 12 h ahead; Sirocco
  learns the city's hyperlocal spatial structure from the historical archive
  and statistically downscales coarse synoptic forecasts to extend it to 72 h.

## Stack

Python ML pipelines · FastAPI · Next.js map frontend · Supabase Postgres ·
GitHub Actions scheduling · Vercel.

```
ml/         feature, training, inference, alert pipelines
api/        read-only FastAPI serving layer
web/        Next.js app — risk map + early warning UI
db/         Postgres schema
docs/       PRD · architecture
```

> **Status: build sprint (18–30 Aug 2026).** The current city config is
> inherited placeholder scaffolding; it is replaced with the chosen
> FortyGuard-covered city grid after API recon.

## Setup

```bash
cp .env.example .env           # fill in keys — never committed
pip install -r requirements.txt
cd web && npm install
```

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for how the pieces fit.

---

*Sirocco: the hot desert wind that carries dust — heat and air quality in one word.*
