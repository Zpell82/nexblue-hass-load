"""Constants for Nexblue Load integration."""

DOMAIN = "nexblue_load"

CONF_BASE_URL = "base_url"
CONF_API_KEY = "api_key"
CONF_USERNAME = "username"
CONF_PASSWORD = "password"
CONF_STATUS_PATH = "status_path"
CONF_SCAN_INTERVAL = "scan_interval"

DEFAULT_NAME = "Nexblue Load"
DEFAULT_BASE_URL = "https://api.nexblue.com"
DEFAULT_STATUS_PATH = "/api/v1/loadbalancer/status"
DEFAULT_SCAN_INTERVAL = 15

PLATFORMS = ["sensor"]
