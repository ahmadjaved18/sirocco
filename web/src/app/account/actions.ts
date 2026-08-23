"use server";

import { revalidatePath } from "next/cache";

import { getSupabaseServer } from "@/lib/supabase-auth";

/**
 * Every action below uses the user-scoped client, so row-level security decides
 * what may be written. We never pass a user id from the browser — it comes from
 * the verified session, which is what stops one user writing rows for another.
 */

export async function saveCity(formData: FormData) {
  const cityId = String(formData.get("city_id") ?? "");
  if (!cityId) return;

  const supabase = await getSupabaseServer();
  const {
    data: { user },
  } = await supabase.auth.getUser();
  if (!user) return;

  await supabase
    .from("saved_locations")
    .upsert({ user_id: user.id, city_id: cityId }, { onConflict: "user_id,city_id" });

  revalidatePath("/account");
}

export async function removeCity(formData: FormData) {
  const cityId = String(formData.get("city_id") ?? "");
  if (!cityId) return;

  const supabase = await getSupabaseServer();
  const {
    data: { user },
  } = await supabase.auth.getUser();
  if (!user) return;

  await supabase
    .from("saved_locations")
    .delete()
    .eq("user_id", user.id)
    .eq("city_id", cityId);

  revalidatePath("/account");
}

export type SaveState = { ok?: boolean; error?: string };

export async function updateProfile(
  _prev: SaveState,
  formData: FormData,
): Promise<SaveState> {
  const threshold = Number(formData.get("aqi_threshold"));
  const sensitivity = String(formData.get("sensitivity") ?? "sensitive");
  const emailAlerts = formData.get("email_alerts") === "on";

  if (!Number.isFinite(threshold) || threshold < 20 || threshold > 500) {
    return { error: "Choose an AQI threshold between 20 and 500." };
  }

  const supabase = await getSupabaseServer();
  const {
    data: { user },
  } = await supabase.auth.getUser();
  if (!user) return { error: "Your session expired — please sign in again." };

  // Surface the failure rather than silently doing nothing: a save that quietly
  // fails is worse than one that reports an error.
  const { error } = await supabase.from("health_profiles").upsert(
    {
      user_id: user.id,
      aqi_threshold: Math.round(threshold),
      sensitivity,
      email_alerts: emailAlerts,
      updated_at: new Date().toISOString(),
    },
    { onConflict: "user_id" },
  );
  if (error) return { error: error.message };

  revalidatePath("/account");
  return { ok: true };
}
