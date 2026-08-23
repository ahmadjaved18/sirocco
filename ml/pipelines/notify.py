"""Personal alert notifier — the reason someone signs up.

The hourly `alerts` job answers "is any city about to have bad air?". This
answers the question a *user* actually cares about: "is the air about to get bad
in one of MY cities, above MY threshold?" — and emails them if so.

    python -m ml.pipelines.notify            # send (needs RESEND_API_KEY)
    python -m ml.pipelines.notify --dry-run  # print what would be sent

Debouncing matters more than it sounds. A hazardous forecast persists for hours,
and re-sending every hour would train people to ignore the emails — the exact
failure this product exists to avoid. A user is emailed at most once per city per
DEBOUNCE_HOURS, and only again if the situation gets materially worse.
"""
from __future__ import annotations

import argparse
import os
import sys
from datetime import datetime, timedelta, timezone

import requests
from sqlalchemy import text

from ml.common.aqi import aqi_category
from ml.common.cities import get_city
from ml.storage.supabase_store import get_engine

RESEND_ENDPOINT = "https://api.resend.com/emails"
# Resend's shared sender works without domain verification, which keeps this
# runnable on a free tier. Swap for a verified domain to send at volume.
FROM_ADDRESS = "Sirocco <onboarding@resend.dev>"

DEBOUNCE_HOURS = 12
# Re-alert inside the debounce window only if the peak worsened by this much.
WORSENED_BY = 25


def _pending(engine) -> list[dict]:
    """Users whose saved cities are forecast to cross their personal threshold.

    One query does the whole job: join each user's profile and saved cities to
    the current forecasts, keep the worst horizon per city, and drop anything we
    already emailed recently unless it has become materially worse.
    """
    sql = text(
        """
        WITH worst AS (
            SELECT city_id,
                   max(predicted_aqi) AS peak_aqi,
                   (array_agg(forecast_time ORDER BY predicted_aqi DESC))[1] AS peak_time,
                   (array_agg(horizon_h    ORDER BY predicted_aqi DESC))[1] AS horizon_h
            FROM predictions
            GROUP BY city_id
        )
        SELECT u.id            AS user_id,
               u.email         AS email,
               s.city_id       AS city_id,
               p.aqi_threshold AS threshold,
               w.peak_aqi, w.peak_time, w.horizon_h,
               last.peak_aqi   AS last_peak
        FROM saved_locations s
        JOIN health_profiles p ON p.user_id = s.user_id
        JOIN auth.users      u ON u.id      = s.user_id
        JOIN worst           w ON w.city_id = s.city_id
        LEFT JOIN LATERAL (
            SELECT a.peak_aqi
            FROM alerts_sent a
            WHERE a.user_id = s.user_id
              AND a.city_id = s.city_id
              AND a.sent_at > now() - (:debounce || ' hours')::interval
            ORDER BY a.sent_at DESC
            LIMIT 1
        ) last ON true
        WHERE p.email_alerts
          AND u.email IS NOT NULL
          AND w.peak_aqi >= p.aqi_threshold
          -- not yet told, or it has got materially worse since we did
          AND (last.peak_aqi IS NULL OR w.peak_aqi >= last.peak_aqi + :worsened)
        """
    )
    with engine.connect() as conn:
        rows = conn.execute(
            sql, {"debounce": str(DEBOUNCE_HOURS), "worsened": WORSENED_BY}
        ).mappings().all()
    return [dict(r) for r in rows]


def _email_body(city_name: str, peak: float, when: datetime, threshold: int) -> str:
    category = aqi_category(peak)
    when_txt = when.strftime("%A %d %B, %H:%M")
    return f"""
    <div style="font-family:system-ui,-apple-system,Segoe UI,sans-serif;max-width:520px">
      <p style="color:#059669;font-weight:600;letter-spacing:.04em;margin:0 0 4px">SIROCCO</p>
      <h2 style="margin:0 0 12px">Air quality alert for {city_name}</h2>
      <p style="font-size:15px;line-height:1.6;color:#333">
        The air in <strong>{city_name}</strong> is forecast to reach
        <strong>AQI {peak:.0f} — {category}</strong> around
        <strong>{when_txt}</strong>.
      </p>
      <p style="font-size:15px;line-height:1.6;color:#333">
        That is above the threshold of {threshold} you set, which is why you are
        getting this.
      </p>
      <p style="font-size:14px;line-height:1.6;color:#555">
        If you are sensitive to air pollution, plan indoor time, keep windows
        closed, and carry any reliever medication you use.
      </p>
      <p style="font-size:13px;color:#888;margin-top:24px">
        You are receiving this because you saved {city_name} in Sirocco.
        Forecasts come from a model retrained daily; this is information, not
        medical advice.
      </p>
    </div>
    """


def _send(api_key: str, to: str, subject: str, html: str) -> None:
    response = requests.post(
        RESEND_ENDPOINT,
        headers={"Authorization": f"Bearer {api_key}"},
        json={"from": FROM_ADDRESS, "to": [to], "subject": subject, "html": html},
        timeout=30,
    )
    if response.status_code >= 300:
        raise RuntimeError(f"Resend returned {response.status_code}: {response.text[:300]}")


def run_notifier(dry_run: bool = False) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    api_key = os.getenv("RESEND_API_KEY", "").strip()
    if not api_key and not dry_run:
        print("  RESEND_API_KEY is not set — running as a dry run.")
        dry_run = True

    engine = get_engine()
    pending = _pending(engine)

    print(f"\n  Personal alerts: {len(pending)} to send"
          f"{' (dry run)' if dry_run else ''}")
    print("  " + "-" * 62)

    sent = 0
    for row in pending:
        city = get_city(row["city_id"])
        peak = float(row["peak_aqi"])
        when = row["peak_time"]
        subject = f"{city.name}: air reaching {aqi_category(peak)} (AQI {peak:.0f})"

        print(f"  {row['email']:<32} {city.name:<12} AQI {peak:>5.0f} "
              f"(their threshold {row['threshold']})")

        if dry_run:
            continue

        try:
            _send(api_key, row["email"], subject,
                  _email_body(city.name, peak, when, row["threshold"]))
        except Exception as exc:  # noqa: BLE001 — one bad address must not stop the rest
            print(f"    failed: {type(exc).__name__}: {exc}")
            continue

        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO alerts_sent (user_id, city_id, peak_aqi, forecast_time)"
                    " VALUES (:u, :c, :p, :t)"
                ),
                {"u": row["user_id"], "c": row["city_id"], "p": peak, "t": when},
            )
        sent += 1

    print("  " + "-" * 62)
    print(f"  {'Would send' if dry_run else 'Sent'} {len(pending) if dry_run else sent}"
          f" alert(s).\n")
    return sent


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Send personal AQI alerts.")
    parser.add_argument("--dry-run", action="store_true", help="print, don't send")
    run_notifier(dry_run=parser.parse_args().dry_run)
