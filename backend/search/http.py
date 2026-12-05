"""Cliente HTTP minimo con rate limiting por proveedor y reintentos.

Las tres APIs (Semantic Scholar, OpenAlex, arXiv) son gratuitas pero
sensibles al abuso. Este modulo garantiza un intervalo minimo entre
requests por proveedor y reintenta con backoff exponencial ante 429/5xx.
"""

from __future__ import annotations

import time
import logging

import httpx

from backend.config import settings

logger = logging.getLogger(__name__)

_RETRY_STATUS = {429, 500, 502, 503, 504}
_MAX_RETRIES = 4


class RateLimitedClient:
    def __init__(self, base_headers: dict | None = None):
        self._client = httpx.Client(
            timeout=settings.request_timeout,
            headers=base_headers or {},
            follow_redirects=True,
        )
        self._last_request_at = 0.0

    def get(self, url: str, params: dict | None = None) -> httpx.Response:
        for attempt in range(_MAX_RETRIES + 1):
            self._respect_interval()
            try:
                resp = self._client.get(url, params=params)
            except httpx.TransportError as exc:
                if attempt == _MAX_RETRIES:
                    raise
                wait = 2**attempt
                logger.warning("Error de red (%s), reintentando en %ss", exc, wait)
                time.sleep(wait)
                continue

            if resp.status_code in _RETRY_STATUS and attempt < _MAX_RETRIES:
                wait = float(resp.headers.get("Retry-After", 2**attempt))
                logger.warning("HTTP %s en %s, reintentando en %ss", resp.status_code, url, wait)
                time.sleep(wait)
                continue
            return resp
        return resp  # inalcanzable, pero satisface al type checker

    def _respect_interval(self) -> None:
        elapsed = time.monotonic() - self._last_request_at
        if elapsed < settings.provider_min_interval:
            time.sleep(settings.provider_min_interval - elapsed)
        self._last_request_at = time.monotonic()

    def close(self) -> None:
        self._client.close()
