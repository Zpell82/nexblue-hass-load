"""API client for Nexblue load balancer."""

from __future__ import annotations

from datetime import timedelta
import hashlib
import logging
import re
from typing import Any

from aiohttp import ClientError, ClientResponseError

from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.util import dt as dt_util

LOGGER = logging.getLogger(__name__)


class NexblueLoadApiError(Exception):
    """Base exception for Nexblue API errors."""


class NexblueLoadInvalidAuthError(NexblueLoadApiError):
    """Raised when authentication fails."""


class NexblueLoadCannotConnectError(NexblueLoadApiError):
    """Raised when API cannot be reached."""


class NexblueLoadDiscoveryError(NexblueLoadApiError):
    """Raised when automatic device discovery fails."""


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
        self._token_payload: dict[str, Any] = {}
        self._token_url = "https://api.nexblue.com/accounts/get_token"

    @property
    def status_url(self) -> str:
        """Return full status URL."""
        return f"{self._base_url}{self._status_path}"

    def _extract_detector_id_from_status_path(self) -> str | None:
        """Extract detector/charger identifier from configured status path."""
        match = re.search(r"/chargers/command/([^/]+)/detector_status", self._status_path)
        if match:
            return match.group(1)

        match = re.search(r"/detector/([^/]+)/", self._status_path)
        if match:
            return match.group(1)

        return None

    async def _async_get_day_static_log(
        self,
        detector_id: str,
        auth_headers: dict[str, str],
    ) -> dict[str, Any] | None:
        """Fetch daily detector energy log for better energy-today accuracy."""
        now_local = dt_util.now()
        start_local = now_local.replace(hour=0, minute=0, second=0, microsecond=0)
        end_local = start_local + timedelta(days=1)

        payload = {
            "start_timestamp": int(start_local.timestamp()),
            "end_timestamp": int(end_local.timestamp()),
        }
        day_log_url = f"{self._base_url}/detector/{detector_id}/get_day_static_log"

        async with self._session.post(
            day_log_url,
            headers=auth_headers,
            json=payload,
            timeout=15,
        ) as response:
            response.raise_for_status()
            data = await response.json(content_type=None)
            if isinstance(data, dict):
                return data
            return None

    async def _async_get_monthly_static_log(
        self,
        detector_id: str,
        auth_headers: dict[str, str],
    ) -> dict[str, Any] | None:
        """Fetch monthly detector energy log for month-level counters."""
        now_local = dt_util.now()
        payload = {
            "year": now_local.year,
            "month": now_local.month,
        }
        monthly_log_url = f"{self._base_url}/detector/{detector_id}/get_monthly_static_log"

        async with self._session.post(
            monthly_log_url,
            headers=auth_headers,
            json=payload,
            timeout=15,
        ) as response:
            response.raise_for_status()
            data = await response.json(content_type=None)
            if isinstance(data, dict):
                return data
            return None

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

        # Try exactly what user entered first, then MD5 fallback.
        password_candidates: list[str] = [self._password]
        md5_candidate = hashlib.md5(self._password.encode("utf-8")).hexdigest()
        if md5_candidate.lower() != self._password.lower():
            password_candidates.append(md5_candidate)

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
                    self._token_payload = data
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

    @property
    def status_path(self) -> str:
        """Return configured status path."""
        return self._status_path

    async def async_resolve_status_path(self) -> str:
        """Resolve status path, auto-discovering device identifier when needed."""
        candidates = await self.async_discover_status_candidates()
        if len(candidates) == 1:
            self._status_path = next(iter(candidates))
            return self._status_path

        self._status_path = next(iter(candidates))
        return self._status_path

    async def async_discover_status_candidates(self) -> dict[str, str]:
        """Discover valid detector_status paths and labels."""
        placeholder = "REPLACE_WITH_ZEN_ID"
        if placeholder not in self._status_path:
            return {self._status_path: self._status_path}

        token = await self.async_authenticate()
        headers = {"Accept": "application/json", "Authorization": f"Bearer {token}"}

        candidate_map: dict[str, str] = {}

        for key in ("device_id", "charger_id", "id", "id_tag"):
            value = self._token_payload.get(key)
            if isinstance(value, str) and value:
                candidate_map.setdefault(value, value)

        try:
            async with self._session.get(
                f"{self._base_url}/chargers/list",
                headers=headers,
                timeout=15,
            ) as response:
                if response.status < 400:
                    payload = await response.json(content_type=None)
                    items: list[Any] = []
                    if isinstance(payload, list):
                        items = payload
                    elif isinstance(payload, dict):
                        for key in ("items", "data", "chargers", "result"):
                            value = payload.get(key)
                            if isinstance(value, list):
                                items = value
                                break

                    for item in items:
                        if not isinstance(item, dict):
                            continue

                        label = (
                            item.get("name")
                            or item.get("charger_name")
                            or item.get("alias")
                            or item.get("serial_number")
                            or item.get("serial")
                        )

                        for key in (
                            "id",
                            "charger_id",
                            "chargerId",
                            "device_id",
                            "deviceId",
                            "serial_number",
                            "serial",
                            "sn",
                        ):
                            value = item.get(key)
                            if isinstance(value, str) and value:
                                candidate_map.setdefault(value, str(label or value))
        except ClientError:
            pass

        # Detector list is the reliable source for ZEN serials on some accounts.
        try:
            async with self._session.get(
                f"{self._base_url}/detector/list",
                headers=headers,
                timeout=15,
            ) as response:
                if response.status < 400:
                    payload = await response.json(content_type=None)
                    detectors: list[Any] = []
                    if isinstance(payload, dict):
                        value = payload.get("detector_list")
                        if isinstance(value, list):
                            detectors = value

                    for detector in detectors:
                        if not isinstance(detector, dict):
                            continue
                        serial = detector.get("serial_number")
                        if not isinstance(serial, str) or not serial:
                            continue
                        label = detector.get("name") or serial
                        candidate_map.setdefault(serial, str(label))
        except ClientError:
            pass

        valid_candidates: dict[str, str] = {}
        for candidate_id, label in candidate_map.items():
            candidate_path = f"/chargers/command/{candidate_id}/detector_status"
            candidate_headers = {
                "Accept": "application/json",
                "Authorization": f"Bearer {token}",
            }
            accepted = False
            try:
                async with self._session.get(
                    f"{self._base_url}{candidate_path}",
                    headers=candidate_headers,
                    timeout=15,
                ) as response:
                    payload = await response.json(content_type=None)
                    if response.status < 400 and isinstance(payload, dict):
                        accepted = True
                    # Device can be offline but still be a valid id (timeout response).
                    elif (
                        response.status == 400
                        and isinstance(payload, dict)
                        and payload.get("code") == 2101
                    ):
                        accepted = True
            except ClientError:
                pass

            if not accepted:
                # Fallback verification for offline devices.
                try:
                    day_log = await self._async_get_day_static_log(candidate_id, candidate_headers)
                    if isinstance(day_log, dict):
                        accepted = True
                except Exception:  # noqa: BLE001
                    accepted = False

            if accepted:
                display_name = label if label != candidate_id else candidate_id
                valid_candidates[candidate_path] = f"{display_name} ({candidate_id})"

        if not valid_candidates:
            raise NexblueLoadDiscoveryError(
                "Could not auto-discover ZEN ID. Set status path manually."
            )

        return valid_candidates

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
            status_data = await self._async_request_status(headers)
            detector_id = self._extract_detector_id_from_status_path()
            if detector_id:
                try:
                    day_log = await self._async_get_day_static_log(detector_id, headers)
                    if day_log is not None:
                        status_data["day_static_log"] = day_log
                except Exception as err:  # noqa: BLE001
                    LOGGER.debug("Could not fetch day static log: %s", err)

                try:
                    monthly_log = await self._async_get_monthly_static_log(detector_id, headers)
                    if monthly_log is not None:
                        status_data["monthly_static_log"] = monthly_log
                except Exception as err:  # noqa: BLE001
                    LOGGER.debug("Could not fetch monthly static log: %s", err)

            return status_data
        except ClientResponseError as err:
            # If cloud token expired, refresh token once and retry.
            if err.status == 401 and self._username and self._password:
                LOGGER.debug("Received 401; refreshing Nexblue token and retrying once")
                self._id_token = None
                refreshed_token = await self._async_get_id_token(force_refresh=True)
                retry_headers = {"Accept": "application/json"}
                if refreshed_token:
                    retry_headers["Authorization"] = f"Bearer {refreshed_token}"
                status_data = await self._async_request_status(retry_headers)
                detector_id = self._extract_detector_id_from_status_path()
                if detector_id:
                    try:
                        day_log = await self._async_get_day_static_log(detector_id, retry_headers)
                        if day_log is not None:
                            status_data["day_static_log"] = day_log
                    except Exception as err:  # noqa: BLE001
                        LOGGER.debug("Could not fetch day static log after retry: %s", err)

                    try:
                        monthly_log = await self._async_get_monthly_static_log(
                            detector_id,
                            retry_headers,
                        )
                        if monthly_log is not None:
                            status_data["monthly_static_log"] = monthly_log
                    except Exception as err:  # noqa: BLE001
                        LOGGER.debug("Could not fetch monthly static log after retry: %s", err)
                return status_data

            if err.status in (401, 403):
                raise NexblueLoadInvalidAuthError("Unauthorized when calling status endpoint") from err
            raise NexblueLoadCannotConnectError(f"API request failed: {err}") from err
        except ClientError as err:
            raise NexblueLoadCannotConnectError(f"API request failed: {err}") from err
