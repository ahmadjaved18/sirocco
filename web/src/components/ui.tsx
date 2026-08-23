import Link from "next/link";

import { band, isRisky } from "@/lib/aqi";
import type { Alert, Prediction } from "@/lib/data";
import { cityName } from "@/lib/data";

/** A rounded content panel — the app's one surface primitive. */
export function Card({
  children,
  className = "",
}: {
  children: React.ReactNode;
  className?: string;
}) {
  return (
    <section
      className={`rounded-2xl border border-black/[0.07] bg-white p-5 shadow-sm dark:border-white/10 dark:bg-white/[0.03] sm:p-6 ${className}`}
    >
      {children}
    </section>
  );
}

export function SectionTitle({
  children,
  hint,
}: {
  children: React.ReactNode;
  hint?: string;
}) {
  return (
    <div className="mb-4">
      <h2 className="text-sm font-semibold tracking-wide text-black/70 uppercase dark:text-white/70">
        {children}
      </h2>
      {hint && (
        <p className="mt-1 text-xs text-black/45 dark:text-white/45">{hint}</p>
      )}
    </div>
  );
}

/** AQI value + category. Colour is always paired with the number and label. */
export function AqiBadge({
  aqi,
  size = "md",
}: {
  aqi: number;
  size?: "sm" | "md" | "lg";
}) {
  const b = band(aqi);
  const dims = {
    sm: "h-9 w-9 text-sm",
    md: "h-14 w-14 text-xl",
    lg: "h-20 w-20 text-3xl",
  }[size];
  return (
    <span
      className={`inline-flex ${dims} shrink-0 items-center justify-center rounded-full font-bold tabular-nums`}
      style={{ backgroundColor: b.bg, color: b.fg }}
    >
      {Math.round(aqi)}
    </span>
  );
}

/**
 * The hazardous-air warning strip.
 *
 * Deliberately collapsed: with a dozen cities, a dozen stacked banners is alert
 * fatigue — it buries the page and trains people to ignore warnings. We lead
 * with the single worst city and summarise the rest on one line.
 */
export function AlertBanner({ alerts }: { alerts: Alert[] }) {
  if (alerts.length === 0) return null;

  const sorted = [...alerts].sort((a, b) => b.peak_aqi - a.peak_aqi);
  const [worst, ...rest] = sorted;
  const b = band(worst.peak_aqi);

  return (
    <div className="mb-8">
      <Link
        href={`/city/${worst.city_id}`}
        className="flex flex-wrap items-center gap-x-3 gap-y-1 rounded-xl border px-4 py-3 text-sm transition hover:brightness-105"
        style={{ borderColor: `${b.bg}55`, backgroundColor: `${b.bg}14` }}
      >
        <span
          className="rounded-md px-2 py-0.5 text-[11px] font-semibold tracking-wide uppercase"
          style={{ backgroundColor: b.bg, color: b.fg }}
        >
          {worst.severity}
        </span>
        <span className="font-medium">
          {cityName(worst.city_id)} — air reaching {worst.category} (AQI{" "}
          {Math.round(worst.peak_aqi)}) in ~{worst.starts_in_h}h
        </span>
        <span className="text-black/55 dark:text-white/55">{worst.advice}</span>
      </Link>

      {rest.length > 0 && (
        <p className="mt-2 px-1 text-xs text-black/55 dark:text-white/55">
          {rest.length} other {rest.length === 1 ? "city is" : "cities are"}{" "}
          forecast to reach unhealthy air:{" "}
          {rest.map((a, i) => (
            <span key={a.city_id}>
              {i > 0 && ", "}
              <Link
                href={`/city/${a.city_id}`}
                className="underline decoration-dotted underline-offset-2 hover:text-black dark:hover:text-white"
              >
                {cityName(a.city_id)}
              </Link>
              <span className="tabular-nums"> {Math.round(a.peak_aqi)}</span>
            </span>
          ))}
        </p>
      )}
    </div>
  );
}

/** The three forecast day-tiles used on cards and the city page. */
export function ForecastTiles({
  forecast,
  size = "md",
}: {
  forecast: Prediction[];
  size?: "sm" | "md";
}) {
  return (
    <div className="grid grid-cols-3 gap-2">
      {forecast.map((f) => {
        const b = band(f.predicted_aqi);
        const days = f.horizon_h / 24;
        return (
          <div
            key={f.horizon_h}
            className="flex flex-col items-center gap-1.5 rounded-xl border border-black/[0.06] py-3 dark:border-white/10"
          >
            <span className="text-[11px] text-black/50 dark:text-white/50">
              in {days} day{days > 1 ? "s" : ""}
            </span>
            <AqiBadge aqi={f.predicted_aqi} size={size === "sm" ? "sm" : "md"} />
            <span
              className="px-1 text-center text-[10px] leading-tight font-medium"
              style={{ color: b.ink }}
            >
              {b.short}
            </span>
          </div>
        );
      })}
    </div>
  );
}

/** Health guidance for the worst air expected in the forecast window. */
export function HealthAdvice({ peakAqi }: { peakAqi: number }) {
  const b = band(peakAqi);
  return (
    <div
      className="rounded-xl border p-4"
      style={{ borderColor: `${b.bg}44`, backgroundColor: `${b.bg}10` }}
    >
      <div className="flex items-center gap-2">
        <span
          className="h-2.5 w-2.5 rounded-full"
          style={{ backgroundColor: b.bg }}
        />
        <span className="text-sm font-semibold" style={{ color: b.ink }}>
          {b.label}
        </span>
      </div>
      <p className="mt-2 text-sm text-black/70 dark:text-white/70">{b.advice}</p>
      {isRisky(peakAqi) && (
        <p className="mt-2 text-xs text-black/50 dark:text-white/50">
          Most at risk: people with asthma or COPD, children, older adults, and
          anyone with heart or lung conditions.
        </p>
      )}
    </div>
  );
}
