"""API client for Nexblue load balancer."""

from __future__ import annotations

from typing import Any

from aiohttp import ClientError

from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession


class NexblueLoadApiClient:
    """Simple client for reading load balancer status."""

    def __init__(
        self,
        hass: HomeAssistant,
        base_url: str,
        api_key: str | None,
        status_path: str,
    ) -> None:
        self._session = async_get_clientsession(hass)
        self._base_url = base_url.rstrip("/")
        self._status_path = status_path if status_path.startswith("/") else f"/{status_path}"
        self._api_key = api_key

    @property
    def status_url(self) -> str:
        """Return full status URL."""
        return f"{self._base_url}{self._status_path}"

    async def async_get_status(self) -> dict[str, Any]:
        """Fetch latest status payload."""
        headers: dict[str, str] = {"Accept": "application/json"}
        if self._api_key:
            # Keep both common auth styles to support different local APIs.
            headers["Authorization"] = f"Bearer {self._api_key}"
            headers["X-API-Key"] = self._api_key

        try:
            async with self._session.get(self.status_url, headers=headers, timeout=15) as response:
                response.raise_for_status()
                data = await response.json(content_type=None)
                if not isinstance(data, dict):
                    raise ValueError("Expected JSON object from load balancer API")
                return data
        except ClientError as err:
            raise RuntimeError(f"API request failed: {err}") from err
