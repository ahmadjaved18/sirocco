import { connection } from "next/server";

import { Card, SectionTitle } from "@/components/ui";
import { getModelScores, getServedModels } from "@/lib/data";

const HORIZONS = [24, 48, 72];

const MODEL_INFO: Record<string, { name: string; kind: string; note: string }> =
  {
    persistence: {
      name: "Persistence",
      kind: "Baseline",
      note: "Assumes the air stays exactly as it is now. Every real model must beat this.",
    },
    ridge: {
      name: "Ridge Regression",
      kind: "Statistical",
      note: "Regularised linear model over 66 inputs — 54 engineered features plus a one-hot for each city.",
    },
    random_forest: {
      name: "Random Forest",
      kind: "Ensemble",
      note: "120 depth-limited trees capturing non-linear interactions.",
    },
    lstm: {
      name: "LSTM",
      kind: "Deep learning",
      note: "TensorFlow recurrent network reading the last 24 hours as a sequence.",
    },
  };

export default async function ModelsPage() {
  await connection();
  const [scores, served] = await Promise.all([
    getModelScores(),
    getServedModels(),
  ]);

  const trainedAt = scores[0]?.trained_at;
  const servedFor = (h: number) =>
    served.find((s) => s.horizon_h === h)?.model_name;

  return (
    <main className="mx-auto w-full max-w-6xl px-5 py-10 sm:py-12">
      <header className="mb-8">
        <h1 className="text-3xl font-bold tracking-tight sm:text-4xl">
          How good is the forecast?
        </h1>
        <p className="mt-3 max-w-2xl text-black/60 dark:text-white/60">
          Every model is scored on the same held-out test period. These are the
          real numbers — including where the forecast is weakest.
        </p>
        <p className="mt-3 max-w-2xl text-sm text-black/55 dark:text-white/55">
          The <strong className="font-medium">persistence baseline</strong>,{" "}
          <strong className="font-medium">Ridge</strong> and{" "}
          <strong className="font-medium">Random Forest</strong> are retrained
          and re-scored <strong className="font-medium">daily</strong>; the{" "}
          <strong className="font-medium">LSTM</strong> is a deep-learning
          benchmark re-scored <strong className="font-medium">weekly</strong>.
          Both jobs run on GitHub Actions.
        </p>
      </header>

      {scores.length === 0 ? (
        <Card>
          <p className="text-sm text-black/50 dark:text-white/50">
            No training runs recorded yet.
          </p>
        </Card>
      ) : (
        <>
          <div className="grid gap-6 lg:grid-cols-3">
            {HORIZONS.map((h) => {
              const rows = scores
                .filter((s) => s.horizon_h === h)
                .sort((a, b) => a.rmse - b.rmse);
              if (rows.length === 0) return null;
              const winner = rows[0];
              const baseline = rows.find((r) => r.model_name === "persistence");
              const servingName = servedFor(h);
              // The model in production, which is not always the top scorer.
              const serving =
                rows.find((r) => r.model_name === servingName) ?? winner;
              const lift = baseline
                ? ((baseline.rmse - serving.rmse) / baseline.rmse) * 100
                : null;

              return (
                <Card key={h}>
                  <SectionTitle
                    hint={`Predicting ${h / 24} day${h > 24 ? "s" : ""} ahead`}
                  >
                    +{h} hours
                  </SectionTitle>

                  <div className="mb-4">
                    <p className="text-3xl font-bold tabular-nums">
                      {(serving.r2 * 100).toFixed(0)}
                      <span className="text-lg font-medium text-black/40 dark:text-white/40">
                        % R²
                      </span>
                    </p>
                    <p className="mt-1 text-sm">
                      In production:{" "}
                      <span className="font-medium">
                        {MODEL_INFO[serving.model_name]?.name ??
                          serving.model_name}
                      </span>
                    </p>
                    {lift !== null && (
                      <p className="mt-0.5 text-xs text-emerald-700 dark:text-emerald-400">
                        {lift.toFixed(0)}% lower error than the naive baseline
                      </p>
                    )}
                  </div>

                  <table className="w-full text-sm">
                    <thead>
                      <tr className="border-b border-black/[0.07] text-left text-xs text-black/45 dark:border-white/10 dark:text-white/45">
                        <th className="pb-2 font-medium">Model</th>
                        <th className="pb-2 text-right font-medium">RMSE</th>
                        <th className="pb-2 text-right font-medium">MAE</th>
                        <th className="pb-2 text-right font-medium">R²</th>
                      </tr>
                    </thead>
                    <tbody>
                      {rows.map((r) => (
                        <tr
                          key={r.model_name}
                          className="border-b border-black/[0.04] last:border-0 dark:border-white/[0.06]"
                        >
                          <td className="py-2">
                            {MODEL_INFO[r.model_name]?.name ?? r.model_name}
                            {r.model_name === serving.model_name && (
                              <span className="ml-1.5 rounded bg-emerald-600/10 px-1.5 py-0.5 text-[10px] font-medium text-emerald-700 dark:text-emerald-400">
                                serving
                              </span>
                            )}
                            {r.model_name === winner.model_name &&
                              r.model_name !== serving.model_name && (
                                <span className="ml-1.5 text-[10px] text-black/45 dark:text-white/45">
                                  best score
                                </span>
                              )}
                          </td>
                          <td className="py-2 text-right tabular-nums">
                            {r.rmse.toFixed(1)}
                          </td>
                          <td className="py-2 text-right tabular-nums">
                            {r.mae.toFixed(1)}
                          </td>
                          <td className="py-2 text-right tabular-nums">
                            {r.r2.toFixed(2)}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </Card>
              );
            })}
          </div>

          <Card className="mt-6">
            <SectionTitle>The models</SectionTitle>
            <div className="grid gap-4 sm:grid-cols-2">
              {Object.entries(MODEL_INFO).map(([key, m]) => (
                <div key={key}>
                  <p className="text-sm font-medium">
                    {m.name}
                    <span className="ml-2 rounded-md bg-black/[0.06] px-1.5 py-0.5 text-[10px] font-normal text-black/55 dark:bg-white/10 dark:text-white/55">
                      {m.kind}
                    </span>
                  </p>
                  <p className="mt-1 text-sm text-black/55 dark:text-white/55">
                    {m.note}
                  </p>
                </div>
              ))}
            </div>
          </Card>

          <Card className="mt-6">
            <SectionTitle>Reading these numbers honestly</SectionTitle>
            <ul className="space-y-2 text-sm text-black/65 dark:text-white/65">
              <li>
                <strong className="font-medium">RMSE / MAE</strong> are average
                errors in AQI points — lower is better. <strong className="font-medium">R²</strong>{" "}
                is the share of variation the model explains — higher is better.
              </li>
              <li>
                <strong className="font-medium">
                  The model marked &ldquo;serving&rdquo; is not always the one
                  with the lowest RMSE.
                </strong>{" "}
                The forecasting job downloads the active model every hour, so
                model size is a running cost: a Random Forest is roughly 25 MB
                against 3 KB for Ridge, for a difference of about 0.01 R². The
                training pipeline therefore serves the smallest model whose RMSE
                is within 2% of the best, and records every model&apos;s true
                score either way.
              </li>
              <li>
                Accuracy <strong className="font-medium">drops with distance</strong>.
                Predicting tomorrow is much easier than predicting three days
                out, and the numbers show exactly that.
              </li>
              <li>
                Models are tested on a{" "}
                <strong className="font-medium">later time period</strong> than
                they were trained on — never a random split — so the score
                reflects genuinely forecasting the unknown future.
              </li>
              <li>
                The LSTM is evaluated on strided sequences rather than every row,
                so its comparison with the others is close but not identical.
              </li>
            </ul>
            {trainedAt && (
              <p className="mt-4 text-xs text-black/40 dark:text-white/40">
                Last trained {new Date(trainedAt).toUTCString()}.
              </p>
            )}
          </Card>
        </>
      )}
    </main>
  );
}
