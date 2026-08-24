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
          Phoenix block by block, so outdoor workers and people in
          low-shade neighbourhoods can plan{" "}
          <em className="not-italic text-black/80 dark:text-white/80">before</em>{" "}
          conditions turn dangerous.
        </p>
      </header>

      <section className="rounded-xl border border-black/[0.08] p-6 dark:border-white/10">
        <h2 className="text-lg font-semibold">Risk map</h2>
        <p className="mt-2 text-sm text-black/60 dark:text-white/60">
          The compound risk surface renders here once the hourly heat surfaces
          and interpolated pollution fields are generated.
        </p>
      </section>
    </main>
  );
}
