"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import RiskMap from "@/components/RiskMap";
import ShiftPlanner from "@/components/ShiftPlanner";
import {
  type Layer,
  type Manifest,
  type SurfaceHour,
  RISK_BANDS,
  hourLabel,
  loadHour,
  loadManifest,
} from "@/lib/surface";

const DEMO_DATE = "2025-08-22";

/**
 * Landmarks for orientation. Without a basemap the surface is an abstract
 * rectangle, and "which streets" is the whole point of a hyperlocal product —
 * a few fixed references let a viewer place what they are looking at.
 */
const LANDMARKS = [
  { name: "Downtown", lat: 33.4484, lon: -112.074 },
  { name: "Encanto Park", lat: 33.4767, lon: -112.0916 },
  { name: "Sky Harbor", lat: 33.4353, lon: -112.0078 },
  { name: "South Mountain", lat: 33.4059, lon: -112.0637 },
];

const LAYERS: { id: Layer; label: string; blurb: string }[] = [
  { id: "heat", label: "Heat only", blurb: "What a heat app shows you." },
  { id: "pollution", label: "Pollution only", blurb: "What an air-quality app shows you." },
  { id: "compound", label: "Compound", blurb: "What neither can: both at once." },
];

export default function RiskExplorer() {
  const [manifest, setManifest] = useState<Manifest | null>(null);
  const [hour, setHour] = useState(2); // 02:00 local — peak hyperlocal spread
  const [layer, setLayer] = useState<Layer>("compound");
  const [surface, setSurface] = useState<SurfaceHour | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [playing, setPlaying] = useState(false);
  const [selectedTile, setSelectedTile] = useState<number | null>(null);
  const [domain, setDomain] = useState<[number, number] | null>(null);

  // Hours already fetched. The scrubber is meant to feel instant, and refetching
  // ~600 KB on every drag would make it anything but.
  const cache = useRef<Map<number, SurfaceHour>>(new Map());

  useEffect(() => {
    loadManifest(DEMO_DATE).then(setManifest).catch((e) => setError(String(e)));
  }, []);

  const fetchHour = useCallback(async (h: number) => {
    const cached = cache.current.get(h);
    if (cached) {
      setSurface(cached);
      return;
    }
    try {
      const data = await loadHour(DEMO_DATE, h);
      cache.current.set(h, data);
      setSurface(data);
    } catch (e) {
      setError(String(e));
    }
  }, []);

  useEffect(() => {
    fetchHour(hour);
  }, [hour, fetchHour]);

  // Warm the neighbouring hours so dragging the scrubber does not stutter.
  useEffect(() => {
    for (const h of [hour + 1, hour - 1]) {
      const wrapped = (h + 24) % 24;
      if (!cache.current.has(wrapped)) {
        loadHour(DEMO_DATE, wrapped)
          .then((d) => cache.current.set(wrapped, d))
          .catch(() => undefined);
      }
    }
  }, [hour]);

  useEffect(() => {
    if (!playing) return;
    const id = setInterval(() => setHour((h) => (h + 1) % 24), 900);
    return () => clearInterval(id);
  }, [playing]);

  const summary = useMemo(
    () => manifest?.hours.find((h) => h.local_hour === hour),
    [manifest, hour]
  );

  const stats = useMemo(() => {
    if (!surface) return null;
    const risk = surface.r.filter((v): v is number => v !== null);
    const temp = surface.t.filter((v): v is number => v !== null);
    const inter = surface.x.filter((v): v is number => v !== null);
    if (!risk.length) return null;
    // Reduced rather than spread — see the note in RiskMap's bounds.
    const range = (xs: number[]) =>
      xs.reduce(
        (acc, v) => [Math.min(acc[0], v), Math.max(acc[1], v)] as [number, number],
        [Infinity, -Infinity] as [number, number]
      );
    const [riskMin, riskMax] = range(risk);
    const [tempMin, tempMax] = range(temp);
    return {
      riskMin,
      riskMax,
      tempMin,
      tempMax,
      interMean: inter.reduce((a, b) => a + b, 0) / inter.length,
      tiles: risk.length,
    };
  }, [surface]);

  if (error) {
    return (
      <div className="rounded-lg border border-red-500/30 bg-red-500/5 p-4 text-sm">
        <p className="font-medium">Could not load the risk surface.</p>
        <p className="mt-1 text-black/60 dark:text-white/60">{error}</p>
      </div>
    );
  }

  return (
    <div className="space-y-4">
      {/* Layer toggle — the comparison the product exists to make */}
      <div className="grid gap-2 sm:grid-cols-3">
        {LAYERS.map((option) => {
          const active = layer === option.id;
          return (
            <button
              key={option.id}
              onClick={() => setLayer(option.id)}
              className={`rounded-lg border p-3 text-left transition ${
                active
                  ? "border-orange-500 bg-orange-500/10"
                  : "border-black/10 hover:border-black/25 dark:border-white/15 dark:hover:border-white/30"
              }`}
            >
              <div className="text-sm font-semibold">{option.label}</div>
              <div className="mt-0.5 text-xs text-black/55 dark:text-white/55">
                {option.blurb}
              </div>
            </button>
          );
        })}
      </div>

      <div className="overflow-hidden rounded-xl border border-black/10 dark:border-white/10">
        {surface ? (
          <RiskMap
            surface={surface}
            layer={layer}
            landmarks={LANDMARKS}
            selected={selectedTile}
            onSelect={setSelectedTile}
            onDomain={setDomain}
          />
        ) : (
          <div className="flex h-[420px] items-center justify-center text-sm text-black/50 dark:text-white/50">
            Loading surface…
          </div>
        )}

        {/* Time scrubber */}
        <div className="border-t border-black/10 p-4 dark:border-white/10">
          <div className="flex items-center gap-3">
            <button
              onClick={() => setPlaying((p) => !p)}
              className="rounded-md border border-black/15 px-3 py-1.5 text-sm font-medium hover:bg-black/5 dark:border-white/20 dark:hover:bg-white/10"
            >
              {playing ? "Pause" : "Play 24h"}
            </button>
            <input
              type="range"
              min={0}
              max={23}
              value={hour}
              onChange={(e) => {
                setPlaying(false);
                setHour(Number(e.target.value));
              }}
              className="h-1.5 flex-1 cursor-pointer appearance-none rounded-full bg-black/15 accent-orange-500 dark:bg-white/20"
            />
            <div className="w-24 text-right font-mono text-sm tabular-nums">
              {hourLabel(hour)}
            </div>
          </div>

          {stats && summary && (
            <div className="mt-3 grid grid-cols-2 gap-x-6 gap-y-1 text-xs sm:grid-cols-4">
              <Stat label="Tiles" value={stats.tiles.toLocaleString()} />
              <Stat
                label="Temperature"
                value={`${stats.tempMin.toFixed(1)}–${stats.tempMax.toFixed(1)} °C`}
              />
              <Stat
                label="Risk range"
                value={`${stats.riskMin.toFixed(2)}–${stats.riskMax.toFixed(2)}`}
              />
              <Stat
                label="From compounding"
                value={stats.interMean.toFixed(3)}
                accent
              />
            </div>
          )}
        </div>
      </div>

      {/* Legend */}
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2 text-xs">
        <span className="text-black/50 dark:text-white/50">Risk band:</span>
        {RISK_BANDS.map((band) => (
          <span key={band.name} className="flex items-center gap-1.5">
            <span
              className="inline-block h-2.5 w-2.5 rounded-sm"
              style={{ backgroundColor: band.color }}
            />
            {band.name}
          </span>
        ))}
        {domain && (
          <span className="rounded bg-black/[0.04] px-2 py-0.5 font-mono text-[11px] dark:bg-white/[0.06]">
            colour scale {domain[0].toFixed(3)} – {domain[1].toFixed(3)}
          </span>
        )}
        <span className="ml-auto text-black/45 dark:text-white/45">
          Hover for a cell&rsquo;s decomposition · click to plan a shift there
        </span>
      </div>

      <ShiftPlanner
        date={DEMO_DATE}
        selectedTile={selectedTile}
        onClearSelection={() => setSelectedTile(null)}
      />
    </div>
  );
}

function Stat({
  label,
  value,
  accent,
}: {
  label: string;
  value: string;
  accent?: boolean;
}) {
  return (
    <div>
      <div className="text-black/45 dark:text-white/45">{label}</div>
      <div
        className={`font-mono tabular-nums ${
          accent ? "text-amber-600 dark:text-amber-400" : ""
        }`}
      >
        {value}
      </div>
    </div>
  );
}
