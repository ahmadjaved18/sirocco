"use client";

import Link from "next/link";
import { useMemo, useState } from "react";

import { band } from "@/lib/aqi";

export type CityRow = {
  id: string;
  name: string;
  aqi: number | null;
  peak: number | null;
};

/**
 * Browse every city we forecast, with instant search.
 *
 * The home page leads with a few featured cities; this is how a user reaches
 * the rest — including smaller cities most air-quality apps ignore.
 */
export default function CityPicker({ cities }: { cities: CityRow[] }) {
  const [query, setQuery] = useState("");

  const results = useMemo(() => {
    const q = query.trim().toLowerCase();
    const rows = q
      ? cities.filter((c) => c.name.toLowerCase().includes(q))
      : cities;
    // Worst air first — that's what matters most.
    return [...rows].sort((a, b) => (b.aqi ?? -1) - (a.aqi ?? -1));
  }, [cities, query]);

  return (
    <div>
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-sm font-semibold tracking-wide text-black/70 uppercase dark:text-white/70">
            All cities
          </h2>
          <p className="mt-1 text-xs text-black/45 dark:text-white/45">
            {cities.length} cities forecast every hour — search to find yours.
          </p>
        </div>
        <input
          type="search"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="Search a city…"
          aria-label="Search cities"
          className="w-full rounded-lg border border-black/[0.12] bg-white px-3 py-2 text-sm outline-none transition [color-scheme:light] placeholder:text-black/35 focus:border-emerald-500 sm:w-56 dark:border-white/15 dark:bg-white/[0.06] dark:[color-scheme:dark] dark:placeholder:text-white/30"
        />
      </div>

      {results.length === 0 ? (
        <p className="rounded-xl border border-dashed border-black/15 px-4 py-8 text-center text-sm text-black/45 dark:border-white/15 dark:text-white/45">
          No city matches “{query}”. We forecast{" "}
          {cities.map((c) => c.name).join(", ")}.
        </p>
      ) : (
        <ul className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
          {results.map((c) => {
            const b = c.aqi === null ? null : band(c.aqi);
            return (
              <li key={c.id}>
                <Link
                  href={`/city/${c.id}`}
                  className="flex items-center justify-between gap-3 rounded-xl border border-black/[0.07] bg-white px-4 py-3 transition hover:border-black/20 dark:border-white/10 dark:bg-white/[0.03] dark:hover:border-white/25"
                >
                  <span className="min-w-0">
                    <span className="block truncate text-sm font-medium">
                      {c.name}
                    </span>
                    {b && (
                      <span
                        className="block truncate text-xs"
                        style={{ color: b.ink }}
                      >
                        {b.short}
                      </span>
                    )}
                  </span>
                  {c.aqi !== null && b ? (
                    <span
                      className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full text-sm font-bold tabular-nums"
                      style={{ backgroundColor: b.bg, color: b.fg }}
                    >
                      {Math.round(c.aqi)}
                    </span>
                  ) : (
                    <span className="text-xs text-black/35 dark:text-white/35">
                      no data
                    </span>
                  )}
                </Link>
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}
