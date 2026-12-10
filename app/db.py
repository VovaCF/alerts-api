import os

import psycopg
from dotenv import load_dotenv
from psycopg.rows import dict_row

load_dotenv()
DATABASE_URL = os.environ["DATABASE_URL"]


def get_conn() -> psycopg.Connection:
    return psycopg.connect(DATABASE_URL, row_factory=dict_row)


def init_db() -> None:
    with get_conn() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS api_keys (
                id SERIAL PRIMARY KEY,
                name TEXT NOT NULL,
                key_hash TEXT NOT NULL UNIQUE,
                created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
                revoked BOOLEAN NOT NULL DEFAULT FALSE
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS regions (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                name_en TEXT NOT NULL DEFAULT ''
            )
        """)
        conn.execute(
            "ALTER TABLE regions ADD COLUMN IF NOT EXISTS is_oblast BOOLEAN NOT NULL DEFAULT FALSE"
        )
        # район / громада / місто -> область, до якої вони належать
        conn.execute("""
            CREATE TABLE IF NOT EXISTS region_map (
                id TEXT PRIMARY KEY,
                state_id TEXT NOT NULL
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS alert_events (
                id SERIAL PRIMARY KEY,
                region_id TEXT NOT NULL REFERENCES regions(id),
                alert_type TEXT NOT NULL,
                started_at TIMESTAMPTZ NOT NULL,
                ended_at TIMESTAMPTZ
            )
        """)
        conn.execute(
            "ALTER TABLE alert_events ADD COLUMN IF NOT EXISTS partial BOOLEAN NOT NULL DEFAULT FALSE"
        )
        conn.execute(
            "ALTER TABLE alert_events ADD COLUMN IF NOT EXISTS areas TEXT NOT NULL DEFAULT ''"
        )
        conn.execute("""
            CREATE UNIQUE INDEX IF NOT EXISTS uq_open_alert
            ON alert_events (region_id, alert_type) WHERE ended_at IS NULL
        """)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS ix_alert_region_time
            ON alert_events (region_id, started_at)
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS collector_state (
                id INTEGER PRIMARY KEY,
                last_success TIMESTAMPTZ,
                last_error TEXT,
                last_error_at TIMESTAMPTZ
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS subscriptions (
                id SERIAL PRIMARY KEY,
                api_key_id INTEGER NOT NULL REFERENCES api_keys(id),
                region_id TEXT NOT NULL REFERENCES regions(id),
                active BOOLEAN NOT NULL DEFAULT TRUE,
                created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
                UNIQUE (api_key_id, region_id)
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS request_log (
                id BIGSERIAL PRIMARY KEY,
                api_key_id INTEGER REFERENCES api_keys(id),
                method TEXT NOT NULL,
                path TEXT NOT NULL,
                status INTEGER NOT NULL,
                ts TIMESTAMPTZ NOT NULL DEFAULT now()
            )
        """)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS ix_request_log_key_ts
            ON request_log (api_key_id, ts)
        """)