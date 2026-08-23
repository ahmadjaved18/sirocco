import { POLLUTANTS } from "@/lib/aqi";
import type { Current } from "@/lib/data";

/**
 * Pollutant levels against WHO guidelines.
 *
 * Each row is a meter: the fill is severity-coloured (how far past the guideline
 * this pollutant is), the track is a lighter step of the same ramp. The ratio is
 * printed as text too, so severity never rests on colour alone.
 */
export default function PollutantMeters({ current }: { current: Current }) {
  return (
    <div className="grid gap-x-8 gap-y-4 sm:grid-cols-2">
      {POLLUTANTS.map((p) => {
        const value = Number(current[p.key as keyof Current] ?? 0);
        const ratio = value / p.guideline;
        // Cap the drawn bar at 2x the guideline so one extreme value doesn't
        // flatten the others; the numeric ratio still tells the true story.
        const pct = Math.min(ratio / 2, 1) * 100;
        const severity =
          ratio <= 1 ? "#009966" : ratio <= 2 ? "#e6b800" : ratio <= 4 ? "#ff9933" : "#cc0033";

        return (
          <div key={p.key}>
            <div className="flex items-baseline justify-between gap-2">
              <span className="text-sm font-medium">
                {p.label}
                <span className="ml-2 text-xs font-normal text-black/40 dark:text-white/40">
                  {p.full}
                </span>
              </span>
              <span className="text-sm tabular-nums">
                {value >= 100 ? Math.round(value) : value.toFixed(1)}
                <span className="ml-1 text-xs text-black/40 dark:text-white/40">
                  {p.unit}
                </span>
              </span>
            </div>
            <div className="mt-1.5 h-1.5 w-full overflow-hidden rounded-full bg-black/[0.07] dark:bg-white/10">
              <div
                className="h-full rounded-full"
                style={{ width: `${Math.max(pct, 2)}%`, backgroundColor: severity }}
              />
            </div>
            <p className="mt-1 text-[11px] text-black/40 dark:text-white/40">
              {ratio <= 1
                ? "within WHO guideline"
                : `${ratio.toFixed(1)}× the WHO guideline (${p.guideline})`}
            </p>
          </div>
        );
      })}
    </div>
  );
}
