import logging
import threading
from contextlib import asynccontextmanager

from fastapi import APIRouter, Depends, FastAPI

from app import collector
from app.auth import require_api_key
from app.db import get_conn, init_db
from app.version import APP_VERSION, GIT_HASH

logging.basicConfig(level=logging.INFO)
init_db()


@asynccontextmanager
async def lifespan(app: FastAPI):
    stop = threading.Event()
    thread = threading.Thread(target=collector.loop, args=(stop,), daemon=True)
    thread.start()
    yield
    stop.set()


app = FastAPI(title="Alerts API", version=APP_VERSION, lifespan=lifespan)


# службові ендпоінти: без ключа
@app.get("/health")
def health():
    with get_conn() as conn:
        row = conn.execute(
            "SELECT last_success, last_error, last_error_at FROM collector_state WHERE id = 1"
        ).fetchone()
    return {"status": "ok", "collector": row}


@app.get("/version")
def version():
    return {"version": APP_VERSION, "git": GIT_HASH}


# основні ендпоінти: усі під ключем
protected = APIRouter(dependencies=[Depends(require_api_key)])


@protected.get("/ping")
def ping():
    return {"pong": True}


@protected.get("/alerts/active")
def active_alerts():
    with get_conn() as conn:
        return conn.execute(
            """SELECT e.region_id, r.name, e.alert_type, e.started_at
               FROM alert_events e JOIN regions r ON r.id = e.region_id
               WHERE e.ended_at IS NULL ORDER BY r.name"""
        ).fetchall()


app.include_router(protected)