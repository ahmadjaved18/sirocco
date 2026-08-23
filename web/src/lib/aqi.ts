/**
 * US EPA AQI scale — the domain standard.
 *
 * These hues are regulatory, not decorative: people recognise them, so we keep
 * them exactly. Two consequences we handle deliberately:
 *
 *  1. Colour is NEVER the only channel. Every AQI mark ships with its number and
 *     category label, so the scale stays readable for colour-blind users (the
 *     yellow/orange bands are close under deuteranopia).
 *  2. `ink` is a lightened variant of the same hue for TEXT and dark surfaces —
 *     the deep purple/maroon fills fall below 2:1 contrast on a dark background.
 *     Fills use `bg`; anything that must be *read* uses `ink`.
 */
export type AqiBand = {
  max: number;
  label: string;
  short: string;
  bg: string; // fill for marks/badges
  fg: string; // text colour ON the fill
  ink: string; // the hue as legible text on a page surface (light or dark)
  advice: string;
};

export const BANDS: AqiBand[] = [
  {
    max: 50,
    label: "Good",
    short: "Good",
    bg: "#009966",
    fg: "#ffffff",
    ink: "#10b981",
    advice: "Air quality is healthy. Enjoy outdoor activity.",
  },
  {
    max: 100,
    label: "Moderate",
    short: "Moderate",
    bg: "#e6b800",
    fg: "#2b2300",
    ink: "#eab308",
    advice:
      "Acceptable for most. Unusually sensitive people should watch for symptoms.",
  },
  {
    max: 150,
    label: "Unhealthy for Sensitive Groups",
    short: "Sensitive",
    bg: "#ff9933",
    fg: "#3d1d00",
    ink: "#fb923c",
    advice:
      "Sensitive groups — asthma, children, elderly, heart or lung conditions — should limit prolonged outdoor exertion.",
  },
  {
    max: 200,
    label: "Unhealthy",
    short: "Unhealthy",
    bg: "#cc0033",
    fg: "#ffffff",
    ink: "#f43f5e",
    advice:
      "Everyone may feel effects. Avoid prolonged outdoor exertion; wear an N95 outside.",
  },
  {
    max: 300,
    label: "Very Unhealthy",
    short: "Very unhealthy",
    bg: "#660099",
    fg: "#ffffff",
    ink: "#c084fc",
    advice:
      "Health alert. Avoid outdoor activity; keep windows shut and run a purifier.",
  },
  {
    max: Infinity,
    label: "Hazardous",
    short: "Hazardous",
    bg: "#7e0023",
    fg: "#ffffff",
    ink: "#fb7185",
    advice:
      "Emergency conditions. Stay indoors, seal windows, use an air purifier and N95 masks.",
  },
];

export function band(aqi: number): AqiBand {
  return BANDS.find((b) => aqi <= b.max)!;
}

/** True once air is risky for health-sensitive people. */
export function isRisky(aqi: number): boolean {
  return aqi > 100;
}

const TZ = "Asia/Karachi";

export function weekday(iso: string | Date): string {
  return new Intl.DateTimeFormat("en-US", {
    weekday: "short",
    timeZone: TZ,
  }).format(new Date(iso));
}

export function dayLabel(iso: string | Date): string {
  return new Intl.DateTimeFormat("en-US", {
    weekday: "short",
    day: "numeric",
    month: "short",
    timeZone: TZ,
  }).format(new Date(iso));
}

export function timeLabel(iso: string | Date): string {
  return new Intl.DateTimeFormat("en-US", {
    hour: "numeric",
    hour12: true,
    timeZone: TZ,
  }).format(new Date(iso));
}

/** "3 hours ago" / "just now" — for data freshness. */
export function relativeTime(iso: string | Date): string {
  const mins = Math.round((Date.now() - new Date(iso).getTime()) / 60000);
  if (mins < 2) return "just now";
  if (mins < 60) return `${mins} min ago`;
  const hours = Math.round(mins / 60);
  if (hours < 24) return `${hours} hour${hours === 1 ? "" : "s"} ago`;
  const days = Math.round(hours / 24);
  return `${days} day${days === 1 ? "" : "s"} ago`;
}

/** WHO 24-hour guideline levels — context for the pollutant meters (µg/m³). */
export const POLLUTANTS: {
  key: string;
  label: string;
  full: string;
  unit: string;
  guideline: number;
}[] = [
  { key: "pm25", label: "PM2.5", full: "Fine particles", unit: "µg/m³", guideline: 15 },
  { key: "pm10", label: "PM10", full: "Coarse particles", unit: "µg/m³", guideline: 45 },
  { key: "o3", label: "O₃", full: "Ozone", unit: "µg/m³", guideline: 100 },
  { key: "no2", label: "NO₂", full: "Nitrogen dioxide", unit: "µg/m³", guideline: 25 },
  { key: "so2", label: "SO₂", full: "Sulphur dioxide", unit: "µg/m³", guideline: 40 },
  { key: "co", label: "CO", full: "Carbon monoxide", unit: "µg/m³", guideline: 4000 },
];
