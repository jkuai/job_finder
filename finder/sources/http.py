"""Shared HTTP session: polite user agent, timeouts, retries with backoff on 429/5xx."""
from __future__ import annotations

import logging
import time

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

log = logging.getLogger(__name__)

_session: requests.Session | None = None


def session() -> requests.Session:
    global _session
    if _session is None:
        s = requests.Session()
        retry = Retry(
            total=4,
            backoff_factor=1.5,              # 0, 1.5, 3, 6 s
            status_forcelist=(429, 500, 502, 503, 504),
            allowed_methods=("GET",),
            respect_retry_after_header=True,
        )
        s.mount("https://", HTTPAdapter(max_retries=retry, pool_maxsize=8))
        s.headers["User-Agent"] = "internship-finder/0.1 (personal job search tool)"
        _session = s
    return _session


def get_json(url: str, params: dict | None = None, timeout: int = 30):
    """GET and parse JSON. Returns None for 404 (board gone); raises for other errors."""
    resp = session().get(url, params=params, timeout=timeout)
    if resp.status_code == 404:
        return None
    resp.raise_for_status()
    return resp.json()


def get_text(url: str, timeout: int = 30) -> str:
    resp = session().get(url, timeout=timeout)
    resp.raise_for_status()
    return resp.text


def pause(seconds: float = 0.25) -> None:
    """Small gap between requests to the same host."""
    time.sleep(seconds)
