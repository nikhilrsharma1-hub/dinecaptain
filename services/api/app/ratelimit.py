import time
from collections import defaultdict, deque

from .config import get_settings
from .errors import ApiError

# Per-process sliding-window limiter. Good for a single API process (phase 1 deploy);
# swap for Redis when the API scales out (see docs/IMPLEMENTATION.md).
_hits: dict[str, deque[float]] = defaultdict(deque)
MAX_KEYS = 50_000  # keeps memory bounded when a flood of different addresses arrives


def hit(bucket: str, key: str, limit: int, window_s: int) -> None:
    if not get_settings().rate_limit_enabled:
        return
    now = time.monotonic()
    if len(_hits) > MAX_KEYS:  # many distinct callers: forget the ones whose attempts are long past
        for k in [k for k, v in _hits.items() if not v or v[-1] <= now - 3600]:
            del _hits[k]
    q = _hits[f"{bucket}:{key}"]
    while q and q[0] <= now - window_s:
        q.popleft()
    if len(q) >= limit:
        retry = int(window_s - (now - q[0])) + 1
        raise ApiError(
            429,
            "rate_limited",
            f"Too many attempts. Try again in {max(1, retry // 60) if retry >= 60 else retry} "
            f"{'minutes' if retry >= 120 else 'minute' if retry >= 60 else 'seconds'}.",
        )
    q.append(now)


def reset() -> None:
    _hits.clear()
