import Link from "next/link";
import { connection } from "next/server";

import CityPicker, { type CityRow } from "@/components/CityPicker";
import { AlertBanner, AqiBadge, Card, ForecastTiles } from "@/components/ui";
import { band, relativeTime } from "@/lib/aqi";
import {
  CITIES,
  FEATURED_CITIES,
  getAlerts,
  getCurrentAll,
  getPredictionsAll,
} from "@/lib/data";

export default async function Home() {
  // Render at request time so forecasts are always current.
  await connection();

  const [current, preds, alerts] = await Promise.all([
    getCurrentAll(),
    getPredictionsAll(),
    getAlerts(),
  ]);

  const featured = FEATURED_CITIES.filter((c) =>
    current.some((x) => x.city_id === c.id),
  );

  // Every city we have data for, for the searchable browser below.
  const allRows: CityRow[] = CITIES.map((c) => {
    const now = current.find((x) => x.city_id === c.id);
    const cityPreds = preds.filter((p) => p.city_id === c.id);
    return {
      id: c.id,
      name: c.name,
      aqi: now?.aqi ?? null,
      peak: cityPreds.length
        ? Math.max(...cityPreds.map((p) => p.predicted_aqi))
        : null,
    };
  }).filter((r) => r.aqi !== null);

  // Lead with the city that needs attention most — across ALL cities, not just
  // the featured ones, because the story is wherever the air is worst.
  const worst = [...CITIES.filter((c) =>
    current.some((x) => x.city_id === c.id),
  )].sort((a, b) => {
    const peak = (id: string) =>
      Math.max(
        ...preds.filter((p) => p.city_id === id).map((p) => p.predicted_aqi),
        current.find((c) => c.city_id === id)?.aqi ?? 0,
      );
    return peak(b.id) - peak(a.id);
  })[0];

  const heroCurrent = current.find((c) => c.city_id === worst?.id);
  const heroBand = heroCurrent ? band(heroCurrent.aqi) : null;
  const heroForecast = preds
    .filter((p) => p.city_id === worst?.id)
    .sort((a, b) => a.horizon_h - b.horizon_h);

  return (
    <main className="mx-auto w-full max-w-6xl px-5 py-10 sm:py-14">
      <header className="mb-8">
        <h1 className="text-3xl font-bold tracking-tight sm:text-5xl">
          Heat and dirty air are
          <br className="hidden sm:block" /> one risk, not two
        </h1>
        <p className="mt-3 max-w-2xl text-base text-black/60 dark:text-white/60">
          Sirocco forecasts compound heat + air-quality health risk street by
          street, so outdoor workers and sensitive groups can plan{" "}
          <em className="not-italic text-black/80 dark:text-white/80">
            before
          </em>{" "}
          the air turns dangerous.
        </p>
      </header>

      <AlertBanner alerts={alerts} />

      {/* Hero — the city that needs attention */}
      {heroCurrent && heroBand && (
        <Card className="mb-8 overflow-hidden !p-0">
          <div className="grid gap-6 p-6 sm:grid-cols-[1fr_auto] sm:items-center sm:p-8">
            <div>
              <p className="text-xs font-medium tracking-wide text-black/45 uppercase dark:text-white/45">
                Needs attention now
              </p>
              <h2 className="mt-1 text-2xl font-semibold">{worst.name}</h2>
              <p
                className="mt-1 text-lg font-medium"
                style={{ color: heroBand.ink }}
              >
                {heroBand.label}
              </p>
              <p className="mt-3 max-w-lg text-sm text-black/60 dark:text-white/60">
                {heroBand.advice}
              </p>
              <Link
                href={`/city/${worst.id}`}
                className="mt-4 inline-flex items-center gap-1.5 text-sm font-medium text-emerald-700 hover:underline dark:text-emerald-400"
              >
                See the 3-day forecast and why →
              </Link>
            </div>

            <div className="flex flex-col items-center gap-1">
              {/* the single hero figure for this view */}
              <span
                className="text-6xl font-bold tracking-tight sm:text-7xl"
                style={{ color: heroBand.ink }}
              >
                {Math.round(heroCurrent.aqi)}
              </span>
              <span className="text-xs tracking-wide text-black/45 uppercase dark:text-white/45">
                AQI now
              </span>
              <span className="mt-1 text-[11px] text-black/35 dark:text-white/35">
                updated {relativeTime(heroCurrent.event_time)}
              </span>
            </div>
          </div>

          {heroForecast.length > 0 && (
            <div className="border-t border-black/[0.07] bg-black/[0.02] px-6 py-5 dark:border-white/10 dark:bg-white/[0.02] sm:px-8">
              <p className="mb-3 text-xs font-medium tracking-wide text-black/45 uppercase dark:text-white/45">
                Next 3 days
              </p>
              <ForecastTiles forecast={heroForecast} />
            </div>
          )}
        </Card>
      )}

      {/* Featured cities */}
      <h2 className="mb-4 text-sm font-semibold tracking-wide text-black/70 uppercase dark:text-white/70">
        Major cities
      </h2>
      <div className="grid gap-5 sm:grid-cols-2 lg:grid-cols-3">
        {featured.map((c) => {
          const now = current.find((x) => x.city_id === c.id)!;
          const forecast = preds
            .filter((p) => p.city_id === c.id)
            .sort((a, b) => a.horizon_h - b.horizon_h);
          const b = band(now.aqi);
          return (
            <Link key={c.id} href={`/city/${c.id}`} className="group">
              <Card className="h-full transition group-hover:border-black/20 dark:group-hover:border-white/25">
                <div className="flex items-start justify-between gap-3">
                  <div>
                    <h3 className="text-lg font-semibold">{c.name}</h3>
                    <p className="text-xs text-black/45 dark:text-white/45">
                      PM2.5 {Math.round(now.pm25)} · {Math.round(now.temp_c)}°C ·
                      wind {Math.round(now.wind_speed)} m/s
                    </p>
                    <p
                      className="mt-2 text-sm font-medium"
                      style={{ color: b.ink }}
                    >
                      {b.label}
                    </p>
                  </div>
                  <AqiBadge aqi={now.aqi} size="lg" />
                </div>
                <div className="mt-5">
                  <ForecastTiles forecast={forecast} size="sm" />
                </div>
              </Card>
            </Link>
          );
        })}
      </div>

      {/* Every city, searchable */}
      <div className="mt-12 scroll-mt-20" id="all-cities">
        <CityPicker cities={allRows} />
      </div>

      {/* How it works — the credibility strip */}
      <div className="mt-12 grid gap-5 sm:grid-cols-3">
        {[
          {
            title: "Trained on 2.5 years of data",
            body: `270,000 hourly readings of pollutants and weather across ${CITIES.length} cities, refreshed every hour.`,
          },
          {
            title: "Benchmarked, not guessed",
            body: "Ridge, Random Forest and a TensorFlow LSTM compete each day. The best model per horizon ships.",
          },
          {
            title: "Explains itself",
            body: "Every forecast comes with the factors that drove it, computed with SHAP — no black box.",
          },
        ].map((f) => (
          <div key={f.title}>
            <h3 className="text-sm font-semibold">{f.title}</h3>
            <p className="mt-1.5 text-sm text-black/55 dark:text-white/55">
              {f.body}
            </p>
          </div>
        ))}
      </div>
    </main>
  );
}
