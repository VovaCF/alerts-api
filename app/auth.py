import hashlib

from fastapi import Header, HTTPException, Request

from app import ratelimit
from app.db import get_conn


def hash_key(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def require_api_key(request: Request, x_api_key: str | None = Header(default=None)) -> dict:
    if not x_api_key:
        raise HTTPException(status_code=401, detail="Missing API key")
    with get_conn() as conn:
        row = conn.execute(
            "SELECT id, name FROM api_keys WHERE key_hash = %s AND revoked = FALSE",
            (hash_key(x_api_key),),
        ).fetchone()
    if row is None:
        raise HTTPException(status_code=401, detail="Invalid API key")

    request.state.api_key_id = row["id"]
    retry_after = ratelimit.check(row["id"])
    if retry_after is not None:
        raise HTTPException(
            status_code=429,
            detail="Rate limit exceeded",
            headers={"Retry-After": str(retry_after)},
        )
    return row