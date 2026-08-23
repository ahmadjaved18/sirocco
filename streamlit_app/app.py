"""Sirocco — Streamlit dashboard.

A lightweight view of the same forecasts the Next.js product serves: it reads
the `predictions`, `aqi_features_latest`, `forecast_drivers`, `alerts` and
`model_registry` tables that our pipelines write, and computes nothing itself.

Run locally:
    streamlit run streamlit_app/app.py

Deployed on Streamlit Community Cloud with SUPABASE_DB_URL set in app secrets.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pandas as pd
import streamlit as st
from sqlalchemy import create_engine, text

# Reuse the project's AQI bands and city list rather than restating them here —
# a second copy of the health thresholds is exactly how a dashboard drifts out
# of sync with the model that produced the numbers.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ml.common.aqi import aqi_category, aqi_color  # noqa: E402
from ml.common.cities import CITIES  # noqa: E402

st.set_page_config(
    page_title="Sirocco — heat + air quality risk",
    page_icon="🌬️",
    layout="wide",
)


def _db_url() -> str:
    """Connection string from Streamlit secrets (cloud) or the environment (local)."""
    try:
        if "SUPABASE_DB_URL" in st.secrets:
            return st.secrets["SUPABASE_DB_URL"]
    except Exception:  # noqa: BLE001 — no secrets file locally is fine
        pass

    url = os.getenv("SUPABASE_DB_URL")
    if not url:  # local dev convenience
        from dotenv import load_dotenv

        load_dotenv(Path(__file__).resolve().parents[1] / ".env")
        url = os.getenv("SUPABASE_DB_URL")
    if not url:
        st.error(
            "SUPABASE_DB_URL is not configured. Add it to .streamlit/secrets.toml "
            "or your environment."
        )
        st.stop()
    return url


@st.cache_resource
def get_engine():
    return create_engine(_db_url(), pool_pre_ping=True)


@st.cache_data(ttl=600)  # forecasts refresh hourly; 10 min is plenty fresh
def query(sql: str, params: dict | None = None) -> pd.DataFrame:
    return pd.read_sql(text(sql), get_engine(), params=params or {})


# ---------------------------------------------------------------- sidebar ---
st.sidebar.title("🌬️ Sirocco")
st.sidebar.caption("Weather forecasts for the air you breathe")

names = {c.id: c.name for c in CITIES}
available = query("SELECT DISTINCT city_id FROM aqi_features_latest ORDER BY city_id")
options = [c for c in available["city_id"].tolist() if c in names]

if not options:
    st.error("No forecast data found — run the pipelines first.")
    st.stop()

city_id = st.sidebar.selectbox(
    "City", options, format_func=lambda c: names.get(c, c), index=0
)
st.sidebar.divider()
st.sidebar.caption(
    "Forecasts come from a model retrained daily and refreshed hourly by "
    "GitHub Actions. This dashboard only reads what those pipelines wrote."
)

# ---------------------------------------------------------------- current ---
current = query(
    "SELECT * FROM aqi_features_latest WHERE city_id = :c", {"c": city_id}
).iloc[0]
forecast = query(
    """
    SELECT horizon_h, forecast_time, predicted_aqi, category, model_name
    FROM predictions WHERE city_id = :c ORDER BY horizon_h
    """,
    {"c": city_id},
)

aqi_now = float(current["aqi"])
st.title(f"{names[city_id]}")
st.markdown(
    f"<span style='color:{aqi_color(aqi_now)};font-size:1.3rem;font-weight:600'>"
    f"{aqi_category(aqi_now)}</span>",
    unsafe_allow_html=True,
)

cols = st.columns(4)
cols[0].metric("AQI now", int(aqi_now))
cols[1].metric("PM2.5", f"{current['pm25']:.0f} µg/m³")
cols[2].metric("Temperature", f"{current['temp_c']:.0f} °C")
cols[3].metric("Wind", f"{current['wind_speed']:.1f} m/s")

# ----------------------------------------------------------------- alerts ---
alert = query("SELECT * FROM alerts WHERE city_id = :c", {"c": city_id})
if not alert.empty:
    a = alert.iloc[0]
    st.warning(
        f"**Air reaching {a['category']} (AQI {a['peak_aqi']:.0f}) in about "
        f"{int(a['starts_in_h'])} hours.** {a['advice']}  \n"
        f"Most affected: {a['affects']}"
    )

# --------------------------------------------------------------- forecast ---
st.subheader("Next 3 days")
fcols = st.columns(3)
for col, row in zip(fcols, forecast.itertuples()):
    day = int(row.horizon_h // 24)
    col.metric(
        f"In {day} day{'s' if day > 1 else ''}",
        int(round(row.predicted_aqi)),
        delta=f"{row.predicted_aqi - aqi_now:+.0f} vs now",
        delta_color="inverse",  # rising AQI is bad
    )
    col.caption(row.category)

# ------------------------------------------------------------------ trend ---
st.subheader("Air quality trend")
st.caption("Measured hourly for the past week, then the model's 3-day outlook.")

history = query(
    """
    SELECT event_time, aqi FROM aqi_features
    WHERE city_id = :c AND event_time >= now() - interval '7 days'
    ORDER BY event_time
    """,
    {"c": city_id},
)

# Two named series so the chart's legend carries the distinction — never colour
# alone. They meet at "now" so the line reads continuously.
trend = pd.concat(
    [
        history.rename(columns={"event_time": "time", "aqi": "Measured"}),
        forecast.rename(
            columns={"forecast_time": "time", "predicted_aqi": "Forecast"}
        )[["time", "Forecast"]],
    ]
).set_index("time")
if not history.empty:
    trend.loc[history["event_time"].iloc[-1], "Forecast"] = history["aqi"].iloc[-1]

st.line_chart(
    trend[["Measured", "Forecast"]],
    color=["#0ea5e9", "#f97316"],
    height=320,
)

# --------------------------------------------------------------- why/SHAP ---
left, right = st.columns(2)

with left:
    st.subheader("Why this forecast")
    st.caption("SHAP — how much each factor moved tomorrow's prediction.")
    drivers = query(
        """
        SELECT label, contribution FROM forecast_drivers
        WHERE city_id = :c ORDER BY abs(contribution) DESC LIMIT 5
        """,
        {"c": city_id},
    )
    if drivers.empty:
        st.info("Explanations refresh with the daily training run.")
    else:
        st.bar_chart(
            drivers.set_index("label")["contribution"], height=260, horizontal=True
        )
        st.caption("Positive values raise the predicted AQI; negative lower it.")

with right:
    st.subheader("What's in the air")
    st.caption("Current concentrations (µg/m³).")
    pollutants = pd.DataFrame(
        {
            "Pollutant": ["PM2.5", "PM10", "O₃", "NO₂", "SO₂", "CO"],
            "Value": [
                current["pm25"], current["pm10"], current["o3"],
                current["no2"], current["so2"], current["co"],
            ],
            "WHO guideline": [15, 45, 100, 25, 40, 4000],
        }
    )
    pollutants["× guideline"] = (
        pollutants["Value"] / pollutants["WHO guideline"]
    ).round(1)
    st.dataframe(pollutants, hide_index=True, width="stretch")

# ------------------------------------------------------------ model table ---
st.subheader("Model performance")
st.caption(
    "Every model is scored on a later time period than it was trained on, so "
    "these reflect genuinely forecasting the unknown future."
)
scores = query(
    """
    SELECT model_name, horizon_h, rmse, mae, r2
    FROM model_registry
    WHERE run_id = (
        SELECT run_id FROM model_registry
        WHERE model_name <> 'lstm' ORDER BY trained_at DESC LIMIT 1
    )
    OR run_id = (
        SELECT run_id FROM model_registry
        WHERE model_name = 'lstm' ORDER BY trained_at DESC LIMIT 1
    )
    ORDER BY horizon_h, rmse
    """
)
if scores.empty:
    st.info("No training runs recorded yet.")
else:
    st.dataframe(
        scores.rename(
            columns={
                "model_name": "Model",
                "horizon_h": "Horizon (h)",
                "rmse": "RMSE",
                "mae": "MAE",
                "r2": "R²",
            }
        ).round(3),
        hide_index=True,
        width="stretch",
    )

st.divider()
st.caption(
    "Sirocco · FortyGuard Hackathon '26 · informational only, not medical advice."
)
