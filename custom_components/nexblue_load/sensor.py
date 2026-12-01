"""Sensor platform for Nexblue Load."""

from __future__ import annotations

from datetime import datetime
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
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
from homeassistant.helpers.restore_state import RestoreEntity
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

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


def _as_float(value: Any) -> float | None:
    """Convert value to float if possible."""
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _kw_to_w(value_kw: Any) -> float | None:
    """Convert kW value to W."""
    number = _as_float(value_kw)
    if number is None:
        return None
    return round(number * 1000.0, 2)


def _w_to_kw(value_w: Any) -> float | None:
    """Convert W value to kW."""
    number = _as_float(value_w)
    if number is None:
        return None
    return round(number / 1000.0, 3)


def _average_list(values: Any, *, absolute: bool = False) -> float | None:
    """Return average from numeric list values."""
    if not isinstance(values, list) or not values:
        return None
    numeric = [_as_float(v) for v in values]
    filtered = [v for v in numeric if v is not None]
    if not filtered:
        return None
    if absolute:
        filtered = [abs(v) for v in filtered]
    return round(sum(filtered) / len(filtered), 2)


def _phase_value(values: Any, index: int, *, absolute: bool = False) -> float | None:
    """Return one phase value from list."""
    if not isinstance(values, list) or len(values) <= index:
        return None
    number = _as_float(values[index])
    if number is None:
        return None
    if absolute:
        number = abs(number)
    return round(number, 2)


def _normalize_energy_kwh(value: Any) -> float | None:
    """Normalize energy values to kWh.

    Some endpoints return Wh-like magnitudes for day counters; convert when values
    are unrealistically large for kWh.
    """
    number = _as_float(value)
    if number is None:
        return None
    number = abs(number)
    if number > 10000:
        number = number / 1000.0
    return round(number, 3)


def _latest_day_log_value(data: dict[str, Any], metric: str) -> float | None:
    """Return latest timestamped metric from detector day log payload.

    The API may include historical cumulative-like spikes in the same payload.
    Using the newest timestamped value avoids summing incompatible entries.
    """
    day_log = _first_existing(data, ("day_static_log",))
    if not isinstance(day_log, dict):
        return None
    rows = day_log.get("result")
    if not isinstance(rows, list):
        return None

    latest_timestamp: int | float | None = None
    latest_value: float | None = None

    for row in rows:
        if not isinstance(row, dict):
            continue

        ts = _as_float(row.get("timestamp"))
        if ts is None:
            continue

        value = _as_float(row.get(metric))
        if value is None:
            continue

        if latest_timestamp is None or ts > latest_timestamp:
            latest_timestamp = ts
            latest_value = value

    if latest_value is not None:
        return _normalize_energy_kwh(latest_value)

    # Fallback when timestamp is missing in all rows.
    fallback_value: float | None = None
    for row in rows:
        if not isinstance(row, dict):
            continue
        value = _as_float(row.get(metric))
        if value is None:
            continue
        fallback_value = value

    return _normalize_energy_kwh(fallback_value)


def _latest_day_log_value_from_candidates(
    data: dict[str, Any],
    metrics: tuple[str, ...],
) -> float | None:
    """Return latest timestamped value from day log using metric candidates."""
    day_log = _first_existing(data, ("day_static_log",))
    if not isinstance(day_log, dict):
        return None

    rows = day_log.get("result")
    if not isinstance(rows, list):
        return None

    latest_timestamp: int | float | None = None
    latest_value: float | None = None

    for row in rows:
        if not isinstance(row, dict):
            continue

        ts = _as_float(row.get("timestamp"))
        if ts is None:
            continue

        value: float | None = None
        for metric in metrics:
            value = _as_float(row.get(metric))
            if value is not None:
                break

        if value is None:
            continue

        if latest_timestamp is None or ts > latest_timestamp:
            latest_timestamp = ts
            latest_value = value

    if latest_value is not None:
        return _normalize_energy_kwh(latest_value)

    # Fallback when timestamp is missing in all rows.
    fallback_value: float | None = None
    for row in rows:
        if not isinstance(row, dict):
            continue
        for metric in metrics:
            value = _as_float(row.get(metric))
            if value is not None:
                fallback_value = value

    return _normalize_energy_kwh(fallback_value)


def _energy_today_from_day_static_log(data: dict[str, Any]) -> float | None:
    """Calculate today's energy from detector day log payload."""
    return _latest_day_log_value(data, "energy")

def _solar_energy_today_from_day_static_log(data: dict[str, Any]) -> float | None:
    """Calculate today's solar stage energy from detector day log payload."""
    return _latest_day_log_value(data, "stage_solar_energy")


def _detector_power_w(data: dict[str, Any]) -> float | None:
    """Return detector power in W from kW field."""
    return _kw_to_w(_first_existing(data, ("power_usage", "detector.power_usage")))


def _house_power_kw(data: dict[str, Any]) -> float | None:
    """Return house power in kW from available payload fields."""
    from_kw = _first_existing(
        data,
        (
            "house_power_kw",
            "total_power_kw",
            "power_kw",
            "house.power_kw",
            "meter.house_power_kw",
            "power_usage",
        ),
    )
    value_kw = _as_float(from_kw)
    if value_kw is not None:
        return round(value_kw, 3)

    from_w = _first_existing(
        data,
        (
            "house_power_w",
            "total_power_w",
            "power_w",
            "house.power_w",
            "meter.house_power_w",
        ),
    )
    return _w_to_kw(from_w)


def _grid_import_w(data: dict[str, Any]) -> float | None:
    """Map signed detector power to import power."""
    power = _detector_power_w(data)
    if power is None:
        return None
    return round(max(power, 0.0), 2)


def _grid_export_w(data: dict[str, Any]) -> float | None:
    """Map signed detector power to export power."""
    power = _detector_power_w(data)
    if power is None:
        return None
    return round(max(-power, 0.0), 2)


def _available_power_kw(data: dict[str, Any]) -> float | None:
    """Return available capacity in kW."""
    value = _first_existing(
        data,
        (
            "available_power",
            "available_power_kw",
            "detector.available_power",
            "grid.available_power_kw",
        ),
    )
    number = _as_float(value)
    if number is None:
        return None
    return round(number, 3)


def _solar_available_power_kw(data: dict[str, Any]) -> float | None:
    """Return available solar capacity in kW."""
    value = _first_existing(
        data,
        (
            "solar_available_power",
            "solar_available_power_kw",
            "detector.solar_available_power",
            "solar.available_power_kw",
        ),
    )
    number = _as_float(value)
    if number is None:
        return None
    return round(number, 3)


ENERGY_TODAY_KEYS: tuple[str, ...] = (
    "energy_today_kwh",
    "today_kwh",
    "energy.today_kwh",
    "today_energy",
    "daily_energy",
    "day_energy",
)

SOLAR_ENERGY_TODAY_KEYS: tuple[str, ...] = (
    "solar_today_energy",
    "solar_energy_today",
    "energy.solar_today_kwh",
)

ENERGY_TOTAL_LOG_KEYS: tuple[str, ...] = (
    "total_energy",
    "energy_total",
    "lifetime_energy",
)

SOLAR_ENERGY_TOTAL_LOG_KEYS: tuple[str, ...] = (
    "stage_solar_total_energy",
    "solar_total_energy",
    "pv_total_energy",
    "solar_energy_total",
)


def _normalized_energy_from_candidates(
    data: dict[str, Any],
    candidates: tuple[str, ...],
) -> float | None:
    """Return normalized kWh using first matching candidate key."""
    return _normalize_energy_kwh(_first_existing(data, candidates))


@dataclass(frozen=True, kw_only=True)
class NexblueSensorEntityDescription(SensorEntityDescription):
    """Nexblue sensor entity description."""

    value_fn: Callable[[dict[str, Any]], Any]


SENSOR_DESCRIPTIONS: tuple[NexblueSensorEntityDescription, ...] = (
    NexblueSensorEntityDescription(
        key="house_power",
        translation_key="house_power",
        name="House Power",
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfPower.KILO_WATT,
        value_fn=lambda data: _house_power_kw(data),
    ),
    NexblueSensorEntityDescription(
        key="grid_import_power",
        translation_key="grid_import_power",
        name="Grid Import Power",
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfPower.WATT,
        value_fn=lambda data: _first_existing(
            data,
            ("grid_import_w", "import_w", "grid.import_w", "meter.grid_import_w"),
        )
        or _grid_import_w(data),
    ),
    NexblueSensorEntityDescription(
        key="grid_export_power",
        translation_key="grid_export_power",
        name="Grid Export Power",
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfPower.WATT,
        value_fn=lambda data: _first_existing(
            data,
            ("grid_export_w", "export_w", "grid.export_w", "meter.grid_export_w"),
        )
        or _grid_export_w(data),
    ),
    NexblueSensorEntityDescription(
        key="available_power",
        translation_key="available_power",
        name="Available Power",
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfPower.KILO_WATT,
        value_fn=lambda data: _available_power_kw(data),
    ),
    NexblueSensorEntityDescription(
        key="solar_available_power",
        translation_key="solar_available_power",
        name="Solar Available Power",
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfPower.KILO_WATT,
        value_fn=lambda data: _solar_available_power_kw(data),
    ),
    NexblueSensorEntityDescription(
        key="energy_today",
        translation_key="energy_today",
        name="Energy Today",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        value_fn=lambda data: _energy_today_from_day_static_log(data)
        or _normalized_energy_from_candidates(data, ENERGY_TODAY_KEYS),
    ),
    NexblueSensorEntityDescription(
        key="solar_energy_today",
        translation_key="solar_energy_today",
        name="Solar Energy Today",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        value_fn=lambda data: _solar_energy_today_from_day_static_log(data)
        or _normalized_energy_from_candidates(data, SOLAR_ENERGY_TODAY_KEYS),
    ),
    NexblueSensorEntityDescription(
        key="energy_total",
        translation_key="energy_total",
        name="Energy Total",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        value_fn=lambda data: _latest_day_log_value_from_candidates(data, ENERGY_TOTAL_LOG_KEYS),
    ),
    NexblueSensorEntityDescription(
        key="solar_energy_total",
        translation_key="solar_energy_total",
        name="Solar Energy Total",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        value_fn=lambda data: _latest_day_log_value_from_candidates(data, SOLAR_ENERGY_TOTAL_LOG_KEYS),
    ),
    NexblueSensorEntityDescription(
        key="line_voltage",
        translation_key="line_voltage",
        name="Line Voltage",
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfElectricPotential.VOLT,
        value_fn=lambda data: _first_existing(
            data,
            ("line_voltage_v", "voltage_v", "grid.voltage_v"),
        )
        or _average_list(_first_existing(data, ("voltage", "detector.voltage"))),
    ),
    NexblueSensorEntityDescription(
        key="line_current",
        translation_key="line_current",
        name="Line Current",
        device_class=SensorDeviceClass.CURRENT,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfElectricCurrent.AMPERE,
        value_fn=lambda data: _first_existing(
            data,
            ("line_current_a", "current_a", "grid.current_a"),
        )
        or _average_list(_first_existing(data, ("current", "detector.current")), absolute=True),
    ),
    NexblueSensorEntityDescription(
        key="line_current_l1",
        translation_key="line_current_l1",
        name="Line Current L1",
        device_class=SensorDeviceClass.CURRENT,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfElectricCurrent.AMPERE,
        value_fn=lambda data: _phase_value(
            _first_existing(data, ("current", "detector.current")),
            0,
            absolute=True,
        ),
    ),
    NexblueSensorEntityDescription(
        key="line_current_l2",
        translation_key="line_current_l2",
        name="Line Current L2",
        device_class=SensorDeviceClass.CURRENT,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfElectricCurrent.AMPERE,
        value_fn=lambda data: _phase_value(
            _first_existing(data, ("current", "detector.current")),
            1,
            absolute=True,
        ),
    ),
    NexblueSensorEntityDescription(
        key="line_current_l3",
        translation_key="line_current_l3",
        name="Line Current L3",
        device_class=SensorDeviceClass.CURRENT,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfElectricCurrent.AMPERE,
        value_fn=lambda data: _phase_value(
            _first_existing(data, ("current", "detector.current")),
            2,
            absolute=True,
        ),
    ),
    NexblueSensorEntityDescription(
        key="solar_current",
        translation_key="solar_current",
        name="Solar Current",
        device_class=SensorDeviceClass.CURRENT,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfElectricCurrent.AMPERE,
        value_fn=lambda data: _average_list(
            _first_existing(data, ("solar_current", "detector.solar_current")),
            absolute=True,
        ),
    ),
    NexblueSensorEntityDescription(
        key="solar_current_l1",
        translation_key="solar_current_l1",
        name="Solar Current L1",
        device_class=SensorDeviceClass.CURRENT,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfElectricCurrent.AMPERE,
        value_fn=lambda data: _phase_value(
            _first_existing(data, ("solar_current", "detector.solar_current")),
            0,
            absolute=True,
        ),
    ),
    NexblueSensorEntityDescription(
        key="solar_current_l2",
        translation_key="solar_current_l2",
        name="Solar Current L2",
        device_class=SensorDeviceClass.CURRENT,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfElectricCurrent.AMPERE,
        value_fn=lambda data: _phase_value(
            _first_existing(data, ("solar_current", "detector.solar_current")),
            1,
            absolute=True,
        ),
    ),
    NexblueSensorEntityDescription(
        key="solar_current_l3",
        translation_key="solar_current_l3",
        name="Solar Current L3",
        device_class=SensorDeviceClass.CURRENT,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfElectricCurrent.AMPERE,
        value_fn=lambda data: _phase_value(
            _first_existing(data, ("solar_current", "detector.solar_current")),
            2,
            absolute=True,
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


class NexblueLoadSensor(
    CoordinatorEntity[NexblueLoadDataUpdateCoordinator],
    SensorEntity,
    RestoreEntity,
):
    """Representation of a Nexblue Load sensor."""

    entity_description: NexblueSensorEntityDescription
    _attr_has_entity_name = True
    _LIFETIME_KEYS = {"energy_total", "solar_energy_total"}
    _TODAY_KEYS = {"energy_today", "solar_energy_today"}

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
        self._lifetime_max_seen: float | None = None

    async def async_added_to_hass(self) -> None:
        """Restore last known state to keep lifetime counters monotonic after restart."""
        await super().async_added_to_hass()

        if self.entity_description.key not in self._LIFETIME_KEYS:
            return

        last_state = await self.async_get_last_state()
        if last_state is None:
            return

        restored_value = _as_float(last_state.state)
        if restored_value is not None:
            self._lifetime_max_seen = round(restored_value, 3)

    @property
    def native_value(self) -> Any:
        """Return the state from latest API data."""
        data = self.coordinator.data or {}
        value = self.entity_description.value_fn(data)

        # Some devices occasionally report lower lifetime totals; clamp to the
        # highest observed value to preserve total_increasing semantics.
        if self.entity_description.key in self._LIFETIME_KEYS:
            numeric_value = _as_float(value)
            if numeric_value is None:
                return value

            if self._lifetime_max_seen is None or numeric_value > self._lifetime_max_seen:
                self._lifetime_max_seen = numeric_value

            return round(self._lifetime_max_seen, 3)

        return value

    @property
    def last_reset(self) -> datetime | None:
        """Return local midnight reset point for daily total sensors."""
        if self.entity_description.key in self._TODAY_KEYS:
            return dt_util.start_of_local_day()
        return None
