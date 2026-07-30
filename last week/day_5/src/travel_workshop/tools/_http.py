"""Shared HTTP helpers for the travel tools.

Keeps a consistent User-Agent + timeout and follows redirects (REST Countries and
some Wikipedia endpoints 30x). Tools call these inside try/except and turn failures
into ``"Error: ..."`` strings, per the day_2 tool convention.
"""

from typing import Any

import httpx

from travel_workshop.config import settings

USER_AGENT = "TravelWorkshop/1.0 (practical-ai-engineering capstone; +https://example.com)"


def get_json(url: str, *, params: dict | None = None, headers: dict | None = None,
             timeout: float | None = None, follow_redirects: bool = True) -> Any:
    """GET and return parsed JSON. Raises ``httpx.HTTPError`` on network/HTTP failure."""
    hdrs = {"User-Agent": USER_AGENT}
    if headers:
        hdrs.update(headers)
    resp = httpx.get(url, params=params, headers=hdrs,
                     timeout=timeout or settings.default_http_timeout,
                     follow_redirects=follow_redirects)
    resp.raise_for_status()
    return resp.json()


def post_json(url: str, *, json: dict | None = None, headers: dict | None = None,
              timeout: float | None = None) -> Any:
    """POST JSON and return parsed JSON. Raises ``httpx.HTTPError`` on failure."""
    hdrs = {"User-Agent": USER_AGENT}
    if headers:
        hdrs.update(headers)
    resp = httpx.post(url, json=json, headers=hdrs,
                      timeout=timeout or settings.default_http_timeout)
    resp.raise_for_status()
    return resp.json()
