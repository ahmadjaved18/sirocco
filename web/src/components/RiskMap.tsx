"use client";

import { useEffect, useMemo, useRef, useState } from "react";

import {
  type Layer,
  type SurfaceHour,
  bandFor,
  layerValues,
  rampColor,
} from "@/lib/surface";

/**
 * Canvas renderer for the risk surface.
 *
 * Canvas rather than SVG or a mapping library: 8,287 tiles as DOM nodes stalls
 * the scrubber, and every JS map library needs either a CDN or a tile key.
 * A canvas draws the whole surface in one pass, redraws instantly when the hour
 * or layer changes, and adds no dependency that can fail at deploy time.
 */

interface Props {
  surface: SurfaceHour;
  layer: Layer;
  landmarks?: { name: string; lat: number; lon: number }[];
  onSelect?: (tileIndex: number) => void;
  selected?: number | null;
}

interface Hover {
  index: number;
  x: number;
  y: number;
}

const PADDING = 8;

export default function RiskMap({
  surface,
  layer,
  landmarks = [],
  onSelect,
  selected = null,
}: Props) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const [hover, setHover] = useState<Hover | null>(null);
  const [size, setSize] = useState({ width: 800, height: 560 });

  const bounds = useMemo(() => {
    // Looped rather than Math.min(...array): the spread pushes every element
    // as a separate argument, so a large enough surface blows the call stack.
    // 8,287 tiles is under the limit today, but the grid size is a config value
    // and a 60 m granularity would triple it.
    let minLat = Infinity;
    let maxLat = -Infinity;
    let minLon = Infinity;
    let maxLon = -Infinity;
    for (let i = 0; i < surface.lat.length; i++) {
      const la = surface.lat[i];
      const lo = surface.lon[i];
      if (la < minLat) minLat = la;
      if (la > maxLat) maxLat = la;
      if (lo < minLon) minLon = lo;
      if (lo > maxLon) maxLon = lo;
    }
    return { minLat, maxLat, minLon, maxLon };
  }, [surface]);

  const values = useMemo(() => layerValues(surface, layer), [surface, layer]);

  // Keep the canvas matched to its container, and to the device pixel ratio so
  // tiles stay crisp on retina displays instead of blurring.
  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas?.parentElement) return;
    const observer = new ResizeObserver(([entry]) => {
      const { width } = entry.contentRect;
      const aspect =
        (bounds.maxLat - bounds.minLat) /
        ((bounds.maxLon - bounds.minLon) *
          Math.cos((((bounds.maxLat + bounds.minLat) / 2) * Math.PI) / 180));
      setSize({ width, height: Math.max(320, width * aspect) });
    });
    observer.observe(canvas.parentElement);
    return () => observer.disconnect();
  }, [bounds]);

  const project = useMemo(() => {
    const w = size.width - PADDING * 2;
    const h = size.height - PADDING * 2;
    const lonSpan = bounds.maxLon - bounds.minLon || 1;
    const latSpan = bounds.maxLat - bounds.minLat || 1;
    return (lat: number, lon: number) => ({
      x: PADDING + ((lon - bounds.minLon) / lonSpan) * w,
      // Latitude increases northward but canvas y increases downward.
      y: PADDING + (1 - (lat - bounds.minLat) / latSpan) * h,
    });
  }, [bounds, size]);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    const dpr = window.devicePixelRatio || 1;
    canvas.width = size.width * dpr;
    canvas.height = size.height * dpr;
    canvas.style.width = `${size.width}px`;
    canvas.style.height = `${size.height}px`;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, size.width, size.height);

    // Tile footprint in pixels. Derived from the grid's own spacing rather than
    // hardcoded, so the surface stays gapless at any canvas size.
    const w = size.width - PADDING * 2;
    const cols = Math.round(
      (bounds.maxLon - bounds.minLon) /
        Math.max(1e-9, medianStep(surface.lon))
    );
    const tileW = Math.max(1.5, w / Math.max(1, cols));
    const tileH = tileW;

    for (let i = 0; i < surface.lat.length; i++) {
      const { x, y } = project(surface.lat[i], surface.lon[i]);
      ctx.fillStyle = rampColor(values[i], layer);
      ctx.fillRect(x - tileW / 2, y - tileH / 2, tileW + 0.5, tileH + 0.5);
    }

    // Landmarks last, so they sit above the surface.
    ctx.font =
      "500 11px ui-sans-serif, system-ui, -apple-system, Segoe UI, sans-serif";
    for (const mark of landmarks) {
      const { x, y } = project(mark.lat, mark.lon);
      if (x < 0 || y < 0 || x > size.width || y > size.height) continue;
      ctx.fillStyle = "rgba(255,255,255,0.95)";
      ctx.strokeStyle = "rgba(0,0,0,0.55)";
      ctx.lineWidth = 3;
      ctx.beginPath();
      ctx.arc(x, y, 3.5, 0, Math.PI * 2);
      ctx.stroke();
      ctx.fill();
      ctx.strokeText(mark.name, x + 7, y + 4);
      ctx.fillText(mark.name, x + 7, y + 4);
    }

    // The pinned selection, drawn beneath the hover so both stay readable.
    if (selected !== null && selected >= 0 && selected < surface.lat.length) {
      const { x, y } = project(surface.lat[selected], surface.lon[selected]);
      ctx.strokeStyle = "#f97316";
      ctx.lineWidth = 2.5;
      ctx.strokeRect(x - tileW / 2 - 2, y - tileH / 2 - 2, tileW + 4, tileH + 4);
    }

    // Highlight the hovered cell.
    if (hover) {
      const { x, y } = project(surface.lat[hover.index], surface.lon[hover.index]);
      ctx.strokeStyle = "#ffffff";
      ctx.lineWidth = 2;
      ctx.strokeRect(x - tileW / 2 - 1, y - tileH / 2 - 1, tileW + 2, tileH + 2);
    }
  }, [surface, values, layer, size, project, bounds, landmarks, hover, selected]);

  function onMove(event: React.MouseEvent<HTMLCanvasElement>) {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const rect = canvas.getBoundingClientRect();
    const px = event.clientX - rect.left;
    const py = event.clientY - rect.top;

    // Nearest tile by squared pixel distance. Linear over ~8k points is well
    // under a frame, and avoids shipping a spatial index to the client.
    let best = -1;
    let bestDist = Infinity;
    for (let i = 0; i < surface.lat.length; i++) {
      const { x, y } = project(surface.lat[i], surface.lon[i]);
      const d = (x - px) ** 2 + (y - py) ** 2;
      if (d < bestDist) {
        bestDist = d;
        best = i;
      }
    }
    setHover(bestDist < 900 ? { index: best, x: px, y: py } : null);
  }

  const detail = hover ? tileDetail(surface, hover.index) : null;

  return (
    <div className="relative w-full">
      <canvas
        ref={canvasRef}
        onMouseMove={onMove}
        onClick={() => hover && onSelect?.(hover.index)}
        onMouseLeave={() => setHover(null)}
        className="w-full cursor-crosshair rounded-lg bg-neutral-900"
      />

      {hover && detail && (
        <div
          className="pointer-events-none absolute z-10 w-60 rounded-lg border border-white/15 bg-neutral-900/95 p-3 text-xs text-white shadow-xl backdrop-blur"
          style={{
            left: Math.min(hover.x + 14, size.width - 250),
            top: Math.max(8, hover.y - 130),
          }}
        >
          <div className="mb-2 flex items-center justify-between">
            <span
              className="rounded px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wide"
              style={{ backgroundColor: detail.band.color, color: "#111" }}
            >
              {detail.band.name}
            </span>
            <span className="font-mono text-white/60">
              {surface.lat[hover.index].toFixed(4)},{" "}
              {surface.lon[hover.index].toFixed(4)}
            </span>
          </div>

          <Row label="Compound risk" value={fmt(detail.risk, 3)} strong />
          <div className="my-1.5 h-px bg-white/10" />
          <Row label="Temperature" value={`${fmt(detail.temp, 1)} °C`} />
          <Row label="Wet-bulb" value={`${fmt(detail.wetBulb, 1)} °C`} />
          <Row label="Ozone" value={`${fmt(detail.ozone, 0)} µg/m³`} />
          <Row label="PM2.5" value={`${fmt(detail.pm25, 1)} µg/m³`} />
          <div className="my-1.5 h-px bg-white/10" />
          <Row label="from heat" value={fmt(detail.heat, 3)} />
          <Row label="from pollution" value={fmt(detail.pollution, 3)} />
          <Row label="from compounding" value={fmt(detail.interaction, 3)} accent />
          {detail.svi !== null && (
            <>
              <div className="my-1.5 h-px bg-white/10" />
              <Row label="Tract vulnerability" value={fmt(detail.svi, 2)} />
              <Row label="No vehicle" value={`${fmt(detail.noVehicle, 1)}%`} />
            </>
          )}
          <p className="mt-2 leading-snug text-white/60">{detail.band.advice}</p>
        </div>
      )}
    </div>
  );
}

function Row({
  label,
  value,
  strong,
  accent,
}: {
  label: string;
  value: string;
  strong?: boolean;
  accent?: boolean;
}) {
  return (
    <div className="flex items-baseline justify-between gap-3">
      <span className={accent ? "text-amber-300/90" : "text-white/55"}>{label}</span>
      <span
        className={`font-mono tabular-nums ${
          strong ? "text-sm font-semibold" : ""
        } ${accent ? "text-amber-300" : ""}`}
      >
        {value}
      </span>
    </div>
  );
}

function fmt(value: number | null, digits: number): string {
  return value === null || Number.isNaN(value) ? "—" : value.toFixed(digits);
}

function tileDetail(surface: SurfaceHour, i: number) {
  return {
    risk: surface.r[i],
    temp: surface.t[i],
    wetBulb: surface.wb[i],
    ozone: surface.o3[i],
    pm25: surface.pm[i],
    heat: surface.h[i],
    pollution: surface.p[i],
    interaction: surface.x[i],
    svi: surface.svi?.[i] ?? null,
    noVehicle: surface.noveh?.[i] ?? null,
    band: bandFor(surface.r[i]),
  };
}

/** Median spacing between distinct sorted coordinates — the tile pitch. */
function medianStep(values: number[]): number {
  const unique = Array.from(new Set(values.map((v) => Math.round(v * 1e5)))).sort(
    (a, b) => a - b
  );
  if (unique.length < 2) return 1e-3;
  const steps: number[] = [];
  for (let i = 1; i < unique.length; i++) steps.push((unique[i] - unique[i - 1]) / 1e5);
  steps.sort((a, b) => a - b);
  return steps[Math.floor(steps.length / 2)] || 1e-3;
}
