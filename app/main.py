import os
import logging
import threading
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import JSONResponse

from app import collector
from app.db import get_conn, init_db
from app.routes import router
from app.version import APP_VERSION, GIT_HASH

from fastapi.middleware.cors import CORSMiddleware
from starlette.concurrency import run_in_threadpool
from fastapi import Request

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

def _write_log(key_id, method, path, status):
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO request_log (api_key_id, method, path, status) VALUES (%s, %s, %s, %s)",
            (key_id, method, path, status),
        )


@app.middleware("http")
async def log_requests(request: Request, call_next):
    request.state.api_key_id = None
    response = await call_next(request)
    if request.url.path != "/health":
        try:
            await run_in_threadpool(
                _write_log,
                request.state.api_key_id,
                request.method,
                request.url.path,
                response.status_code,
            )
        except Exception:
            logging.exception("cannot write request log")
    return response


# CORS додається ПІСЛЯ middleware логування, тому він найзовнішній
# і додає заголовки навіть до відповідей 401 та 429
app.add_middleware(
    CORSMiddleware,
    allow_origins=os.getenv(
        "CORS_ORIGINS", "https://volodymyr-boriak.politechlinux.webuniverseua.com"
    ).split(","),
    allow_methods=["GET", "POST", "PATCH", "DELETE"],
    allow_headers=["X-API-Key", "Content-Type"],
)