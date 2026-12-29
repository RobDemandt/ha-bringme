"""Constants for the Bringme integration."""

from __future__ import annotations

DOMAIN = "bringme"

BASE_URL = "https://app.bringme.com"
LOGIN_URL = f"{BASE_URL}/login"
COOKIE_DOMAIN = "bringme.com"

CONF_EMAIL = "email"
CONF_CODE = "code"
CONF_COOKIES = "cookies"
CONF_ORGANISATION_ID = "organisation_id"
CONF_BOX_NAME = "box_name"
CONF_SCAN_INTERVAL = "scan_interval"

DEFAULT_SCAN_INTERVAL = 300  # 5 minutes
MIN_SCAN_INTERVAL = 60
MAX_SCAN_INTERVAL = 3600

EVENT_PARCEL_DEPOSITED = f"{DOMAIN}_parcel_deposited"
EVENT_PARCEL_PICKED_UP = f"{DOMAIN}_parcel_picked_up"

SERVICE_GET_PICKUP_CODE = "get_pickup_code"
ATTR_CONFIG_ENTRY_ID = "config_entry_id"
ATTR_REFRESH = "refresh"

# Bringme Livewire component names
LW_COMPONENT_LOGIN = "authentication.user-login"
LW_COMPONENT_DELIVERIES = "bringme.deliveries"
LW_COMPONENT_QR_CODE = "bringme.bringme-qr-code-component"

# Known Bringme delivery statuses
STATUS_READY_FOR_PICKUP = "ReadyForPickup"
