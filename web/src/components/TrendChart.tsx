"use client";

import { useMemo, useState } from "react";

import { band, timeLabel, dayLabel } from "@/lib/aqi";

export type TrendPoint = {
  time: string;
  aqi: number;
  kind: "past" | "forecast";
};

/**
 * The signature chart: recent history and the 3-day forecast on one continuous
 * timeline, split by a "now" divider.
 *
 * Design notes (see the dataviz method):
 *  - one series, so no legend box — the title names it; past vs forecast is
 *    distinguished by line style AND an explicit "Now" divider label, never by
 *    colour alone.
 *  - AQI band thresholds are drawn as recessive hairlines so a reader can see
 *    which health band the line is crossing into.
 *  - crosshair + tooltip on hover; the whole plot is one hit area, so there are
 *    no small targets to miss.
 */
export default function TrendChart({
  points,
  height = 260,
}: {
  points: TrendPoint[];
  height?: number;
}) {
  const [hover, setHover] = useState<number | null>(null);

  const W = 820;
  const H = height;
  const M = { top: 18, right: 18, bottom: 30, left: 38 };
  const plotW = W - M.left - M.right;
  const plotH = H - M.top - M.bottom;

  const { xs, ys, maxY, pastPath, futurePath, areaPath, nowX, ticks } =
    useMemo(() => {
      const values = points.map((p) => p.aqi);
      const rawMax = Math.max(...values, 60);
      // Round up to a clean number so the axis ticks read nicely.
      const maxY = Math.ceil(rawMax / 50) * 50;

      // Position by TIMESTAMP, not array index: the forecast has only 3 points
      // but spans 72 real hours, so an index-based axis would squash it into a
      // sliver and misrepresent time.
      const times = points.map((p) => new Date(p.time).getTime());
      const t0 = times[0];
      const span = Math.max(times[times.length - 1] - t0, 1);

      const x = (i: number) => M.left + ((times[i] - t0) / span) * plotW;
      const y = (v: number) => M.top + plotH - (v / maxY) * plotH;

      const xs = points.map((_, i) => x(i));
      const ys = points.map((p) => y(p.aqi));

      const firstFuture = points.findIndex((p) => p.kind === "forecast");
      const splitIdx = firstFuture === -1 ? points.length - 1 : firstFuture - 1;

      const line = (from: number, to: number) =>
        points
          .slice(from, to + 1)
          .map((p, k) => `${k === 0 ? "M" : "L"}${x(from + k)},${y(p.aqi)}`)
          .join(" ");

      const pastPath = line(0, Math.max(splitIdx, 0));
      const futurePath =
        firstFuture === -1 ? "" : line(Math.max(splitIdx, 0), points.length - 1);

      const areaPath =
        `M${x(0)},${M.top + plotH} ` +
        points.map((p, i) => `L${x(i)},${y(p.aqi)}`).join(" ") +
        ` L${x(points.length - 1)},${M.top + plotH} Z`;

      const nowX = firstFuture === -1 ? null : x(Math.max(splitIdx, 0));

      const step = maxY <= 150 ? 50 : maxY <= 300 ? 100 : 150;
      const ticks: number[] = [];
      for (let v = 0; v <= maxY; v += step) ticks.push(v);

      return { xs, ys, maxY, pastPath, futurePath, areaPath, nowX, ticks };
    }, [points, plotH, plotW, M.left, M.top]);

  if (points.length === 0) return null;

  const active = hover ?? null;
  const activePoint = active === null ? null : points[active];
  const currentBand = band(points[points.length - 1].aqi);

  // AQI health thresholds worth drawing (only those inside the visible range).
  const thresholds = [50, 100, 150, 200, 300].filter((t) => t < maxY);

  return (
    <figure className="m-0">
      <svg
        viewBox={`0 0 ${W} ${H}`}
        className="w-full"
        style={{ height: "auto" }}
        role="img"
        aria-label="Air quality index over the past week and the next three days"
        onMouseLeave={() => setHover(null)}
        onMouseMove={(e) => {
          const rect = e.currentTarget.getBoundingClientRect();
          const px = ((e.clientX - rect.left) / rect.width) * W;
          // Nearest point by drawn position (x is time-based, not evenly spaced).
          let best = 0;
          for (let i = 1; i < xs.length; i++) {
            if (Math.abs(xs[i] - px) < Math.abs(xs[best] - px)) best = i;
          }
          setHover(best);
        }}
      >
        <defs>
          <linearGradient id="trendFill" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor={currentBand.bg} stopOpacity="0.28" />
            <stop offset="100%" stopColor={currentBand.bg} stopOpacity="0.02" />
          </linearGradient>
        </defs>

        {/* y gridlines — recessive hairlines */}
        {ticks.map((t) => {
          const y = M.top + plotH - (t / maxY) * plotH;
          return (
            <g key={t}>
              <line
                x1={M.left}
                x2={W - M.right}
                y1={y}
                y2={y}
                className="stroke-black/10 dark:stroke-white/10"
                strokeWidth="1"
              />
              <text
                x={M.left - 8}
                y={y + 4}
                textAnchor="end"
                className="fill-black/40 text-[11px] tabular-nums dark:fill-white/40"
              >
                {t}
              </text>
            </g>
          );
        })}

        {/* health-band thresholds */}
        {thresholds.map((t) => {
          const y = M.top + plotH - (t / maxY) * plotH;
          const b = band(t + 1);
          return (
            <line
              key={`th-${t}`}
              x1={M.left}
              x2={W - M.right}
              y1={y}
              y2={y}
              stroke={b.bg}
              strokeOpacity="0.35"
              strokeWidth="1"
              strokeDasharray="2 4"
            />
          );
        })}

        <path d={areaPath} fill="url(#trendFill)" />

        {/* past: solid */}
        <path
          d={pastPath}
          fill="none"
          stroke={currentBand.bg}
          strokeWidth="2"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
        {/* forecast: dashed — style, not colour, carries the distinction */}
        {futurePath && (
          <path
            d={futurePath}
            fill="none"
            stroke={currentBand.bg}
            strokeWidth="2"
            strokeDasharray="5 4"
            strokeLinecap="round"
            strokeLinejoin="round"
          />
        )}

        {/* "now" divider */}
        {nowX !== null && (
          <g>
            <line
              x1={nowX}
              x2={nowX}
              y1={M.top}
              y2={M.top + plotH}
              className="stroke-black/25 dark:stroke-white/25"
              strokeWidth="1"
            />
            <text
              x={nowX + 5}
              y={M.top + 11}
              className="fill-black/45 text-[11px] font-medium dark:fill-white/45"
            >
              now
            </text>
          </g>
        )}

        {/* x labels: first, now, last */}
        {[0, points.length - 1].map((i) => (
          <text
            key={`x-${i}`}
            x={Math.min(Math.max(xs[i], M.left + 18), W - M.right - 18)}
            y={H - 9}
            textAnchor={i === 0 ? "start" : "end"}
            className="fill-black/40 text-[11px] dark:fill-white/40"
          >
            {dayLabel(points[i].time)}
          </text>
        ))}

        {/* hover crosshair + marker */}
        {active !== null && (
          <g pointerEvents="none">
            <line
              x1={xs[active]}
              x2={xs[active]}
              y1={M.top}
              y2={M.top + plotH}
              className="stroke-black/30 dark:stroke-white/30"
              strokeWidth="1"
            />
            <circle
              cx={xs[active]}
              cy={ys[active]}
              r="5"
              fill={band(points[active].aqi).bg}
              className="stroke-white dark:stroke-neutral-900"
              strokeWidth="2"
            />
          </g>
        )}
      </svg>

      {/* tooltip / readout — lives outside the SVG so it inherits page type */}
      <figcaption className="mt-2 flex min-h-9 items-center justify-between gap-3 text-xs">
        {activePoint ? (
          <span className="flex items-center gap-2">
            <span
              className="inline-block h-2.5 w-2.5 rounded-full"
              style={{ backgroundColor: band(activePoint.aqi).bg }}
            />
            <span className="font-medium tabular-nums">
              AQI {Math.round(activePoint.aqi)}
            </span>
            <span className="text-black/50 dark:text-white/50">
              {band(activePoint.aqi).label} ·{" "}
              {dayLabel(activePoint.time)} {timeLabel(activePoint.time)}
              {activePoint.kind === "forecast" && " · forecast"}
            </span>
          </span>
        ) : (
          <span className="text-black/40 dark:text-white/40">
            Hover the chart for any hour
          </span>
        )}
        <span className="flex shrink-0 items-center gap-3 text-black/45 dark:text-white/45">
          <span className="flex items-center gap-1.5">
            <svg width="16" height="2" aria-hidden>
              <line
                x1="0"
                y1="1"
                x2="16"
                y2="1"
                stroke={currentBand.bg}
                strokeWidth="2"
              />
            </svg>
            measured
          </span>
          <span className="flex items-center gap-1.5">
            <svg width="16" height="2" aria-hidden>
              <line
                x1="0"
                y1="1"
                x2="16"
                y2="1"
                stroke={currentBand.bg}
                strokeWidth="2"
                strokeDasharray="4 3"
              />
            </svg>
            forecast
          </span>
        </span>
      </figcaption>
    </figure>
  );
}
