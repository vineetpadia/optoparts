"""Polite HTTP client: per-host rate limiting, on-disk cache, honest User-Agent."""
from __future__ import annotations

import hashlib
import json
import os
import time
import urllib.request
from pathlib import Path
from urllib.parse import urlparse

USER_AGENT = "optoparts/0.1 (open optical parts index; +https://github.com/optoparts/optoparts)"
CACHE_DIR = Path(os.environ.get("OPTOPARTS_CACHE", Path(__file__).resolve().parents[2] / ".cache" / "http"))

# Seconds between requests per host. thorlabs.com robots.txt asks for Crawl-delay: 30.
DEFAULT_DELAY = 30.0
HOST_DELAYS: dict[str, float] = {}
_last_request: dict[str, float] = {}


def _wait(host: str) -> None:
    delay = HOST_DELAYS.get(host, DEFAULT_DELAY)
    last = _last_request.get(host)
    if last is not None:
        remaining = delay - (time.monotonic() - last)
        if remaining > 0:
            time.sleep(remaining)
    _last_request[host] = time.monotonic()


def fetch(url: str, data: bytes | None = None, headers: dict | None = None,
          max_age_s: float | None = None) -> bytes:
    """GET (or POST if data) with caching. max_age_s=None means cache forever."""
    key = hashlib.sha256(url.encode() + b"\0" + (data or b"")).hexdigest()
    path = CACHE_DIR / key[:2] / key
    if path.exists() and (max_age_s is None or time.time() - path.stat().st_mtime < max_age_s):
        return path.read_bytes()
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
