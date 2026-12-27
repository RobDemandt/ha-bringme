"""Unit tests for the Bringme Livewire API parser and client."""

from __future__ import annotations

from http.cookies import SimpleCookie
import importlib.util
import json
from pathlib import Path
import sys
import types

import aiohttp
from yarl import URL


def _load_api_module():
    """Load bringme.api directly without importing homeassistant in __init__.py."""
    base = Path(__file__).resolve().parent.parent / "custom_components" / "bringme"
    pkg_name = "custom_components.bringme"
    if "custom_components" not in sys.modules:
        sys.modules["custom_components"] = types.ModuleType("custom_components")
    if pkg_name not in sys.modules:
        sys.modules[pkg_name] = types.ModuleType(pkg_name)

    for mod_name in ("const", "api"):
        full_name = f"{pkg_name}.{mod_name}"
        if full_name not in sys.modules:
            spec = importlib.util.spec_from_file_location(full_name, base / f"{mod_name}.py")
            assert spec is not None and spec.loader is not None
            mod = importlib.util.module_from_spec(spec)
            sys.modules[full_name] = mod
            spec.loader.exec_module(mod)
    return sys.modules[f"{pkg_name}.api"]


api = _load_api_module()


def test_unwrap_livewire_nested_arrays() -> None:
    """Verify recursive unwrapping of Livewire v3 synthesized array tuples."""
    payload = [
        {
            "items": [
                [
                    [
                        {"id": "parcel-1", "state": [{"status": "ReadyForPickup"}, {"s": "arr"}]},
                        {"s": "arr"},
                    ],
                ],
                {"s": "arr"},
            ],
            "nextCursor": None,
        },
        {"s": "arr"},
    ]
    unwrapped = api.unwrap_livewire(payload)
    assert unwrapped == {
        "items": [{"id": "parcel-1", "state": {"status": "ReadyForPickup"}}],
        "nextCursor": None,
    }


def test_parse_deliveries_snapshot() -> None:
    """Verify parsing of active and inactive deliveries from a synthetic snapshot."""
    snapshot_data = {
        "organisationId": "00000000-0000-0000-0000-000000000001",
        "includeHistory": False,
        "active": [
            {
                "items": [
                    [
                        [
                            {
                                "id": "00000000-0000-0000-0000-000000000010",
                                "lastEventTime": "2026-12-17T17:34:50.7498321",
                                "state": [
                                    {
                                        "status": "ReadyForPickup",
                                        "warningStatus": "None",
                                        "isCompleted": False,
                                    },
                                    {"s": "arr"},
                                ],
                                "boxName": "Example Apartments",
                                "otherParty": [
                                    {"id": "carrier-1", "fullName": "DHL"},
                                    {"s": "arr"},
                                ],
                                "description": None,
                                "pickupCode": None,
                                "manualPickupCode": None,
                                "isActive": True,
                                "userRole": "Receiver",
                                "compartmentId": "00000000-0000-0000-0000-000000000099",
                            },
                            {"s": "arr"},
                        ]
                    ],
                    {"s": "arr"},
                ],
                "nextCursor": None,
            },
            {"s": "arr"},
        ],
        "inactive": [{"items": None, "nextCursor": None}, {"s": "arr"}],
    }

    active, inactive = api.parse_deliveries_snapshot(snapshot_data)
    assert len(active) == 1
    assert len(inactive) == 0

    item = active[0]
    assert item.id == "00000000-0000-0000-0000-000000000010"
    assert item.box_name == "Example Apartments"
    assert item.carrier == "DHL"
    assert item.status == "ReadyForPickup"
    assert item.is_ready_for_pickup is True
    assert item.last_event_time == "2026-12-17T17:34:50.749832+00:00"


def test_extract_livewire_page() -> None:
    """Verify extraction of CSRF token, update URI, snapshots, and lazy-load params."""
    snap = json.dumps({"data": {}, "memo": {"name": "bringme.deliveries"}})
    escaped = snap.replace('"', "&quot;")
    sample_html = f"""
    <html>
      <head><meta name="csrf-token" content="test-csrf-token"></head>
      <body>
        <script data-update-uri="https://app.bringme.com/livewire-abc123/update"></script>
        <div wire:snapshot="{escaped}" wire:init="__lazyLoad('eyJ0ZXN0IjoxfQ==')"></div>
      </body>
    </html>
    """
    page = api.extract_livewire_page(sample_html)
    assert page.csrf_token == "test-csrf-token"
    assert page.update_uri == "https://app.bringme.com/livewire-abc123/update"
    assert "bringme.deliveries" in page.components
    assert page.components["bringme.deliveries"][1] == "eyJ0ZXN0IjoxfQ=="


async def test_refreshed_cookies_replace_restored_ones() -> None:
    """Verify a cookie Bringme refreshes wins over the one restored from the config entry."""
    async with aiohttp.ClientSession() as session:
        client = api.BringmeClient(session, cookies={"app_session": "stored", "other": "kept"})
        assert client.export_cookies() == {"app_session": "stored", "other": "kept"}

        response_cookies: SimpleCookie = SimpleCookie()
        response_cookies["app_session"] = "refreshed"
        response_cookies["app_session"]["domain"] = ".bringme.com"
        response_cookies["app_session"]["path"] = "/"
        session.cookie_jar.update_cookies(response_cookies, URL("https://app.bringme.com/login"))

        assert client.export_cookies() == {"app_session": "refreshed", "other": "kept"}
