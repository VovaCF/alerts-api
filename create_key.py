import secrets
import sys

from app.auth import hash_key
from app.db import get_conn, init_db

init_db()
name = sys.argv[1] if len(sys.argv) > 1 else "default"
key = secrets.token_urlsafe(32)
with get_conn() as conn:
    conn.execute(
        "INSERT INTO api_keys (name, key_hash) VALUES (%s, %s)",
        (name, hash_key(key)),
    )
print(f"Key for '{name}': {key}")
print("Save it now, it will not be shown again.")