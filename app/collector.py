import logging
import os
import threading
from datetime import datetime, timezone

import httpx

from app.db import get_conn

log = logging.getLogger("collector")

SOURCE_URL = os.getenv("ALERTS_SOURCE_URL", "https://siren.pp.ua/api/v3/alerts")
INTERVAL = int(os.getenv("COLLECT_INTERVAL", "60"))
TIMEOUT = 10


def fetch_states() -> list[dict]:
    resp = httpx.get(SOURCE_URL, timeout=TIMEOUT)
    resp.raise_for_status()
    data = resp.json()
    if not isinstance(data, list):
        raise ValueError("unexpected response format")
    return [x for x in data if x.get("regionType") == "State"]


def run_once() -> None:
    states = fetch_states()
    now = datetime.now(timezone.utc)

    with get_conn() as conn:
        # довідник областей наповнює seed_regions.py; решту (міста, Крим) ігноруємо
        allowed = {
            r["id"] for r in conn.execute("SELECT id FROM regions WHERE is_oblast").fetchall()
        }
        if allowed:
            states = [s for s in states if s["regionId"] in allowed]
        else:
            log.warning("regions directory is empty: run seed_regions.py")

        active: set[tuple[str, str]] = set()
        for reg in states:
            rid = reg["regionId"]
            conn.execute(
                """INSERT INTO regions (id, name, name_en) VALUES (%s, %s, %s)
                   ON CONFLICT (id) DO UPDATE
                   SET name = EXCLUDED.name, name_en = EXCLUDED.name_en""",
                (rid, reg.get("regionName", ""), reg.get("regionEngName", "")),
            )
            for alert in reg.get("activeAlerts", []):
                active.add((rid, alert["type"]))

        rows = conn.execute(
            "SELECT region_id, alert_type FROM alert_events WHERE ended_at IS NULL"
        ).fetchall()
        open_set = {(r["region_id"], r["alert_type"]) for r in rows}

        for rid, atype in active - open_set:
            conn.execute(
                "INSERT INTO alert_events (region_id, alert_type, started_at) VALUES (%s, %s, %s)",
                (rid, atype, now),
            )
        for rid, atype in open_set - active:
            conn.execute(
                """UPDATE alert_events SET ended_at = %s
                   WHERE region_id = %s AND alert_type = %s AND ended_at IS NULL""",
                (now, rid, atype),
            )
        conn.execute(
            """INSERT INTO collector_state (id, last_success, last_error) VALUES (1, %s, NULL)
               ON CONFLICT (id) DO UPDATE
               SET last_success = EXCLUDED.last_success, last_error = NULL""",
            (now,),
        )
    log.info("sync ok: %d active alerts", len(active))


def record_error(message: str) -> None:
    with get_conn() as conn:
        conn.execute(
            """INSERT INTO collector_state (id, last_error, last_error_at) VALUES (1, %s, now())
               ON CONFLICT (id) DO UPDATE
               SET last_error = EXCLUDED.last_error, last_error_at = now()""",
            (message,),
        )


def loop(stop: threading.Event) -> None:
    while not stop.is_set():
        try:
            run_once()
        except Exception as exc:
            log.exception("collector cycle failed")
            try:
                record_error(str(exc)[:500])
            except Exception:
                log.exception("cannot record collector error")
        stop.wait(INTERVAL)