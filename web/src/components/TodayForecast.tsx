"use client";

import { useEffect, useMemo, useState } from "react";

import { RISK_BANDS, SHIFT_LENGTHS, bandFor, bestWindow, hourLabel } from "@/lib/surface";

/**
 * Today's compound risk at every monitor, including the hours ahead.
 *
 * This is the forward-looking half of the product. `env_params` returns the
 * full local day, so past hours are analysis and the rest is forecast — asking
 * early in the morning yields around twenty hours of lead time.
 *
 * The observed/forecast boundary is drawn explicitly rather than smoothed over.
 * Someone deciding whether to move a crew's shift is entitled to know which
 * half of the chart is a measurement and which is a projection.
 */

interface Site {
  site_id: string;
  name: string;
  setting: string;
  lat: number;
  lon: number;
  hours: number[];
  temp_c: (number | null)[];
  wet_bulb_c: (number | null)[];
  aqi_o3: (number | null)[];
  aqi_pm25: (number | null)[];
  risk: (number | null)[];
  heat: (number | null)[];
  pollution: (number | null)[];
  interaction: (number | null)[];
  is_forecast: boolean[];
}

interface ForecastPayload {
  date: string;
  timezone: string;
  generated_utc: string;
  current_local_hour: number;
  n_sites: number;
  pollution_source: string;
  horizon_note: string;
  citywide_hourly: (number | null)[];
  sites: Site[];
}

export default function TodayForecast() {
  const [data, setData] = useState<ForecastPayload | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [siteId, setSiteId] = useState<string | null>(null);
  const [shiftHours, setShiftHours] = useState<number>(8);

  useEffect(() => {
    fetch("/surfaces/forecast_today.json")
      .then((r) => {
        if (!r.ok) throw new Error("no forecast available");
        return r.json();
      })
      .then(setData)
      .catch((e) => setError(String(e)));
  }, []);

  const site = useMemo(
    () => data?.sites.find((s) => s.site_id === siteId) ?? null,
    [data, siteId]
  );

  const series = useMemo(
    () => (site ? site.risk : data?.citywide_hourly ?? null),
    [site, data]
  );

  const plan = useMemo(
    () => (series ? bestWindow(series, shiftHours) : null),
    [series, shiftHours]
  );

  /** Sites ranked by their worst forecast hour — who needs attention first. */
  const ranked = useMemo(() => {
    if (!data) return [];
    return data.sites
      .map((s) => {
        const ahead = s.risk.filter((v, i) => v !== null && s.is_forecast[i]) as number[];
        return {
          site: s,
          peak: ahead.length ? Math.max(...ahead) : null,
          peakHour: ahead.length
            ? s.hours[s.risk.findIndex((v, i) => s.is_forecast[i] && v === Math.max(...ahead))]
            : null,
        };
      })
      .filter((r) => r.peak !== null)
      .sort((a, b) => (b.peak ?? 0) - (a.peak ?? 0))
      .slice(0, 6);
  }, [data]);

  if (error) {
    return (
      <div className="rounded-xl border border-black/10 p-5 text-sm text-black/55 dark:border-white/10 dark:text-white/55">
        Forecast unavailable — run{" "}
        <code className="rounded bg-black/5 px-1 dark:bg-white/10">
          python -m ml.pipelines.forecast
        </code>
        .
      </div>
    );
  }

  if (!data || !series) {
    return (
      <div className="rounded-xl border border-black/10 p-5 text-sm text-black/50 dark:border-white/10 dark:text-white/50">
        Loading today&rsquo;s forecast…
      </div>
    );
  }

  const forecastCount = data.sites[0]?.is_forecast.filter(Boolean).length ?? 0;
  const band = plan ? bandFor(plan.mean) : null;
  const inWindow = (h: number) => {
    if (!plan) return false;
    const end = plan.start + shiftHours;
    return h >= plan.start ? h < end : h + 24 < end;
  };

  return (
    <div className="rounded-xl border border-orange-500/30 bg-orange-500/[0.04] p-5">
      <div className="mb-4 flex flex-wrap items-start justify-between gap-3">
        <div>
          <div className="flex items-center gap-2">
            <span className="relative flex h-2 w-2">
              <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-orange-500 opacity-60" />
              <span className="relative inline-flex h-2 w-2 rounded-full bg-orange-500" />
            </span>
            <h2 className="text-lg font-semibold">
              Today — {forecastCount} hours ahead
            </h2>
          </div>
          <p className="mt-0.5 text-sm text-black/55 dark:text-white/55">
            {data.date} · {data.n_sites} monitors · now {hourLabel(data.current_local_hour)}{" "}
            local
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <select
            value={siteId ?? ""}
            onChange={(e) => setSiteId(e.target.value || null)}
            className="rounded-md border border-black/15 bg-transparent px-2 py-1.5 text-sm dark:border-white/20"
          >
            <option value="">City average</option>
            {data.sites.map((s) => (
              <option key={s.site_id} value={s.site_id}>
                {s.name}
              </option>
            ))}
          </select>
          <div className="flex gap-1 rounded-lg border border-black/10 p-0.5 dark:border-white/15">
            {SHIFT_LENGTHS.map((length) => (
              <button
                key={length}
                onClick={() => setShiftHours(length)}
                className={`rounded-md px-2.5 py-1 text-sm font-medium transition ${
                  shiftHours === length
                    ? "bg-orange-500 text-white"
                    : "hover:bg-black/5 dark:hover:bg-white/10"
                }`}
              >
                {length}h
              </button>
            ))}
          </div>
        </div>
      </div>

      {plan && band && (
        <div className="mb-4 rounded-lg bg-black/[0.04] p-3 dark:bg-white/[0.05]">
          <span className="text-sm text-black/55 dark:text-white/55">
            Safest {shiftHours}-hour shift{site ? ` at ${site.name}` : " city-wide"}:
          </span>{" "}
          <strong className="text-lg">
            {hourLabel(plan.start)} – {hourLabel((plan.start + shiftHours) % 24)}
          </strong>{" "}
          <span
            className="rounded px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wide"
            style={{ backgroundColor: band.color, color: "#111" }}
          >
            {band.name}
          </span>
          <p className="mt-1 text-xs text-black/50 dark:text-white/50">{band.advice}</p>
        </div>
      )}

      {/* 24-hour profile, observed vs forecast */}
      <div className="mb-1.5 flex items-baseline justify-between text-xs text-black/45 dark:text-white/45">
        <span>Compound risk · solid = observed, outlined = forecast</span>
        <span>local time</span>
      </div>
      <div className="flex h-24 items-end gap-[2px]">
        {series.map((value, hour) => {
          const isForecast = hour > data.current_local_hour;
          const color = bandFor(value).color;
          const height = value === null ? 2 : Math.max(4, value * 100);
          return (
            <div
              key={hour}
              className="flex-1"
              style={{ height: `${height}%` }}
              title={`${hourLabel(hour)} — risk ${value?.toFixed(3) ?? "—"}${
                isForecast ? " (forecast)" : ""
              }`}
            >
              <div
                className="h-full w-full rounded-sm"
                style={{
                  backgroundColor: isForecast ? "transparent" : color,
                  border: `1.5px solid ${color}`,
                  opacity: inWindow(hour) ? 1 : 0.35,
                }}
              />
            </div>
          );
        })}
      </div>
      <div className="mt-1 flex justify-between text-[10px] text-black/40 dark:text-white/40">
        <span>12 AM</span>
        <span>6 AM</span>
        <span>12 PM</span>
        <span>6 PM</span>
        <span>11 PM</span>
      </div>

      {/* Where to look first */}
      {ranked.length > 0 && (
        <div className="mt-4 border-t border-black/10 pt-3 dark:border-white/10">
          <div className="mb-2 text-xs font-medium text-black/55 dark:text-white/55">
            Highest forecast risk in the hours ahead
          </div>
          <div className="space-y-1">
            {ranked.map(({ site: s, peak, peakHour }) => (
              <button
                key={s.site_id}
                onClick={() => setSiteId(s.site_id)}
                className="flex w-full items-center gap-2 rounded px-1.5 py-1 text-left text-xs hover:bg-black/5 dark:hover:bg-white/10"
              >
                <span
                  className="h-2 w-2 shrink-0 rounded-sm"
                  style={{ backgroundColor: bandFor(peak).color }}
                />
                <span className="flex-1 truncate">{s.name}</span>
                <span className="text-black/45 dark:text-white/45">
                  {s.setting.toLowerCase()}
                </span>
                <span className="w-16 text-right font-mono tabular-nums">
                  {peak?.toFixed(3)}
                </span>
                <span className="w-14 text-right text-black/45 dark:text-white/45">
                  {peakHour !== null ? hourLabel(peakHour) : "—"}
                </span>
              </button>
            ))}
          </div>
        </div>
      )}

      <p className="mt-3 border-t border-black/10 pt-2.5 text-[11px] leading-relaxed text-black/45 dark:border-white/10 dark:text-white/45">
        {data.horizon_note} {data.pollution_source}
      </p>

      <div className="mt-2 flex flex-wrap gap-x-3 gap-y-1 text-[11px]">
        {RISK_BANDS.map((b) => (
          <span key={b.name} className="flex items-center gap-1">
            <span
              className="inline-block h-2 w-2 rounded-sm"
              style={{ backgroundColor: b.color }}
            />
            {b.name}
          </span>
        ))}
      </div>
    </div>
  );
}
