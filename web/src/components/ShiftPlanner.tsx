"use client";

import { useEffect, useMemo, useState } from "react";

import {
  type Profiles,
  RISK_BANDS,
  SHIFT_LENGTHS,
  bandFor,
  bestWindow,
  hourLabel,
  loadProfiles,
  tileSeries,
} from "@/lib/surface";

/**
 * The answer an outdoor crew actually needs: when should we work today?
 *
 * A risk map says today is dangerous. It does not say what to do, and "stay
 * inside" is not advice you can give a roofing crew — the work still happens.
 * This narrows it to something answerable: given this location and an N-hour
 * shift, which window carries the least compound exposure?
 *
 * Phoenix has no state outdoor-heat standard and federal OSHA's rule is still
 * phasing in, so employers are making this call today with no tooling at all.
 */

interface Props {
  date: string;
  /** Tile the user clicked on the map, if any. */
  selectedTile: number | null;
  onClearSelection?: () => void;
}

export default function ShiftPlanner({ date, selectedTile, onClearSelection }: Props) {
  const [profiles, setProfiles] = useState<Profiles | null>(null);
  const [shiftHours, setShiftHours] = useState<number>(8);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    loadProfiles(date).then(setProfiles).catch((e) => setError(String(e)));
  }, [date]);

  const series = useMemo(() => {
    if (!profiles) return null;
    return selectedTile !== null
      ? tileSeries(profiles, selectedTile)
      : profiles.citywide_hourly;
  }, [profiles, selectedTile]);

  const plan = useMemo(() => {
    if (!series) return null;
    const best = bestWindow(series, shiftHours);
    if (!best) return null;

    // The contrast is what makes the recommendation land: a crew that does not
    // plan tends to land on the worst window, not the average one.
    const doubled = [...series, ...series];
    let worstMean = -Infinity;
    let worstStart = 0;
    for (let s = 0; s < 24; s++) {
      const w = doubled.slice(s, s + shiftHours).filter((v): v is number => v !== null);
      if (!w.length) continue;
      const m = w.reduce((a, b) => a + b, 0) / w.length;
      if (m > worstMean) {
        worstMean = m;
        worstStart = s;
      }
    }
    const reduction =
      worstMean > 0 ? ((worstMean - best.mean) / worstMean) * 100 : null;
    return { ...best, worstMean, worstStart, reduction };
  }, [series, shiftHours]);

  if (error) {
    return (
      <div className="rounded-lg border border-red-500/30 bg-red-500/5 p-4 text-sm">
        Could not load shift profiles: {error}
      </div>
    );
  }

  if (!profiles || !series || !plan) {
    return (
      <div className="rounded-xl border border-black/10 p-5 text-sm text-black/50 dark:border-white/10 dark:text-white/50">
        Loading shift profiles…
      </div>
    );
  }

  const band = bandFor(plan.mean);
  const inBest = (h: number) => {
    const end = plan.start + shiftHours;
    return h >= plan.start ? h < end : h + 24 < end;
  };

  return (
    <div className="rounded-xl border border-black/10 p-5 dark:border-white/10">
      <div className="mb-4 flex flex-wrap items-start justify-between gap-3">
        <div>
          <h3 className="text-lg font-semibold">Shift planner</h3>
          <p className="mt-0.5 text-sm text-black/55 dark:text-white/55">
            {selectedTile !== null ? (
              <>
                For the selected cell —{" "}
                <span className="font-mono">
                  {profiles.lat[selectedTile].toFixed(4)},{" "}
                  {profiles.lon[selectedTile].toFixed(4)}
                </span>
                {onClearSelection && (
                  <button
                    onClick={onClearSelection}
                    className="ml-2 underline underline-offset-2 hover:no-underline"
                  >
                    use city average
                  </button>
                )}
              </>
            ) : (
              "City average — click any cell on the map for a specific site."
            )}
          </p>
        </div>

        <div className="flex gap-1 rounded-lg border border-black/10 p-0.5 dark:border-white/15">
          {SHIFT_LENGTHS.map((length) => (
            <button
              key={length}
              onClick={() => setShiftHours(length)}
              className={`rounded-md px-3 py-1 text-sm font-medium transition ${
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

      {/* The recommendation */}
      <div className="mb-5 rounded-lg bg-black/[0.03] p-4 dark:bg-white/[0.04]">
        <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
          <span className="text-sm text-black/55 dark:text-white/55">
            Safest {shiftHours}-hour window:
          </span>
          <span className="text-2xl font-bold tracking-tight">
            {hourLabel(plan.start)} – {hourLabel((plan.start + shiftHours) % 24)}
          </span>
          <span
            className="rounded px-2 py-0.5 text-xs font-semibold uppercase tracking-wide"
            style={{ backgroundColor: band.color, color: "#111" }}
          >
            {band.name}
          </span>
        </div>

        {plan.reduction !== null && plan.reduction > 0.5 && (
          <p className="mt-2 text-sm">
            Cuts compound exposure{" "}
            <strong className="text-orange-600 dark:text-orange-400">
              {plan.reduction.toFixed(0)}%
            </strong>{" "}
            versus the worst window, which starts{" "}
            {hourLabel(plan.worstStart)}.
          </p>
        )}
        <p className="mt-1 text-xs text-black/50 dark:text-white/50">
          Mean risk {plan.mean.toFixed(3)} over the window · peaks at{" "}
          {plan.peak.toFixed(3)} · {band.advice}
        </p>
      </div>

      {/* 24-hour profile with the window marked */}
      <div>
        <div className="mb-1.5 flex items-baseline justify-between text-xs text-black/45 dark:text-white/45">
          <span>Compound risk through the day</span>
          <span>local time</span>
        </div>
        <div className="flex h-28 items-end gap-[2px]">
          {series.map((value, hour) => {
            const height = value === null ? 2 : Math.max(3, value * 100);
            const highlighted = inBest(hour);
            return (
              <div
                key={hour}
                className="group relative flex-1"
                style={{ height: `${height}%` }}
                title={`${hourLabel(hour)} — risk ${value?.toFixed(3) ?? "—"}`}
              >
                <div
                  className={`h-full w-full rounded-sm transition ${
                    highlighted ? "" : "opacity-25"
                  }`}
                  style={{ backgroundColor: bandFor(value).color }}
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
        <p className="mt-2 text-xs text-black/45 dark:text-white/45">
          Highlighted bars are the recommended window. Windows may wrap past
          midnight — Phoenix&rsquo;s hyperlocal heat signal is nocturnal, so for many
          sites the genuinely safest shift starts in the evening.
        </p>
      </div>

      {/* Band reference */}
      <div className="mt-4 flex flex-wrap gap-x-3 gap-y-1 border-t border-black/10 pt-3 text-[11px] dark:border-white/10">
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
