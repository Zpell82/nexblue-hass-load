# Nexblue Load for Home Assistant (Template)

Basmall for a Home Assistant custom integration that reads data from a Nexblue load balancer and exposes house power sensors.

## What you get

- Config flow in Home Assistant UI
- Polling from your load balancer API
- Sensors for house power, grid import/export and energy
- Easy-to-edit API endpoint and key mappings

## Folder placement

Copy `custom_components/nexblue_load` into your Home Assistant config directory under:

`custom_components/nexblue_load`

## Setup

1. Restart Home Assistant.
2. Go to **Settings -> Devices & services -> Add integration**.
3. Search for **Nexblue Load**.
4. Enter:
   - Base URL, for example: `http://192.168.1.50`
   - API key (if required)
   - Status path, for example: `/api/v1/loadbalancer/status`

## API payload mapping

The integration tries multiple common JSON keys. If your payload uses different names,
update key paths in `custom_components/nexblue_load/sensor.py`.

Example payload:

```json
{
  "house_power_w": 5230,
  "grid_import_w": 1800,
  "grid_export_w": 0,
  "energy_today_kwh": 24.3,
  "energy_total_kwh": 4312.5
}
```

## Notes

- This is a safe starter template, not a finished official integration.
- If you share your exact Nexblue JSON response, entity mapping can be finalized quickly.