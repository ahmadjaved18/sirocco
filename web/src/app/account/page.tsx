import Link from "next/link";
import { redirect } from "next/navigation";
import { connection } from "next/server";

import { AqiBadge, Card, SectionTitle } from "@/components/ui";
import { band } from "@/lib/aqi";
import { CITIES, getCurrentAll, getPredictionsAll } from "@/lib/data";
import { getSupabaseServer } from "@/lib/supabase-auth";

import SettingsForm from "./SettingsForm";
import { removeCity, saveCity } from "./actions";
import { signOut } from "../login/actions";

export const metadata = { title: "Your cities — Sirocco" };


export default async function AccountPage() {
  await connection();

  const supabase = await getSupabaseServer();
  const {
    data: { user },
  } = await supabase.auth.getUser();
  if (!user) redirect("/login");

  // RLS scopes both of these to the signed-in user automatically.
  const [{ data: saved }, { data: profile }, current, preds] = await Promise.all([
    supabase.from("saved_locations").select("city_id"),
    supabase.from("health_profiles").select("*").maybeSingle(),
    getCurrentAll(),
    getPredictionsAll(),
  ]);

  const savedIds = (saved ?? []).map((r) => r.city_id as string);
  const threshold = profile?.aqi_threshold ?? 100;
  const sensitivity = profile?.sensitivity ?? "sensitive";
  const emailAlerts = profile?.email_alerts ?? true;
  const unsaved = CITIES.filter((c) => !savedIds.includes(c.id));

  return (
    <main className="mx-auto w-full max-w-4xl px-5 py-10 sm:py-12">
      <header className="mb-8 flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="text-3xl font-bold tracking-tight">Your cities</h1>
          <p className="mt-1 text-sm text-black/55 dark:text-white/55">
            {user.email}
          </p>
        </div>
        <form action={signOut}>
          <button className="rounded-lg border border-black/[0.12] px-3 py-1.5 text-sm transition hover:bg-black/[0.04] dark:border-white/15 dark:hover:bg-white/[0.06]">
            Sign out
          </button>
        </form>
      </header>

      {/* Saved cities */}
      <Card className="mb-6">
        <SectionTitle
          hint={`We'll email you when a forecast for these crosses AQI ${threshold}.`}
        >
          Saved cities
        </SectionTitle>

        {savedIds.length === 0 ? (
          <p className="rounded-xl border border-dashed border-black/15 px-4 py-6 text-center text-sm text-black/50 dark:border-white/15 dark:text-white/50">
            No cities saved yet — add one below to start getting alerts.
          </p>
        ) : (
          <ul className="space-y-2">
            {savedIds.map((id) => {
              const now = current.find((c) => c.city_id === id);
              const peak = Math.max(
                ...preds
                  .filter((p) => p.city_id === id)
                  .map((p) => p.predicted_aqi),
                0,
              );
              const willAlert = peak >= threshold;
              return (
                <li
                  key={id}
                  className="flex items-center justify-between gap-3 rounded-xl border border-black/[0.07] px-4 py-3 dark:border-white/10"
                >
                  <div className="flex items-center gap-3">
                    {now && <AqiBadge aqi={now.aqi} size="sm" />}
                    <div>
                      <Link
                        href={`/city/${id}`}
                        className="text-sm font-medium hover:underline"
                      >
                        {CITIES.find((c) => c.id === id)?.name ?? id}
                      </Link>
                      {peak > 0 && (
                        <p
                          className="text-xs"
                          style={{ color: band(peak).ink }}
                        >
                          peak forecast {Math.round(peak)}
                          {willAlert ? " — you'll be alerted" : ""}
                        </p>
                      )}
                    </div>
                  </div>
                  <form action={removeCity}>
                    <input type="hidden" name="city_id" value={id} />
                    <button className="text-xs text-black/45 transition hover:text-red-600 dark:text-white/45 dark:hover:text-red-400">
                      Remove
                    </button>
                  </form>
                </li>
              );
            })}
          </ul>
        )}

        {unsaved.length > 0 && (
          <form action={saveCity} className="mt-4 flex gap-2">
            <select
              name="city_id"
              className="flex-1 rounded-lg border border-black/[0.12] bg-white px-3 py-2 text-sm outline-none transition [color-scheme:light] focus:border-emerald-500 dark:border-white/15 dark:bg-white/[0.06] dark:[color-scheme:dark]"
            >
              {unsaved.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name}
                </option>
              ))}
            </select>
            <button className="rounded-lg bg-emerald-600 px-4 py-2 text-sm font-medium text-white transition hover:bg-emerald-700">
              Add city
            </button>
          </form>
        )}
      </Card>

      {/* Threshold */}
      <Card>
        <SectionTitle hint="Alerts are sent when a saved city's 3-day forecast crosses this level.">
          Your sensitivity
        </SectionTitle>

        <SettingsForm
          sensitivity={sensitivity}
          threshold={threshold}
          emailAlerts={emailAlerts}
        />
      </Card>
    </main>
  );
}
