/**
 * Loading and colouring Sirocco's risk surfaces.
 *
 * Surfaces ship as columnar JSON — parallel arrays rather than an array of
 * objects — because at ~8,300 tiles the repeated key names dominate the
 * payload. One hour is ~600 KB columnar against ~1.1 MB as objects.
 */

export type Layer = "compound" | "heat" | "pollution";

export interface SurfaceHour {
  date: string;
  local_hour: number;
  timezone: string;
  n_tiles: number;
  lat: number[];
  lon: number[];
  t: (number | null)[]; // temperature, C
  wb: (number | null)[]; // wet-bulb, C
  o3: (number | null)[]; // ozone, ug/m3
  pm: (number | null)[]; // PM2.5, ug/m3
  h: (number | null)[]; // heat component, 0..1
  p: (number | null)[]; // pollution component, 0..1
  x: (number | null)[]; // interaction component, 0..1
  r: (number | null)[]; // compound risk index, 0..1
  c: (number | null)[]; // pollution confidence, 0..1
  svi?: (number | null)[]; // tract social vulnerability percentile
  noveh?: (number | null)[]; // tract % households without a vehicle
}

export interface HourSummary {
  local_hour: number;
  n_tiles: number;
  temp_mean: number;
  risk_mean: number;
  risk_max: number;
  bands: Record<string, number>;
}

export interface Manifest {
  date: string;
  timezone: string;
  hours: HourSummary[];
}

/** Risk bands, matching ml/analysis/risk_index.py exactly. */
export const RISK_BANDS = [
  { max: 0.2, name: "low", color: "#3b82f6", advice: "Normal precautions." },
  {
    max: 0.4,
    name: "moderate",
    color: "#22c55e",
    advice: "Sensitive groups should limit prolonged exertion.",
  },
  {
    max: 0.6,
    name: "high",
    color: "#eab308",
    advice: "Outdoor workers need scheduled breaks and shade.",
  },
  {
    max: 0.8,
    name: "very high",
    color: "#f97316",
    advice: "Reschedule non-essential outdoor work.",
  },
  {
    max: 1.01,
    name: "extreme",
    color: "#dc2626",
    advice: "Avoid outdoor exertion; check on vulnerable people.",
  },
] as const;

export function bandFor(value: number | null) {
  if (value === null || Number.isNaN(value)) {
    return { name: "unknown", color: "#9ca3af", advice: "No data for this cell." };
  }
  return RISK_BANDS.find((b) => value < b.max) ?? RISK_BANDS[RISK_BANDS.length - 1];
}

/**
 * Colour ramp for a 0..1 value.
 *
 * Deliberately continuous rather than the five discrete bands: banding the map
 * would hide exactly the intra-neighbourhood gradient the product exists to
 * show, since a whole district can sit inside one band while still varying
 * meaningfully across it. The bands remain for the *advice*, where a
 * categorical answer is what a user actually needs.
 */
export function rampColor(
  value: number | null,
  layer: Layer,
  domain?: [number, number]
): string {
  if (value === null || Number.isNaN(value)) return "rgba(120,120,120,0.15)";

  // Stretch the ramp across the data's own range rather than the index's full
  // 0..1. A city-wide risk span of 0.20-0.38 occupies only the bottom third of
  // an absolute scale, which renders every neighbourhood the same colour and
  // hides the intra-city variation the product exists to show.
  //
  // The risk *bands* stay absolute — they drive the advice, where "high" has to
  // mean the same thing everywhere. The ramp is for seeing structure, and the
  // legend prints the range so a stretched scale is never mistaken for a
  // dramatic one.
  let v: number;
  if (domain && domain[1] > domain[0]) {
    v = (value - domain[0]) / (domain[1] - domain[0]);
  } else {
    v = value;
  }
  v = Math.max(0, Math.min(1, v));

  // Perceptually ordered ramps, distinct per layer so a glance at the map tells
  // you which one you are looking at.
  const ramps: Record<Layer, [number, number, number][]> = {
    // heat: deep blue -> amber -> red
    heat: [
      [30, 64, 175],
      [251, 191, 36],
      [220, 38, 38],
    ],
    // pollution: teal -> violet -> magenta, deliberately unlike the heat ramp
    pollution: [
      [13, 148, 136],
      [124, 58, 237],
      [219, 39, 119],
    ],
    // compound: the product's own identity ramp
    compound: [
      [37, 99, 235],
      [234, 179, 8],
      [185, 28, 28],
    ],
  };

  const stops = ramps[layer];
  const scaled = v * (stops.length - 1);
  const i = Math.min(stops.length - 2, Math.floor(scaled));
  const f = scaled - i;
  const [r1, g1, b1] = stops[i];
  const [r2, g2, b2] = stops[i + 1];
  return `rgb(${Math.round(r1 + (r2 - r1) * f)},${Math.round(
    g1 + (g2 - g1) * f
  )},${Math.round(b1 + (b2 - b1) * f)})`;
}

export function layerValues(surface: SurfaceHour, layer: Layer): (number | null)[] {
  if (layer === "heat") return surface.h;
  if (layer === "pollution") return surface.p;
  return surface.r;
}

/** 24-hour clock label in local time, e.g. 14 -> "2 PM". */
export function hourLabel(hour: number): string {
  if (hour === 0) return "12 AM";
  if (hour === 12) return "12 PM";
  return hour < 12 ? `${hour} AM` : `${hour - 12} PM`;
}

export async function loadHour(date: string, hour: number): Promise<SurfaceHour> {
  const stamp = date.replace(/-/g, "");
  const res = await fetch(
    `/surfaces/${stamp}_${String(hour).padStart(2, "0")}.json`
  );
  if (!res.ok) throw new Error(`No surface for ${date} ${hour}:00`);
  return res.json();
}

export async function loadManifest(date: string): Promise<Manifest> {
  const stamp = date.replace(/-/g, "");
  const res = await fetch(`/surfaces/${stamp}_manifest.json`);
  if (!res.ok) throw new Error(`No manifest for ${date}`);
  return res.json();
}

/* ------------------------------------------------------------------ */
/* Shift planning                                                      */
/* ------------------------------------------------------------------ */

export interface ShiftPlan {
  shift_hours: number;
  best_start: number;
  best_end: number;
  best_mean_risk: number | null;
  best_peak_risk: number | null;
  worst_start: number;
  worst_mean_risk: number | null;
  reduction_pct: number | null;
}

export interface Profiles {
  date: string;
  timezone: string;
  n_tiles: number;
  hours: number[];
  lat: number[];
  lon: number[];
  /** Flattened tile-major: tile i occupies [i*24, i*24+24). */
  risk: (number | null)[];
  temp: (number | null)[];
  citywide_hourly: (number | null)[];
  citywide_plans: Record<string, ShiftPlan>;
  plans: Record<
    string,
    {
      best_start: number[];
      best_mean_risk: (number | null)[];
      reduction_pct: (number | null)[];
    }
  >;
}

export const SHIFT_LENGTHS = [4, 6, 8] as const;

/** The 24-hour series for one tile, sliced out of the flattened array. */
export function tileSeries(
  profiles: Profiles,
  index: number,
  field: "risk" | "temp" = "risk"
): (number | null)[] {
  const start = index * 24;
  return profiles[field].slice(start, start + 24);
}

/**
 * Lowest-mean-exposure window, computed client-side so the recommendation
 * updates the instant a different shift length is chosen.
 *
 * Wraps past midnight deliberately: Phoenix's hyperlocal heat signal is
 * nocturnal, so for many cells the genuinely safest window starts in the
 * evening. Refusing to wrap would hide the answer the data supports.
 */
export function bestWindow(
  series: (number | null)[],
  length: number
): { start: number; mean: number; peak: number } | null {
  const doubled = [...series, ...series];
  let best: { start: number; mean: number; peak: number } | null = null;

  for (let start = 0; start < 24; start++) {
    const window = doubled.slice(start, start + length).filter((v): v is number => v !== null);
    if (!window.length) continue;
    const mean = window.reduce((a, b) => a + b, 0) / window.length;
    if (!best || mean < best.mean) {
      best = { start, mean, peak: Math.max(...window) };
    }
  }
  return best;
}

export async function loadProfiles(date: string): Promise<Profiles> {
  const stamp = date.replace(/-/g, "");
  const res = await fetch(`/surfaces/${stamp}_profiles.json`);
  if (!res.ok) throw new Error(`No profiles for ${date}`);
  return res.json();
}


/**
 * Colour-scale domain for a layer: the 2nd to 98th percentile of its values.
 *
 * Percentiles rather than min/max so a couple of outlier tiles cannot flatten
 * the rest of the surface into a single shade.
 */
export function layerDomain(values: (number | null)[]): [number, number] {
  const sorted = values
    .filter((v): v is number => v !== null && !Number.isNaN(v))
    .sort((a, b) => a - b);
  if (sorted.length < 2) return [0, 1];
  const at = (q: number) => sorted[Math.min(sorted.length - 1, Math.floor(q * sorted.length))];
  const low = at(0.02);
  const high = at(0.98);
  // Degenerate range (a genuinely uniform hour) would divide by zero.
  return high - low < 1e-6 ? [low - 0.05, high + 0.05] : [low, high];
}
