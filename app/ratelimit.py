import os
import threading
import time
from collections import defaultdict, deque

LIMIT = int(os.getenv("RATE_LIMIT", "60"))  # запитів на вікно
WINDOW = 60  # секунд

_hits: dict[int, deque] = defaultdict(deque)
_lock = threading.Lock()


def check(key_id: int) -> int | None:
    """None, якщо запит дозволено; інакше кількість секунд до наступної спроби."""
    now = time.monotonic()
    with _lock:
        q = _hits[key_id]
        while q and now - q[0] > WINDOW:
            q.popleft()
        if len(q) >= LIMIT:
            return int(WINDOW - (now - q[0])) + 1
        q.append(now)
    return None