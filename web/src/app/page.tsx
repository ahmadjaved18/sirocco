import RiskExplorer from "@/components/RiskExplorer";
import TodayForecast from "@/components/TodayForecast";

export default function Home() {
  return (
    <main className="mx-auto w-full max-w-6xl px-5 py-10 sm:py-14">
      <header className="mb-8">
        <h1 className="text-3xl font-bold tracking-tight sm:text-5xl">
          Heat and dirty air are
          <br className="hidden sm:block" /> one risk, not two
        </h1>
        <p className="mt-3 max-w-2xl text-base text-black/60 dark:text-white/60">
          Sirocco forecasts compound heat and air-quality health risk across
          Phoenix at 100&nbsp;m resolution, so outdoor workers and people in
          low-shade neighbourhoods can plan{" "}
          <em className="not-italic text-black/80 dark:text-white/80">before</em>{" "}
          conditions turn dangerous.
        </p>
      </header>

      {/* Forward-looking view leads: this is the product, not the retrospective. */}
      <section className="mb-10">
        <TodayForecast />
      </section>

      <section className="mb-10">
        <div className="mb-3 flex flex-wrap items-baseline justify-between gap-2">
          <h2 className="text-lg font-semibold">
            22 August 2025 — validated against measured ground truth
          </h2>
          <p className="text-sm text-black/55 dark:text-white/55">
            100&nbsp;m tiles against EPA-measured pollution. Metro ozone averaged
            103&nbsp;µg/m³ that day, above the WHO guideline for every hour, in
            41&nbsp;°C heat.
          </p>
        </div>
        <RiskExplorer />
      </section>

      <section className="grid gap-6 sm:grid-cols-3">
        <Finding
          headline="0.77 µg/m³ per °C"
          label="Heat manufactures ozone"
          body="Fitted on 45,908 daylight hours across 24 EPA monitors, controlling for hour, weekend, season and seasonal irradiance. Uncontrolled the slope reads 2.20 — most of that is confounding, and saying so matters."
        />
        <Finding
          headline="5.9× more often"
          label="They arrive together"
          body="Above 40 °C — NWS Heat Advisory territory for Phoenix — ozone breaches the WHO guideline nearly six times more often than chance. Median across 19 monitors with enough joint hours to be worth quoting."
        />
        <Finding
          headline="r = +0.43, p = 0.04"
          label="Who it reaches"
          body="Neighbourhoods with fewer cars are hotter at night. The composite vulnerability index predicts nothing (p = 0.38); the specific mechanism does. Targeting relief by summary score would miss them."
        />
      </section>

      <section className="mt-10 rounded-xl border border-black/10 p-5 text-sm dark:border-white/10">
        <h3 className="font-semibold">What this is honest about</h3>
        <ul className="mt-2 space-y-1.5 text-black/60 dark:text-white/60">
          <li>
            <strong className="font-medium text-black/80 dark:text-white/80">
              Temperature is hyperlocal; pollution is not.
            </strong>{" "}
            FortyGuard resolves heat to 100&nbsp;m tiles. Pollution comes from
            ~20 EPA monitors, spread by inverse-distance weighting — so the air
            field is smooth between stations. Every cell carries a confidence
            value rather than pretending it was measured.
          </li>
          <li>
            <strong className="font-medium text-black/80 dark:text-white/80">
              The interaction coefficient is cited, not fitted.
            </strong>{" "}
            We hold no health outcomes, so the superadditive heat–pollution
            mortality effect comes from published epidemiology and is applied
            with a sensitivity range. The atmospheric coupling above{" "}
            <em>is</em> fitted, from Phoenix data.
          </li>
          <li>
            <strong className="font-medium text-black/80 dark:text-white/80">
              Hyperlocal heat variation is nocturnal.
            </strong>{" "}
            Spread across the surface is ~0.6&nbsp;°C at midday and up to
            2.8&nbsp;°C after midnight. Overnight heat is what removes the body&rsquo;s
            recovery window — so the hours that matter most are the ones a
            daytime map would miss.
          </li>
        </ul>
      </section>
    </main>
  );
}

function Finding({
  headline,
  label,
  body,
}: {
  headline: string;
  label: string;
  body: string;
}) {
  return (
    <div className="rounded-xl border border-black/10 p-5 dark:border-white/10">
      <div className="text-2xl font-bold tracking-tight text-orange-600 dark:text-orange-400">
        {headline}
      </div>
      <div className="mt-1 text-sm font-semibold">{label}</div>
      <p className="mt-2 text-sm leading-relaxed text-black/60 dark:text-white/60">
        {body}
      </p>
    </div>
  );
}
