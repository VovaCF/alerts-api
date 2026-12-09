import logging
import threading
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import JSONResponse

from app import collector
from app.db import get_conn, init_db
from app.routes import router
from app.version import APP_VERSION, GIT_HASH

logging.basicConfig(level=logging.INFO)
init_db()


class UTF8JSONResponse(JSONResponse):
    media_type = "application/json; charset=utf-8"


@asynccontextmanager
async def lifespan(app: FastAPI):
    stop = threading.Event()
    thread = threading.Thread(target=collector.loop, args=(stop,), daemon=True)
    thread.start()
    yield
    stop.set()


app = FastAPI(
    title="Alerts API",
    version=APP_VERSION,
    lifespan=lifespan,
    default_response_class=UTF8JSONResponse,
)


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


# усі основні ендпоінти: під ключем (див. app/routes.py)
app.include_router(router)