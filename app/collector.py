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


def fetch_alerts() -> list[dict]:
    resp = httpx.get(SOURCE_URL, timeout=TIMEOUT)
    resp.raise_for_status()
    data = resp.json()
    if not isinstance(data, list):
        raise ValueError("unexpected response format")
    return data


def group_by_oblast(data: list[dict], oblasts: set, child_map: dict) -> dict:
    """(область, тип) -> {whole: тривога на рівні області, areas: райони/громади}."""
    found: dict[tuple[str, str], dict] = {}
    for reg in data:
        rid = reg["regionId"]
        if rid in oblasts:
            oid, whole = rid, True
        elif child_map.get(rid) in oblasts:
            oid, whole = child_map[rid], False
        else:
            continue
        for alert in reg.get("activeAlerts", []):
            slot = found.setdefault((oid, alert["type"]), {"whole": False, "areas": set()})
            if whole:
                slot["whole"] = True
            else:
                slot["areas"].add(reg.get("regionName", ""))
    return found


def run_once() -> None:
    data = fetch_alerts()
    now = datetime.now(timezone.utc)

    with get_conn() as conn:
        oblasts = {
            r["id"] for r in conn.execute("SELECT id FROM regions WHERE is_oblast").fetchall()
        }
        if not oblasts:
            raise ValueError("regions directory is empty: run seed_regions.py")
        child_map = {
            r["id"]: r["state_id"]
            for r in conn.execute("SELECT id, state_id FROM region_map").fetchall()
        }
        found = group_by_oblast(data, oblasts, child_map)

        rows = conn.execute(
            "SELECT region_id, alert_type, partial, areas FROM alert_events WHERE ended_at IS NULL"
        ).fetchall()
        open_map = {(r["region_id"], r["alert_type"]): r for r in rows}

        for key, v in found.items():
            partial = not v["whole"]
            areas = ", ".join(sorted(v["areas"]))[:400] if partial else ""
            cur = open_map.get(key)
            if cur is None:
                conn.execute(
                    """INSERT INTO alert_events (region_id, alert_type, started_at, partial, areas)
                       VALUES (%s, %s, %s, %s, %s)""",
                    (key[0], key[1], now, partial, areas),
                )
            elif cur["partial"] != partial or cur["areas"] != areas:
                conn.execute(
                    """UPDATE alert_events SET partial = %s, areas = %s
                       WHERE region_id = %s AND alert_type = %s AND ended_at IS NULL""",
                    (partial, areas, key[0], key[1]),
                )
        for key in set(open_map) - set(found):
            conn.execute(
                """UPDATE alert_events SET ended_at = %s
                   WHERE region_id = %s AND alert_type = %s AND ended_at IS NULL""",
                (now, key[0], key[1]),
            )
        conn.execute(
            """INSERT INTO collector_state (id, last_success, last_error) VALUES (1, %s, NULL)
               ON CONFLICT (id) DO UPDATE
               SET last_success = EXCLUDED.last_success, last_error = NULL""",
            (now,),
        )
    log.info("sync ok: %d active alerts in %d oblasts", len(found), len({k[0] for k in found}))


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