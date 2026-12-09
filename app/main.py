from fastapi import APIRouter, Depends, FastAPI

from app.auth import require_api_key
from app.db import init_db
from app.version import APP_VERSION, GIT_HASH

init_db()
app = FastAPI(title="Alerts API", version=APP_VERSION)


# службові ендпоінти: без ключа
@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/version")
def version():
    return {"version": APP_VERSION, "git": GIT_HASH}


# основні ендпоінти: усі під ключем
protected = APIRouter(dependencies=[Depends(require_api_key)])


@protected.get("/ping")
def ping():
    return {"pong": True}


app.include_router(protected)