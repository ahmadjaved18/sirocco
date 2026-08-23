"""Supabase Postgres storage — the backing for our feature store.

Engineered features land in one wide table (`aqi_features`), keyed by
(city_id, event_time). This table is:
  - the offline store we train models from, and
  - the source Feast reads through for point-in-time joins (added next).

We use SQLAlchemy + pandas `to_sql` so the table schema is inferred from the
DataFrame — no need to hand-maintain 50+ column definitions.
"""
from __future__ import annotations

from urllib.parse import urlparse

import pandas as pd
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine

from ml.common.config import get_settings

FEATURES_TABLE = "aqi_features"


def describe_db_target(url: str) -> str:
    """A redacted one-line summary of what we're connecting to.

    Printed on connection failure so CI logs say *where* we tried to go without
    ever leaking the password. The usual culprit is an unencoded '@' in the
    password: everything after it is parsed as the host, which this makes
    obvious at a glance.
    """
    parsed = urlparse(url)
    return (
        f"host={parsed.hostname} port={parsed.port} "
        f"user={parsed.username} db={(parsed.path or '').lstrip('/')} "
        f"password={'set' if parsed.password else 'MISSING'}"
    )


def get_engine() -> Engine:
    """SQLAlchemy engine for our Supabase Postgres (session-pooler, IPv4)."""
    settings = get_settings()
    url = settings.supabase_db_url
    if not url:
        raise RuntimeError("SUPABASE_DB_URL is not set — add it to your .env file.")

    # Whitespace pasted into a secret is invisible and breaks the connection.
    url = url.strip()

    # `pool_pre_ping` quietly recycles dropped pooler connections.
    engine = create_engine(url, pool_pre_ping=True)
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
    except Exception as exc:
        raise RuntimeError(
            f"Cannot connect to Postgres — {describe_db_target(url)}.\n"
            f"  If the host looks wrong, the password probably contains an "
            f"unencoded '@' (encode it as %40).\n"
            f"  Underlying error: {type(exc).__name__}: {exc}"
        ) from exc
    return engine


def write_features(
    df: pd.DataFrame,
    engine: Engine | None = None,
    table: str = FEATURES_TABLE,
    if_exists: str = "replace",
    chunksize: int = 500,
) -> int:
    """Write a features DataFrame to Postgres.

    `if_exists="replace"` (the default, for a full backfill) drops and recreates
    the table, then adds a primary key on (city_id, event_time). Use
    `if_exists="append"` for incremental hourly updates later.

    chunksize 500 * ~56 cols keeps us under Postgres' 65535-params-per-statement
    limit when using multi-row inserts.
    """
    engine = engine or get_engine()

    df.to_sql(
        table,
        engine,
        if_exists=if_exists,
        index=False,
        chunksize=chunksize,
        method="multi",
    )

    if if_exists == "replace":
        with engine.begin() as conn:
            conn.execute(
                text(f'ALTER TABLE {table} ADD PRIMARY KEY (city_id, event_time)')
            )

    return len(df)


def upsert_features(df: pd.DataFrame, engine: Engine | None = None) -> int:
    """Insert/refresh a recent window of features without dropping the table.

    Strategy: for each city, delete the rows from this window's start onward,
    then append the freshly computed window. Because the window is contiguous
    and recent, this is an idempotent "replace the last N days" — safe to run
    every hour. (Simpler and just as correct as a 56-column ON CONFLICT.)
    """
    engine = engine or get_engine()
    with engine.begin() as conn:
        for city_id, group in df.groupby("city_id"):
            conn.execute(
                text(
                    f"DELETE FROM {FEATURES_TABLE} "
                    f"WHERE city_id = :c AND event_time >= :start"
                ),
                {"c": city_id, "start": group["event_time"].min().to_pydatetime()},
            )
    df.to_sql(
        FEATURES_TABLE, engine, if_exists="append", index=False,
        chunksize=500, method="multi",
    )
    return len(df)


def table_summary(engine: Engine | None = None, table: str = FEATURES_TABLE) -> pd.DataFrame:
    """Row counts and time span per city — a quick sanity check after a backfill."""
    engine = engine or get_engine()
    query = text(
        f"""
        SELECT city_id,
               COUNT(*)            AS rows,
               MIN(event_time)     AS first_hour,
               MAX(event_time)     AS last_hour,
               ROUND(AVG(aqi))     AS avg_aqi,
               MAX(aqi)            AS max_aqi
        FROM {table}
        GROUP BY city_id
        ORDER BY city_id
        """
    )
    return pd.read_sql(query, engine)
