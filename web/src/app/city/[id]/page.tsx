import { notFound } from "next/navigation";
import { connection } from "next/server";

import PollutantMeters from "@/components/PollutantMeters";
import TrendChart, { type TrendPoint } from "@/components/TrendChart";
import {
  Card,
  ForecastTiles,
  HealthAdvice,
  SectionTitle,
} from "@/components/ui";
import { band, dayLabel, relativeTime } from "@/lib/aqi";
import {
  CITIES,
  getAlerts,
  getCurrentAll,
  getDrivers,
  getHistory,
  getPredictionsAll,
} from "@/lib/data";

export function generateStaticParams() {
  return CITIES.map((c) => ({ id: c.id }));
}

export default async function CityPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  await connection();
  const { id } = await params;

  const city = CITIES.find((c) => c.id === id);
  if (!city) notFound();

  const [currentAll, predsAll, drivers, history, alerts] = await Promise.all([
    getCurrentAll(),
    getPredictionsAll(),
    getDrivers(id),
    getHistory(id, 7),
    getAlerts(),
  ]);

  const current = currentAll.find((c) => c.city_id === id);
  if (!current) notFound();

  const forecast = predsAll
    .filter((p) => p.city_id === id)
    .sort((a, b) => a.horizon_h - b.horizon_h);
  const alert = alerts.find((a) => a.city_id === id);
  const nowBand = band(current.aqi);
  const peak = Math.max(current.aqi, ...forecast.map((f) => f.predicted_aqi));

  // One continuous timeline: measured history, then the forecast.
  const points: TrendPoint[] = [
    ...history.map((h) => ({
      time: h.event_time,
      aqi: h.aqi,
      kind: "past" as const,
    })),
    ...forecast.map((f) => ({
      time: f.forecast_time,
      aqi: f.predicted_aqi,
      kind: "forecast" as const,
    })),
  ];

  // The cleanest hour ahead — "when is it safe to go out?"
  const best = forecast.length
    ? forecast.reduce((a, b) => (b.predicted_aqi < a.predicted_aqi ? b : a))
    : null;

  return (
    <main className="mx-auto w-full max-w-6xl px-5 py-10 sm:py-12">
      {/* Hero */}
      <header className="mb-8 flex flex-wrap items-end justify-between gap-6">
        <div>
          <p className="text-xs font-medium tracking-wide text-black/45 uppercase dark:text-white/45">
            {city.country}
          </p>
          <h1 className="mt-1 text-4xl font-bold tracking-tight">{city.name}</h1>
          <p
            className="mt-2 text-xl font-medium"
            style={{ color: nowBand.ink }}
          >
            {nowBand.label}
          </p>
          <p className="mt-1 text-xs text-black/40 dark:text-white/40">
            Measured {relativeTime(current.event_time)} · {Math.round(current.temp_c)}
            °C · {current.humidity}% humidity · wind{" "}
            {current.wind_speed.toFixed(1)} m/s
          </p>
        </div>
        <div className="flex flex-col items-center">
          <span
            className="text-7xl font-bold tracking-tight"
            style={{ color: nowBand.ink }}
          >
            {Math.round(current.aqi)}
          </span>
          <span className="text-xs tracking-wide text-black/45 uppercase dark:text-white/45">
            AQI now
          </span>
        </div>
      </header>

      {alert && (
        <div
          className="mb-8 rounded-xl border p-4"
          style={{
            borderColor: `${band(alert.peak_aqi).bg}55`,
            backgroundColor: `${band(alert.peak_aqi).bg}12`,
          }}
        >
          <p className="text-sm font-semibold">
            ⚠️ Air reaching {alert.category} (AQI {Math.round(alert.peak_aqi)})
            in about {alert.starts_in_h} hours
          </p>
          <p className="mt-1 text-sm text-black/65 dark:text-white/65">
            {alert.advice}
          </p>
          <p className="mt-1 text-xs text-black/45 dark:text-white/45">
            Most affected: {alert.affects}
          </p>
        </div>
      )}

      {/* The signature chart */}
      <Card className="mb-6">
        <SectionTitle hint="Measured hourly for the past week, then the model's 3-day outlook.">
          Air quality trend
        </SectionTitle>
        <TrendChart points={points} />
      </Card>

      <div className="grid gap-6 lg:grid-cols-[1.15fr_1fr]">
        {/* Forecast + guidance */}
        <Card>
          <SectionTitle hint="Predicted AQI at 24, 48 and 72 hours ahead.">
            Next 3 days
          </SectionTitle>
          <ForecastTiles forecast={forecast} />

          {best && (
            <p className="mt-4 rounded-lg bg-emerald-50 px-3 py-2 text-sm text-emerald-900 dark:bg-emerald-950/40 dark:text-emerald-200">
              <span className="font-medium">Cleanest day ahead:</span>{" "}
              {dayLabel(best.forecast_time)} (AQI{" "}
              {Math.round(best.predicted_aqi)}) — the best of the next three days
              for time outdoors.
            </p>
          )}

          <div className="mt-5">
            <SectionTitle>What to do</SectionTitle>
            <HealthAdvice peakAqi={peak} />
          </div>
        </Card>

        {/* Why — the SHAP explanation */}
        <Card>
          <SectionTitle hint="Computed with SHAP — how much each factor pushed tomorrow's forecast up or down.">
            Why this forecast
          </SectionTitle>
          {drivers.length === 0 ? (
            <p className="text-sm text-black/50 dark:text-white/50">
              Explanations refresh with the daily training run.
            </p>
          ) : (
            <ul className="space-y-3">
              {drivers.slice(0, 5).map((d) => {
                const width = Math.min(
                  (Math.abs(d.contribution) /
                    Math.abs(drivers[0].contribution)) *
                    100,
                  100,
                );
                const up = d.direction === "up";
                return (
                  <li key={d.label}>
                    <div className="flex items-baseline justify-between gap-3 text-sm">
                      <span>{d.label}</span>
                      <span
                        className="shrink-0 tabular-nums"
                        style={{ color: up ? "#f43f5e" : "#10b981" }}
                      >
                        {up ? "+" : "−"}
                        {Math.abs(d.contribution).toFixed(1)}
                      </span>
                    </div>
                    <div className="mt-1 h-1.5 w-full overflow-hidden rounded-full bg-black/[0.07] dark:bg-white/10">
                      <div
                        className="h-full rounded-full"
                        style={{
                          width: `${Math.max(width, 3)}%`,
                          backgroundColor: up ? "#f43f5e" : "#10b981",
                        }}
                      />
                    </div>
                  </li>
                );
              })}
            </ul>
          )}
          <p className="mt-4 text-xs text-black/40 dark:text-white/40">
            Positive values raise the predicted AQI, negative values lower it.
          </p>
        </Card>
      </div>

      {/* Pollutants */}
      <Card className="mt-6">
        <SectionTitle hint="Current concentrations against World Health Organization 24-hour guidelines.">
          What&apos;s in the air
        </SectionTitle>
        <PollutantMeters current={current} />
      </Card>
    </main>
  );
}
