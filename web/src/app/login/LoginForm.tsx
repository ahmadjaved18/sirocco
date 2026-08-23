"use client";

import { useActionState, useState } from "react";

import { signIn, signUp, type AuthState } from "./actions";

const EMPTY: AuthState = {};

export default function LoginForm() {
  const [mode, setMode] = useState<"in" | "up">("in");
  const action = mode === "in" ? signIn : signUp;
  const [state, formAction, pending] = useActionState(action, EMPTY);

  return (
    <div>
      <div className="mb-5 flex gap-1 rounded-lg bg-black/[0.05] p-1 dark:bg-white/[0.06]">
        {(["in", "up"] as const).map((m) => (
          <button
            key={m}
            type="button"
            onClick={() => setMode(m)}
            className={`flex-1 rounded-md px-3 py-1.5 text-sm font-medium transition ${
              mode === m
                ? "bg-white shadow-sm dark:bg-white/10"
                : "text-black/55 dark:text-white/55"
            }`}
          >
            {m === "in" ? "Sign in" : "Create account"}
          </button>
        ))}
      </div>

      <form action={formAction} className="space-y-3">
        <label className="block">
          <span className="text-xs font-medium text-black/60 dark:text-white/60">
            Email
          </span>
          <input
            name="email"
            type="email"
            required
            autoComplete="email"
            className="mt-1 w-full rounded-lg border border-black/[0.12] bg-white px-3 py-2 text-sm outline-none transition [color-scheme:light] focus:border-emerald-500 dark:border-white/15 dark:bg-white/[0.06] dark:[color-scheme:dark]"
          />
        </label>

        <label className="block">
          <span className="text-xs font-medium text-black/60 dark:text-white/60">
            Password
          </span>
          <input
            name="password"
            type="password"
            required
            minLength={8}
            autoComplete={mode === "in" ? "current-password" : "new-password"}
            className="mt-1 w-full rounded-lg border border-black/[0.12] bg-white px-3 py-2 text-sm outline-none transition [color-scheme:light] focus:border-emerald-500 dark:border-white/15 dark:bg-white/[0.06] dark:[color-scheme:dark]"
          />
        </label>

        {state.error && (
          <p className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700 dark:bg-red-950/40 dark:text-red-300">
            {state.error}
          </p>
        )}
        {state.message && (
          <p className="rounded-lg bg-emerald-50 px-3 py-2 text-sm text-emerald-800 dark:bg-emerald-950/40 dark:text-emerald-300">
            {state.message}
          </p>
        )}

        <button
          type="submit"
          disabled={pending}
          className="w-full rounded-lg bg-emerald-600 px-3 py-2.5 text-sm font-medium text-white transition hover:bg-emerald-700 disabled:opacity-60"
        >
          {pending
            ? "Working…"
            : mode === "in"
              ? "Sign in"
              : "Create account"}
        </button>
      </form>
    </div>
  );
}
