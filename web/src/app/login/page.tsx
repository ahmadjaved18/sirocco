import { redirect } from "next/navigation";

import { Card } from "@/components/ui";
import { getUser } from "@/lib/supabase-auth";

import LoginForm from "./LoginForm";

export const metadata = { title: "Sign in — Sirocco" };

export default async function LoginPage() {
  // Already signed in? Nothing to do here.
  if (await getUser()) redirect("/account");

  return (
    <main className="mx-auto w-full max-w-md px-5 py-12 sm:py-20">
      <h1 className="text-2xl font-bold tracking-tight">
        Get warned before the air turns bad
      </h1>
      <p className="mt-2 text-sm text-black/60 dark:text-white/60">
        Save the cities you care about, set the AQI level that matters for your
        health, and we&apos;ll email you when a forecast crosses it.
      </p>

      <Card className="mt-6">
        <LoginForm />
      </Card>

      <p className="mt-4 text-xs text-black/45 dark:text-white/45">
        Forecasts stay free and open — an account only adds saved cities and
        personal alerts.
      </p>
    </main>
  );
}
