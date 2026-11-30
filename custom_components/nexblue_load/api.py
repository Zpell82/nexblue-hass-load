"""API client for Nexblue load balancer."""

from __future__ import annotations

import hashlib
import logging
from typing import Any

from aiohttp import ClientError, ClientResponseError

from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

LOGGER = logging.getLogger(__name__)


class NexblueLoadApiError(Exception):
    """Base exception for Nexblue API errors."""


class NexblueLoadInvalidAuthError(NexblueLoadApiError):
    """Raised when authentication fails."""


class NexblueLoadCannotConnectError(NexblueLoadApiError):
    """Raised when API cannot be reached."""


class NexblueLoadApiClient:
    """Simple client for reading load balancer status."""

    def __init__(
        self,
        hass: HomeAssistant,
        base_url: str,
        username: str | None,
        password: str | None,
        status_path: str,
    ) -> None:
        self._session = async_get_clientsession(hass)
        self._base_url = base_url.rstrip("/")
        self._status_path = status_path if status_path.startswith("/") else f"/{status_path}"
        self._username = username or None
        self._password = password or None
        self._id_token: str | None = None
        self._token_url = "https://api.nexblue.com/accounts/get_token"

    @property
    def status_url(self) -> str:
        """Return full status URL."""
        return f"{self._base_url}{self._status_path}"

    @staticmethod
    def _extract_token(data: dict[str, Any]) -> str | None:
        """Extract token from common Nexblue/Cognito response formats."""
        if isinstance(data.get("IdToken"), str):
            return data["IdToken"]
        if isinstance(data.get("id_token"), str):
            return data["id_token"]
        if isinstance(data.get("access_token"), str):
            return data["access_token"]
        if isinstance(data.get("token"), str):
            return data["token"]

        auth_result = data.get("AuthenticationResult")
        if isinstance(auth_result, dict) and isinstance(auth_result.get("IdToken"), str):
            return auth_result["IdToken"]

        result = data.get("result")
        if isinstance(result, dict) and isinstance(result.get("IdToken"), str):
            return result["IdToken"]

        return None

    async def _async_get_id_token(self, force_refresh: bool = False) -> str | None:
        """Return token from account credentials when configured."""
        if not self._username or not self._password:
            return None

        if self._id_token and not force_refresh:
            return self._id_token

        headers = {"Accept": "application/json", "Content-Type": "application/json"}

        # Nexblue flow in this integration uses MD5 password format only.
        is_md5_input = (
            len(self._password) == 32
            and all(ch in "0123456789abcdefABCDEF" for ch in self._password)
        )
        password_candidates: list[str] = [
            self._password.lower()
            if is_md5_input
            else hashlib.md5(self._password.encode("utf-8")).hexdigest()
        ]

        last_auth_error: Exception | None = None

        for password_candidate in password_candidates:
            payload = {"username": self._username, "password": password_candidate}

            try:
                async with self._session.post(
                    self._token_url,
                    headers=headers,
                    json=payload,
                    timeout=15,
                ) as response:
                    response.raise_for_status()
                    data = await response.json(content_type=None)
                    if not isinstance(data, dict):
                        raise ValueError("Unexpected token response format")

                    token = self._extract_token(data)
                    if not token or not isinstance(token, str):
                        raise ValueError("Token missing in login response")

                    self._id_token = token
                    return token
            except ClientResponseError as err:
                if err.status in (400, 401, 403):
                    last_auth_error = err
                    continue
                raise NexblueLoadCannotConnectError(f"Token request failed: {err}") from err
            except ClientError as err:
                raise NexblueLoadCannotConnectError(f"Token request failed: {err}") from err

        if last_auth_error is not None:
            raise NexblueLoadInvalidAuthError("Invalid Nexblue credentials") from last_auth_error

        raise NexblueLoadInvalidAuthError("Invalid Nexblue credentials")

    async def async_authenticate(self) -> str:
        """Validate username/password and return an ID token."""
        token = await self._async_get_id_token(force_refresh=True)
        if not token:
            raise NexblueLoadInvalidAuthError("Invalid Nexblue credentials")
        return token

    async def _async_request_status(self, auth_headers: dict[str, str]) -> dict[str, Any]:
        """Call the status endpoint and parse JSON payload."""
        async with self._session.get(self.status_url, headers=auth_headers, timeout=15) as response:
            response.raise_for_status()
            data = await response.json(content_type=None)
            if not isinstance(data, dict):
                raise ValueError("Expected JSON object from load balancer API")
            return data

    async def async_get_status(self) -> dict[str, Any]:
        """Fetch latest status payload."""
        headers: dict[str, str] = {"Accept": "application/json"}
        id_token = await self._async_get_id_token()
        if not id_token:
            raise NexblueLoadInvalidAuthError("Invalid Nexblue credentials")
        headers["Authorization"] = f"Bearer {id_token}"

        try:
            return await self._async_request_status(headers)
        except ClientResponseError as err:
            # If cloud token expired, refresh token once and retry.
            if err.status == 401 and self._username and self._password:
                LOGGER.debug("Received 401; refreshing Nexblue token and retrying once")
                self._id_token = None
                refreshed_token = await self._async_get_id_token(force_refresh=True)
                retry_headers = {"Accept": "application/json"}
                if refreshed_token:
                    retry_headers["Authorization"] = f"Bearer {refreshed_token}"
                return await self._async_request_status(retry_headers)

            if err.status in (401, 403):
                raise NexblueLoadInvalidAuthError("Unauthorized when calling status endpoint") from err
            raise NexblueLoadCannotConnectError(f"API request failed: {err}") from err
        except ClientError as err:
            raise NexblueLoadCannotConnectError(f"API request failed: {err}") from err
