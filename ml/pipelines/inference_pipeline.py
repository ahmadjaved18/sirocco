"""Inference pipeline — the live 3-day forecast.

This is the third decoupled pipeline. It reads the *latest* features per city
(the online store), loads the current best model for each horizon from the
registry, predicts AQI at +24h/+48h/+72h, and writes the results to a Supabase
`predictions` table. The web app and alerts read only from that table — they
never touch the model directly.

    python -m ml.pipelines.inference_pipeline
"""
from __future__ import annotations

import sys
from datetime import timedelta

import pandas as pd

from ml.common.aqi import aqi_category
from ml.common.cities import get_city
from ml.storage.feature_store import get_latest_features, refresh_latest_view
from ml.storage.registry import load_active_model
from ml.storage.supabase_store import get_engine
from ml.training.dataset import HORIZONS, build_design_matrix, feature_columns

PREDICTIONS_TABLE = "predictions"


def run_inference() -> pd.DataFrame:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    engine = get_engine()

    # ONLINE features: newest row per city (refresh the view first so it's current).
    refresh_latest_view(engine)
    latest = get_latest_features(engine=engine)
    X = build_design_matrix(latest, feature_columns(latest))

    records: list[dict] = []
    for horizon in HORIZONS:
        model, model_name = load_active_model(horizon, engine)

        # Align columns exactly to what the model saw at fit time (order matters,
        # and a missing city dummy becomes 0). This makes inference bullet-proof.
        names = getattr(model, "feature_names_in_", X.columns)
        predictions = model.predict(X.reindex(columns=names, fill_value=0))

        for i, city_id in enumerate(latest["city_id"]):
            base_time = latest["event_time"].iloc[i]
            aqi = round(float(predictions[i]), 1)
            records.append(
                {
                    "city_id": city_id,
                    "base_time": base_time,
                    "horizon_h": horizon,
                    "forecast_time": base_time + timedelta(hours=horizon),
                    "predicted_aqi": aqi,
                    "category": aqi_category(aqi),
                    "model_name": model_name,
                }
            )

    forecast = (
        pd.DataFrame(records)
        .sort_values(["city_id", "horizon_h"])
        .reset_index(drop=True)
    )

    # Replace = the table always holds the *current* 3-day outlook.
    forecast.to_sql(PREDICTIONS_TABLE, engine, if_exists="replace", index=False)

    _print_forecast(forecast, latest)
    return forecast


def _print_forecast(forecast: pd.DataFrame, latest: pd.DataFrame) -> None:
    print("\n  Sirocco — risk forecast")
    print("  " + "=" * 60)
    for city_id, group in forecast.groupby("city_id"):
        city = get_city(str(city_id))
        now_aqi = int(latest.loc[latest.city_id == city_id, "aqi"].iloc[0])
        print(f"\n  {city.name}   (now: AQI {now_aqi})")
        for r in group.itertuples():
            when = pd.Timestamp(r.forecast_time).tz_convert(city.timezone)
            print(
                f"    +{r.horizon_h:>2}h  {when:%a %d %b %H:%M}   "
                f"AQI {r.predicted_aqi:>5}   {r.category}"
            )
    print("\n  " + "=" * 60)
    print(f"  Wrote {len(forecast)} predictions to Supabase '{PREDICTIONS_TABLE}'.\n")


if __name__ == "__main__":
    run_inference()
