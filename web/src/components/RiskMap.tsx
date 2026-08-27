"use client";

import { useEffect, useMemo, useRef, useState } from "react";

import {
  type Layer,
  type SurfaceHour,
  bandFor,
  layerDomain,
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
  onDomain?: (domain: [number, number]) => void;
}

interface Hover {
  index: number;
  x: number;
  y: number;
}

const PADDING = 8;

// Height budget for the surface. Tall enough to read a 100 m grid, short enough
// to sit alongside the controls without scrolling.
const MAX_HEIGHT = 560;
const MIN_HEIGHT = 320;

// Tooltip footprint, used to keep the panel inside the canvas.
const TOOLTIP_WIDTH = 240;
const TOOLTIP_HEIGHT = 300;

export default function RiskMap({
  surface,
  layer,
  landmarks = [],
  onSelect,
  selected = null,
  onDomain,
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
  const domain = useMemo(() => layerDomain(values), [values]);

  useEffect(() => {
    onDomain?.(domain);
  }, [domain, onDomain]);

  // Keep the canvas matched to its container, and to the device pixel ratio so
  // tiles stay crisp on retina displays instead of blurring.
  //
  // Height is capped as well as derived. The AOI is ~10 km tall by ~8.3 km wide
  // — longitude degrees shorten at 33°N — so a faithful aspect ratio on a full-
  // width container produces a canvas about 1,370 px tall. Geometrically right,
  // useless to look at. Fitting to the height budget instead and letting the
  // width follow keeps the whole surface in one view without distorting it.
  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas?.parentElement) return;
    const observer = new ResizeObserver(([entry]) => {
      const available = entry.contentRect.width;
      const aspect =
        (bounds.maxLat - bounds.minLat) /
        ((bounds.maxLon - bounds.minLon) *
          Math.cos((((bounds.maxLat + bounds.minLat) / 2) * Math.PI) / 180));

      const width = Math.min(available, MAX_HEIGHT / aspect);
      setSize({ width, height: Math.max(MIN_HEIGHT, width * aspect) });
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

    // Tile footprint in pixels, derived from the tile *count* and the AOI's
    // aspect ratio.
    //
    // An earlier version measured the spacing between sorted unique
    // coordinates. That fails badly here: FortyGuard's tiles are not a clean
    // lattice — 8,287 tiles carry 7,807 distinct latitudes — so the smallest
    // gap between neighbouring values is the JSON rounding precision (1e-5°),
    // not the tile pitch. It computed ~9,000 columns instead of ~83 and clamped
    // every tile to the 1.5 px floor, drawing the surface as sparse dots.
    //
    // Counting is robust to that irregularity: n tiles spread over a box of
    // known shape gives the grid dimensions directly, whatever the individual
    // centroids do.
    const w = size.width - PADDING * 2;
    const h = size.height - PADDING * 2;

    const midLatRad = (((bounds.maxLat + bounds.minLat) / 2) * Math.PI) / 180;
    const lonMeters = (bounds.maxLon - bounds.minLon) * Math.cos(midLatRad);
    const latMeters = bounds.maxLat - bounds.minLat;
    const aspect = latMeters > 0 ? lonMeters / latMeters : 1;

    const count = surface.lat.length;
    const cols = Math.max(1, Math.round(Math.sqrt(count * aspect)));
    const rows = Math.max(1, Math.round(count / cols));

    // The +1 overdraw closes the hairline seams that appear when tile centres
    // do not land on exact pixel boundaries.
    const tileW = w / cols + 1;
    const tileH = h / rows + 1;

    for (let i = 0; i < count; i++) {
      const { x, y } = project(surface.lat[i], surface.lon[i]);
      ctx.fillStyle = rampColor(values[i], layer, domain);
      ctx.fillRect(x - tileW / 2, y - tileH / 2, tileW, tileH);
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

    // Outlines are drawn a little larger than a tile so they read at this size.
    const markW = Math.max(tileW, 6);
    const markH = Math.max(tileH, 6);

    // The pinned selection, drawn beneath the hover so both stay readable.
    if (selected !== null && selected >= 0 && selected < surface.lat.length) {
      const { x, y } = project(surface.lat[selected], surface.lon[selected]);
      ctx.strokeStyle = "#f97316";
      ctx.lineWidth = 2.5;
      ctx.strokeRect(x - markW / 2 - 2, y - markH / 2 - 2, markW + 4, markH + 4);
    }

    // Highlight the hovered cell.
    if (hover) {
      const { x, y } = project(surface.lat[hover.index], surface.lon[hover.index]);
      ctx.strokeStyle = "#ffffff";
      ctx.lineWidth = 2;
      ctx.strokeRect(x - markW / 2 - 1, y - markH / 2 - 1, markW + 2, markH + 2);
    }
  }, [surface, values, domain, layer, size, project, bounds, landmarks, hover, selected]);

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
    // Two nested wrappers on purpose. The outer one centres; the inner one is
    // exactly the canvas's width and is the positioning context for the
    // tooltip. Anchoring the tooltip to a full-width parent while the canvas
    // sits centred inside it offsets every reading by the leftover margin, so
    // the panel drifts away from the cursor it is describing.
    <div className="flex w-full justify-center">
      <div className="relative" style={{ width: size.width }}>
        <canvas
          ref={canvasRef}
          onMouseMove={onMove}
          onClick={() => hover && onSelect?.(hover.index)}
          onMouseLeave={() => setHover(null)}
          style={{ width: size.width, height: size.height }}
          className="block cursor-crosshair rounded-lg bg-neutral-900"
        />

      {hover && detail && (
          <div
            className="pointer-events-none absolute z-10 w-60 rounded-lg border border-white/15 bg-neutral-900/95 p-3 text-xs text-white shadow-xl backdrop-blur"
            style={{
              // Flip to the cursor's left near the right edge rather than
              // clamping, which would park the panel over the map.
              left:
                hover.x + 14 + TOOLTIP_WIDTH > size.width
                  ? Math.max(4, hover.x - TOOLTIP_WIDTH - 14)
                  : hover.x + 14,
              top: Math.min(
                Math.max(4, hover.y - TOOLTIP_HEIGHT / 2),
                Math.max(4, size.height - TOOLTIP_HEIGHT)
              ),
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

