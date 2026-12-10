from datetime import datetime, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel

from app.auth import require_api_key
from app.db import get_conn

router = APIRouter(dependencies=[Depends(require_api_key)])

PERIOD_DAYS = {"day": 1, "week": 7, "month": 30}
Period = Literal["day", "week", "month"]


class SubscriptionIn(BaseModel):
    region_id: str


class SubscriptionPatch(BaseModel):
    active: bool


def _since(period: str) -> datetime:
    return datetime.now(timezone.utc) - timedelta(days=PERIOD_DAYS[period])


def _get_region(conn, region_id: str) -> dict:
    row = conn.execute(
        "SELECT id, name, name_en FROM regions WHERE id = %s AND is_oblast",
        (region_id,),
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Region not found")
    return row


@router.get("/ping")
def ping():
    return {"pong": True}


# ---------- читання ----------
@router.get("/alerts/active")
def active_alerts():
    with get_conn() as conn:
        return conn.execute(
            """SELECT e.region_id, r.name, e.alert_type, e.started_at, e.partial, e.areas
               FROM alert_events e JOIN regions r ON r.id = e.region_id
               WHERE e.ended_at IS NULL AND r.is_oblast ORDER BY r.name"""
        ).fetchall()


@router.get("/regions")
def list_regions():
    with get_conn() as conn:
        return conn.execute(
            "SELECT id, name, name_en FROM regions WHERE is_oblast ORDER BY name"
        ).fetchall()


@router.get("/regions/{region_id}/status")
def region_status(region_id: str):
    with get_conn() as conn:
        region = _get_region(conn, region_id)
        alerts = conn.execute(
            """SELECT alert_type, started_at, partial, areas FROM alert_events
               WHERE region_id = %s AND ended_at IS NULL ORDER BY started_at""",
            (region_id,),
        ).fetchall()
    return {"region": region, "alert": len(alerts) > 0, "alerts": alerts}


@router.get("/regions/{region_id}/history")
def region_history(
    region_id: str,
    date_from: datetime | None = Query(None, alias="from"),
    date_to: datetime | None = Query(None, alias="to"),
    limit: int = Query(100, ge=1, le=1000),
):
    conditions = ["region_id = %s"]
    params: list = [region_id]
    if date_from:
        conditions.append("COALESCE(ended_at, now()) >= %s")
        params.append(date_from)
    if date_to:
        conditions.append("started_at <= %s")
        params.append(date_to)
    params.append(limit)
    with get_conn() as conn:
        _get_region(conn, region_id)
        return conn.execute(
            f"""SELECT id, alert_type, started_at, ended_at FROM alert_events
                WHERE {' AND '.join(conditions)}
                ORDER BY started_at DESC LIMIT %s""",
            params,
        ).fetchall()


@router.get("/regions/{region_id}/stats")
def region_stats(region_id: str, period: Period = "week"):
    since = _since(period)
    with get_conn() as conn:
        region = _get_region(conn, region_id)
        row = conn.execute(
            """SELECT COUNT(*) AS alerts_count,
                      COALESCE(SUM(EXTRACT(EPOCH FROM
                          (COALESCE(ended_at, now()) - GREATEST(started_at, %s)))), 0)::float
                          AS total_seconds
               FROM alert_events
               WHERE region_id = %s AND COALESCE(ended_at, now()) > %s""",
            (since, region_id, since),
        ).fetchone()
    count = row["alerts_count"]
    total = row["total_seconds"]
    return {
        "region": region,
        "period": period,
        "alerts_count": count,
        "total_seconds": round(total),
        "average_seconds": round(total / count) if count else 0,
    }


@router.get("/stats/top")
def stats_top(period: Period = "week", limit: int = Query(10, ge=1, le=50)):
    since = _since(period)
    with get_conn() as conn:
        return conn.execute(
            """SELECT e.region_id, r.name, COUNT(*) AS alerts_count,
                      ROUND(SUM(EXTRACT(EPOCH FROM
                          (COALESCE(e.ended_at, now()) - GREATEST(e.started_at, %s)))))::int
                          AS total_seconds
               FROM alert_events e JOIN regions r ON r.id = e.region_id
               WHERE r.is_oblast AND COALESCE(e.ended_at, now()) > %s
               GROUP BY e.region_id, r.name
               ORDER BY total_seconds DESC LIMIT %s""",
            (since, since, limit),
        ).fetchall()


@router.get("/stats/by-hour")
def stats_by_hour(period: Period = "week"):
    since = _since(period)
    with get_conn() as conn:
        rows = conn.execute(
            """SELECT EXTRACT(HOUR FROM e.started_at AT TIME ZONE 'Europe/Kyiv')::int AS hour,
                      COUNT(*) AS alerts_count
               FROM alert_events e JOIN regions r ON r.id = e.region_id
               WHERE r.is_oblast AND e.started_at >= %s
               GROUP BY hour ORDER BY hour""",
            (since,),
        ).fetchall()
    counts = {r["hour"]: r["alerts_count"] for r in rows}
    return [{"hour": h, "alerts_count": counts.get(h, 0)} for h in range(24)]


# ---------- підписки (CRUD, прив'язані до ключа) ----------
@router.post("/subscriptions", status_code=201)
def create_subscription(body: SubscriptionIn, key: dict = Depends(require_api_key)):
    with get_conn() as conn:
        _get_region(conn, body.region_id)
        row = conn.execute(
            """INSERT INTO subscriptions (api_key_id, region_id) VALUES (%s, %s)
               ON CONFLICT (api_key_id, region_id) DO NOTHING
               RETURNING id, region_id, active, created_at""",
            (key["id"], body.region_id),
        ).fetchone()
    if row is None:
        raise HTTPException(status_code=409, detail="Already subscribed")
    return row


@router.get("/subscriptions")
def list_subscriptions(key: dict = Depends(require_api_key)):
    with get_conn() as conn:
        return conn.execute(
            """SELECT s.id, s.region_id, r.name, s.active, s.created_at
               FROM subscriptions s JOIN regions r ON r.id = s.region_id
               WHERE s.api_key_id = %s ORDER BY s.id""",
            (key["id"],),
        ).fetchall()


# /subscriptions/feed має бути визначений ДО /subscriptions/{sub_id}
@router.get("/subscriptions/feed")
def subscriptions_feed(
    since: datetime | None = None, key: dict = Depends(require_api_key)
):
    since = since or datetime.now(timezone.utc) - timedelta(hours=24)
    with get_conn() as conn:
        return conn.execute(
            """SELECT e.id, e.region_id, r.name, e.alert_type, e.started_at, e.ended_at
               FROM alert_events e
               JOIN regions r ON r.id = e.region_id
               JOIN subscriptions s ON s.region_id = e.region_id
               WHERE s.api_key_id = %s AND s.active
                 AND (e.started_at >= %s OR e.ended_at >= %s)
               ORDER BY e.started_at DESC LIMIT 200""",
            (key["id"], since, since),
        ).fetchall()


@router.patch("/subscriptions/{sub_id}")
def update_subscription(
    sub_id: int, body: SubscriptionPatch, key: dict = Depends(require_api_key)
):
    with get_conn() as conn:
        row = conn.execute(
            """UPDATE subscriptions SET active = %s
               WHERE id = %s AND api_key_id = %s
               RETURNING id, region_id, active, created_at""",
            (body.active, sub_id, key["id"]),
        ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Subscription not found")
    return row


@router.delete("/subscriptions/{sub_id}", status_code=204)
def delete_subscription(sub_id: int, key: dict = Depends(require_api_key)):
    with get_conn() as conn:
        row = conn.execute(
            "DELETE FROM subscriptions WHERE id = %s AND api_key_id = %s RETURNING id",
            (sub_id, key["id"]),
        ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Subscription not found")
    return Response(status_code=204)


@router.get("/usage")
def usage(key: dict = Depends(require_api_key)):
    with get_conn() as conn:
        return conn.execute(
            """SELECT path, COUNT(*) AS requests FROM request_log
               WHERE api_key_id = %s AND ts >= now() - interval '1 hour'
               GROUP BY path ORDER BY requests DESC""",
            (key["id"],),
        ).fetchall()