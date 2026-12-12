"""Polite HTTP client: per-host rate limiting (shared across processes), on-disk cache,
honest User-Agent, robots.txt crawl-delay respected via HOST_DELAYS."""
from __future__ import annotations

import fcntl
import hashlib
import json
import os
import time
import urllib.request
from pathlib import Path
from urllib.parse import urlparse

USER_AGENT = "optoparts/0.1 (open optical parts index; +https://github.com/vineetpadia/optoparts)"
ROOT = Path(__file__).resolve().parents[2]
CACHE_DIR = Path(os.environ.get("OPTOPARTS_CACHE", ROOT / ".cache" / "http"))
LOCK_DIR = CACHE_DIR.parent / "ratelimit"

# Seconds between requests per host. Set by importers from the vendor's robots.txt.
DEFAULT_DELAY = 30.0
HOST_DELAYS: dict[str, float] = {"www.thorlabs.com": 30.0}


def _wait(host: str) -> None:
    """Block until `delay` seconds have passed since the last request to `host` by ANY process."""
    delay = HOST_DELAYS.get(host, DEFAULT_DELAY)
    LOCK_DIR.mkdir(parents=True, exist_ok=True)
    with open(LOCK_DIR / host, "a+") as f:
        fcntl.flock(f, fcntl.LOCK_EX)  # held while sleeping: serialises all processes
        f.seek(0)
        try:
            last = float(f.read().strip() or 0)
        except ValueError:
            last = 0.0
        remaining = delay - (time.time() - last)
        if remaining > 0:
            time.sleep(remaining)
        f.seek(0)
        f.truncate()
        f.write(str(time.time()))
        f.flush()


def cache_path(url: str, data: bytes | None = None) -> Path:
    key = hashlib.sha256(url.encode() + b"\0" + (data or b"")).hexdigest()
    return CACHE_DIR / key[:2] / key


def fetch(url: str, data: bytes | None = None, headers: dict | None = None,
          max_age_s: float | None = None, offline: bool | None = None) -> bytes:
    """GET (or POST if data) with caching. max_age_s=None means cache forever.
    offline=True (or env OPTOPARTS_OFFLINE=1) raises instead of touching the network."""
    path = cache_path(url, data)
    if path.exists() and (max_age_s is None or time.time() - path.stat().st_mtime < max_age_s):
        return path.read_bytes()
    if offline or (offline is None and os.environ.get("OPTOPARTS_OFFLINE") == "1"):
        if path.exists():
            return path.read_bytes()  # stale is fine offline
        raise RuntimeError(f"offline mode: {url} not cached")
    host = urlparse(url).netloc
    _wait(host)
    req = urllib.request.Request(url, data=data, headers={"User-Agent": USER_AGENT, **(headers or {})})
    with urllib.request.urlopen(req, timeout=60) as r:
        body = r.read()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(body)
    return body


def post_json(url: str, payload: dict, max_age_s: float | None = None) -> dict:
    body = fetch(url, json.dumps(payload, sort_keys=True).encode(),
                 {"Content-Type": "application/json"}, max_age_s=max_age_s)
    return json.loads(body)


def get_json(url: str, max_age_s: float | None = None, headers: dict | None = None) -> dict:
    return json.loads(fetch(url, headers={"Accept": "application/json", **(headers or {})}, max_age_s=max_age_s))
