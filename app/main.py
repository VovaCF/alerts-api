from fastapi import FastAPI
from app.version import APP_VERSION, GIT_HASH

app = FastAPI(title="Alerts API", version=APP_VERSION)

@app.get("/health")
def health():
    return {"status": "ok"}

@app.get("/version")
def version():
    return {"version": APP_VERSION, "git": GIT_HASH}