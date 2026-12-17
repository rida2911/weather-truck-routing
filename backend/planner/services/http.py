"""Shared HTTP session for third-party APIs (retries, timeouts, identifying User-Agent)."""
from __future__ import annotations

import logging
import time

import requests
from django.conf import settings
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry


class UpstreamError(Exception):
    """A third-party API failed or returned something unusable."""

    def __init__(self, service: str, message: str):
        super().__init__(f"{service}: {message}")
        self.service = service
        self.message = message


log = logging.getLogger(__name__)
_session: requests.Session | None = None


def session() -> requests.Session:
    global _session
    if _session is None:
        s = requests.Session()
        retry = Retry(
            total=2,
            backoff_factor=0.5,
            status_forcelist=(429, 500, 502, 503, 504),
            allowed_methods=("GET",),
            respect_retry_after_header=False,  # never sleep for minutes on a 429
        )
        s.mount("https://", HTTPAdapter(max_retries=retry, pool_maxsize=16))
        s.headers["User-Agent"] = settings.HTTP_USER_AGENT
        _session = s
    return _session


def get_json(service: str, url: str, params: dict | None = None, timeout: float = 20.0):
    started = time.monotonic()
    try:
        resp = session().get(url, params=params, timeout=timeout)
    except requests.RequestException as exc:
        log.warning("%s request failed after %.1fs: %s", service, time.monotonic() - started, exc)
        raise UpstreamError(service, f"request failed ({exc.__class__.__name__})") from exc
    log.info("%s HTTP %s in %.1fs (%d KB)", service, resp.status_code, time.monotonic() - started, len(resp.content) // 1024)
    if resp.status_code >= 400:
        raise UpstreamError(service, f"HTTP {resp.status_code}: {resp.text[:200]}")
    try:
        return resp.json()
    except ValueError as exc:
        raise UpstreamError(service, "invalid JSON response") from exc
