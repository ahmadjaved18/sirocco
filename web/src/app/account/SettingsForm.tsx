"use client";

import { useActionState, useState } from "react";

import { updateProfile, type SaveState } from "./actions";

const PRESETS = [
  { id: "general", label: "General public", threshold: 150 },
  { id: "sensitive", label: "Sensitive to pollution", threshold: 100 },
  { id: "asthma", label: "Asthma / COPD", threshold: 75 },
  { id: "child", label: "Young children", threshold: 75 },
  { id: "elderly", label: "Older adults", threshold: 75 },
];

const EMPTY: SaveState = {};

export default function SettingsForm({
  sensitivity,
  threshold,
  emailAlerts,
}: {
  sensitivity: string;
  threshold: number;
  emailAlerts: boolean;
}) {
  // Controlled, so choosing a preset visibly moves the number — otherwise the
  // presets look inert and it isn't obvious they do anything.
  const [preset, setPreset] = useState(sensitivity);
  const [aqi, setAqi] = useState(String(threshold));
  const [state, formAction, pending] = useActionState(updateProfile, EMPTY);

  return (
    <form action={formAction} className="space-y-4">
      <div className="grid gap-2 sm:grid-cols-2">
        {PRESETS.map((p) => (
          <label
            key={p.id}
            className={`flex cursor-pointer items-center gap-2 rounded-lg border px-3 py-2 text-sm transition ${
              preset === p.id
                ? "border-emerald-500 bg-emerald-500/[0.07]"
                : "border-black/[0.07] dark:border-white/10"
            }`}
          >
            <input
              type="radio"
              name="sensitivity"
              value={p.id}
              checked={preset === p.id}
              onChange={() => {
                setPreset(p.id);
                setAqi(String(p.threshold));
              }}
              className="accent-emerald-600"
            />
            <span>{p.label}</span>
            <span className="ml-auto text-xs text-black/40 dark:text-white/40">
              {p.threshold}
            </span>
          </label>
        ))}
      </div>

      <label className="block">
        <span className="text-xs font-medium text-black/60 dark:text-white/60">
          Alert me above AQI
        </span>
        <input
          type="number"
          name="aqi_threshold"
          min={20}
          max={500}
          value={aqi}
          onChange={(e) => setAqi(e.target.value)}
          className="mt-1 w-32 rounded-lg border border-black/[0.12] bg-white px-3 py-2 text-sm tabular-nums outline-none transition [color-scheme:light] focus:border-emerald-500 dark:border-white/15 dark:bg-white/[0.06] dark:[color-scheme:dark]"
        />
      </label>

      <label className="flex items-center gap-2 text-sm">
        <input
          type="checkbox"
          name="email_alerts"
          defaultChecked={emailAlerts}
          className="accent-emerald-600"
        />
        Email me when a saved city crosses my threshold
      </label>

      <div className="flex items-center gap-3">
        <button
          type="submit"
          disabled={pending}
          className="rounded-lg bg-emerald-600 px-4 py-2 text-sm font-medium text-white transition hover:bg-emerald-700 disabled:opacity-60"
        >
          {pending ? "Saving…" : "Save settings"}
        </button>

        {state.ok && !pending && (
          <span className="text-sm text-emerald-700 dark:text-emerald-400">
            Saved
          </span>
        )}
        {state.error && !pending && (
          <span className="text-sm text-red-600 dark:text-red-400">
            {state.error}
          </span>
        )}
      </div>
    </form>
  );
}
