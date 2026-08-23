import "server-only";

import { supabaseAdmin } from "@/lib/supabase";

// Generated from /cities.json — the single source of truth shared with the ML
// pipelines. Regenerate with `python -m ml.tools.sync_cities`.
export { CITIES, type City } from "@/lib/cities.generated";

import { CITIES as ALL_CITIES } from "@/lib/cities.generated";

/** The cities that lead the home page. */
export const FEATURED_CITIES = ALL_CITIES.filter((c) => c.featured);

export function cityName(id: string): string {
  return ALL_CITIES.find((c) => c.id === id)?.name ?? id;
}

export type Current = {
  city_id: string;
  event_time: string;
  aqi: number;
  pm25: number;
  pm10: number;
  o3: number;
  no2: number;
  so2: number;
  co: number;
  temp_c: number;
  humidity: number;
  wind_speed: number;
  pressure: number;
};

export type Prediction = {
  city_id: string;
  horizon_h: number;
  forecast_time: string;
  predicted_aqi: number;
  category: string;
  model_name: string;
};

export type Driver = {
  city_id: string;
  label: string;
  contribution: number;
  direction: "up" | "down";
};

export type Alert = {
  city_id: string;
  severity: string;
  peak_aqi: number;
  category: string;
  peak_time: string;
  starts_in_h: number;
  affects: string;
  advice: string;
};

export type HistoryPoint = { event_time: string; aqi: number };

export type ModelScore = {
  model_name: string;
  horizon_h: number;
  rmse: number;
  mae: number;
  r2: number;
  trained_at: string;
};

export async function getCurrentAll(): Promise<Current[]> {
  const { data } = await supabaseAdmin
    .from("aqi_features_latest")
    .select(
      "city_id,event_time,aqi,pm25,pm10,o3,no2,so2,co,temp_c,humidity,wind_speed,pressure",
    );
  return (data ?? []) as Current[];
}

export async function getPredictionsAll(): Promise<Prediction[]> {
  const { data } = await supabaseAdmin
    .from("predictions")
    .select("city_id,horizon_h,forecast_time,predicted_aqi,category,model_name")
    .order("horizon_h");
  return (data ?? []) as Prediction[];
}

export async function getAlerts(): Promise<Alert[]> {
  const { data } = await supabaseAdmin
    .from("alerts")
    .select(
      "city_id,severity,peak_aqi,category,peak_time,starts_in_h,affects,advice",
    );
  return (data ?? []) as Alert[];
}

export async function getDrivers(cityId: string): Promise<Driver[]> {
  const { data } = await supabaseAdmin
    .from("forecast_drivers")
    .select("city_id,label,contribution,direction")
    .eq("city_id", cityId);
  // Strongest influence first.
  return ((data ?? []) as Driver[]).sort(
    (a, b) => Math.abs(b.contribution) - Math.abs(a.contribution),
  );
}

/** Hourly AQI for the last `days` days — the history chart. */
export async function getHistory(
  cityId: string,
  days = 7,
): Promise<HistoryPoint[]> {
  const since = new Date(Date.now() - days * 86400_000).toISOString();
  const { data } = await supabaseAdmin
    .from("aqi_features")
    .select("event_time,aqi")
    .eq("city_id", cityId)
    .gte("event_time", since)
    .order("event_time");
  return (data ?? []) as HistoryPoint[];
}

export type ServedModel = {
  horizon_h: number;
  model_name: string;
  rmse: number;
  r2: number;
  updated_at: string;
};

/**
 * The model actually generating forecasts for each horizon.
 *
 * This is deliberately separate from "which model scored best": the training
 * pipeline serves the *smallest* model whose RMSE is within a small tolerance of
 * the best, because the hourly inference job downloads the model every run. So
 * the page can honestly show both — what wins on paper, and what is in
 * production.
 */
export async function getServedModels(): Promise<ServedModel[]> {
  const { data } = await supabaseAdmin
    .from("model_artifacts")
    .select("horizon_h,model_name,rmse,r2,updated_at")
    .order("horizon_h");
  return (data ?? []) as ServedModel[];
}

/** The most recent classical training run — powers the transparency page. */
export async function getModelScores(): Promise<ModelScore[]> {
  const { data } = await supabaseAdmin
    .from("model_registry")
    .select("model_name,horizon_h,rmse,mae,r2,trained_at,run_id")
    .order("trained_at", { ascending: false })
    .limit(200);

  const rows = (data ?? []) as (ModelScore & { run_id: string })[];
  if (rows.length === 0) return [];

  // Keep the newest run that trained the classical models, plus the newest LSTM
  // scores, so the benchmark shows the full statistical -> deep-learning ladder.
  const newestClassical = rows.find((r) => r.model_name !== "lstm")?.run_id;
  const newestLstm = rows.find((r) => r.model_name === "lstm")?.run_id;
  return rows.filter(
    (r) => r.run_id === newestClassical || r.run_id === newestLstm,
  );
}
