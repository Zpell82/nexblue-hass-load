"""Data coordinator for Nexblue Load integration."""

from __future__ import annotations

from datetime import timedelta
import logging
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import NexblueLoadApiClient
from .const import DOMAIN

LOGGER = logging.getLogger(__name__)


class NexblueLoadDataUpdateCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Class to manage fetching Nexblue load balancer data."""

    def __init__(
        self,
        hass: HomeAssistant,
        api: NexblueLoadApiClient,
        update_interval_seconds: int,
    ) -> None:
        super().__init__(
            hass,
            logger=LOGGER,
            name=DOMAIN,
            update_interval=timedelta(seconds=update_interval_seconds),
        )
        self.api = api

    async def _async_update_data(self) -> dict[str, Any]:
        """Fetch data from API endpoint."""
        try:
            return await self.api.async_get_status()
        except Exception as err:
            raise UpdateFailed(f"Could not update load balancer data: {err}") from err
