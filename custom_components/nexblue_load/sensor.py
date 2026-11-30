"""Sensor platform for Nexblue Load."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.sensor import SensorEntity, SensorEntityDescription
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    UnitOfElectricCurrent,
    UnitOfElectricPotential,
    UnitOfEnergy,
    UnitOfPower,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import NexblueLoadDataUpdateCoordinator


def _deep_get(data: dict[str, Any], key_path: str) -> Any:
    """Get nested value from key path, for example 'meter.house_power_w'."""
    current: Any = data
    for part in key_path.split("."):
        if not isinstance(current, dict) or part not in current:
            return None
        current = current[part]
    return current


def _first_existing(data: dict[str, Any], candidates: tuple[str, ...]) -> Any:
    """Return first value that exists among candidate key paths."""
    for path in candidates:
        value = _deep_get(data, path)
        if value is not None:
            return value
    return None


@dataclass(frozen=True, kw_only=True)
class NexblueSensorEntityDescription(SensorEntityDescription):
    """Nexblue sensor entity description."""

    value_fn: Callable[[dict[str, Any]], Any]


SENSOR_DESCRIPTIONS: tuple[NexblueSensorEntityDescription, ...] = (
    NexblueSensorEntityDescription(
        key="house_power",
        translation_key="house_power",
        name="House Power",
        native_unit_of_measurement=UnitOfPower.WATT,
        value_fn=lambda data: _first_existing(
            data,
            (
                "house_power_w",
                "total_power_w",
                "power_w",
                "house.power_w",
                "meter.house_power_w",
            ),
        ),
    ),
    NexblueSensorEntityDescription(
        key="grid_import_power",
        translation_key="grid_import_power",
        name="Grid Import Power",
        native_unit_of_measurement=UnitOfPower.WATT,
        value_fn=lambda data: _first_existing(
            data,
            ("grid_import_w", "import_w", "grid.import_w", "meter.grid_import_w"),
        ),
    ),
    NexblueSensorEntityDescription(
        key="grid_export_power",
        translation_key="grid_export_power",
        name="Grid Export Power",
        native_unit_of_measurement=UnitOfPower.WATT,
        value_fn=lambda data: _first_existing(
            data,
            ("grid_export_w", "export_w", "grid.export_w", "meter.grid_export_w"),
        ),
    ),
    NexblueSensorEntityDescription(
        key="energy_today",
        translation_key="energy_today",
        name="Energy Today",
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        value_fn=lambda data: _first_existing(
            data,
            ("energy_today_kwh", "today_kwh", "energy.today_kwh"),
        ),
    ),
    NexblueSensorEntityDescription(
        key="energy_total",
        translation_key="energy_total",
        name="Energy Total",
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        value_fn=lambda data: _first_existing(
            data,
            ("energy_total_kwh", "total_kwh", "energy.total_kwh"),
        ),
    ),
    NexblueSensorEntityDescription(
        key="line_voltage",
        translation_key="line_voltage",
        name="Line Voltage",
        native_unit_of_measurement=UnitOfElectricPotential.VOLT,
        value_fn=lambda data: _first_existing(
            data,
            ("line_voltage_v", "voltage_v", "grid.voltage_v"),
        ),
    ),
    NexblueSensorEntityDescription(
        key="line_current",
        translation_key="line_current",
        name="Line Current",
        native_unit_of_measurement=UnitOfElectricCurrent.AMPERE,
        value_fn=lambda data: _first_existing(
            data,
            ("line_current_a", "current_a", "grid.current_a"),
        ),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Nexblue sensors from config entry."""
    coordinator: NexblueLoadDataUpdateCoordinator = hass.data[DOMAIN][config_entry.entry_id][
        "coordinator"
    ]

    entities = [
        NexblueLoadSensor(coordinator=coordinator, config_entry=config_entry, description=description)
        for description in SENSOR_DESCRIPTIONS
    ]
    async_add_entities(entities)


class NexblueLoadSensor(CoordinatorEntity[NexblueLoadDataUpdateCoordinator], SensorEntity):
    """Representation of a Nexblue Load sensor."""

    entity_description: NexblueSensorEntityDescription
    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: NexblueLoadDataUpdateCoordinator,
        config_entry: ConfigEntry,
        description: NexblueSensorEntityDescription,
    ) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_unique_id = f"{config_entry.entry_id}_{description.key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, config_entry.entry_id)},
            name=config_entry.title,
            manufacturer="Nexblue",
            model="Load Balancer",
        )

    @property
    def native_value(self) -> Any:
        """Return the state from latest API data."""
        data = self.coordinator.data or {}
        return self.entity_description.value_fn(data)
