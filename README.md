# Nexblue Load for Home Assistant (Template)

Basmall for a Home Assistant custom integration that reads data from a Nexblue load balancer and exposes house power sensors.

## What you get

- Config flow in Home Assistant UI
- Polling from your load balancer API
- Sensors for house power, grid import/export and energy
- Easy-to-edit API endpoint mappings

## Folder placement

Copy `custom_components/nexblue_load` into your Home Assistant config directory under:

`custom_components/nexblue_load`

## Setup

1. Restart Home Assistant.
2. Go to **Settings -> Devices & services -> Add integration**.
3. Search for **Nexblue Load**.
4. Enter:
  - Base URL, for example: `https://api.nexblue.com`
  - Status path:
    - Leave default value to auto-discover ZEN ID
    - Or set manually, for example: `/chargers/command/<ZEN_ID>/detector_status`
  - Nexblue username/password
  - Password should be the hashed value from Nexblue app/web login flow
5. If multiple devices are discovered, choose the correct one in the next setup step.

## How to get hashed password (required)

1. Open Nexblue web portal and log in.
2. Open browser developer tools with F12.
3. Go to the **Network** tab.
4. Find the request named `get_token`.
5. Open the request payload/body and copy the `password` value.
6. Paste that copied hashed value into the Home Assistant integration password field.

If you use plain text password in Home Assistant, login may fail with `invalid_auth`.

## Nexblue cloud token flow (Issue #115 style)

If you use Nexblue cloud auth, set:

- Base URL: `https://api.nexblue.com`
- Status path: keep default for auto-discovery, or set `/chargers/command/<ZEN_ID>/detector_status`
- Nexblue username/password in config flow

The integration will then:

1. Request token from `POST https://api.nexblue.com/accounts/get_token`
2. Try password exactly as entered, then retry once with MD5(password)
3. Use `Authorization: Bearer <IdToken>` on status requests
4. Automatically refresh by re-login on `401` once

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