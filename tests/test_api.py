"""Unit tests for the Bringme Livewire API parser and client."""

from __future__ import annotations

import ast
import base64
from http.cookies import SimpleCookie
import importlib.util
import json
from pathlib import Path
import sys
import types
from unittest.mock import AsyncMock

import aiohttp
import pytest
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


def test_extract_livewire_page_x_intersect_lazy_load() -> None:
    """Verify extraction of __lazyLoad param from Livewire x-intersect attribute."""
    snap = json.dumps({"data": {}, "memo": {"name": "bringme.deliveries", "lazyLoaded": False}})
    escaped = snap.replace('"', "&quot;")
    sample_html = f"""
    <html>
      <head><meta name="csrf-token" content="test-csrf-token"></head>
      <body>
        <script data-update-uri="https://app.bringme.com/livewire-b1115755/update"></script>
        <div wire:snapshot="{escaped}" x-intersect="$wire.__lazyLoad(&#039;eyJ0ZXN0IjoyfQ==&#039;)"></div>
      </body>
    </html>
    """
    page = api.extract_livewire_page(sample_html)
    assert "bringme.deliveries" in page.components
    assert page.components["bringme.deliveries"][1] == "eyJ0ZXN0IjoyfQ=="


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


def test_delivery_as_dict_excludes_pickup_codes() -> None:
    """Verify pickup_code and manual_pickup_code stay out of serialized dicts."""
    delivery = api.BringmeDelivery(
        id="parcel-1",
        box_name="Example Apartments",
        carrier="DHL",
        status="ReadyForPickup",
        is_active=True,
        is_completed=False,
        user_role="Receiver",
        last_event_time="2026-12-17T17:34:50+00:00",
        pickup_code="SECRET-123",
        manual_pickup_code="654321",
    )
    assert delivery.pickup_code == "SECRET-123"
    assert delivery.manual_pickup_code == "654321"

    serialized = delivery.as_dict()
    assert "pickup_code" not in serialized
    assert "manual_pickup_code" not in serialized
    assert serialized["carrier"] == "DHL"


async def test_get_pickup_qr_caches_and_refreshes() -> None:
    """Verify async_get_pickup_qr fetches on demand, caches, and supports force_refresh."""
    png_v1 = b"\x89PNG\r\n\x1a\nfirst"
    png_v2 = b"\x89PNG\r\n\x1a\nsecond"

    async with aiohttp.ClientSession() as session:
        client = api.BringmeClient(session, organisation_id="00000000-0000-0000-0000-000000000001")
        page = api._LivewirePage(
            csrf_token="csrf",
            update_uri="https://app.bringme.com/livewire/update",
            components={"bringme.bringme-qr-code-component": ('{"data":{}}', None)},
        )
        client._async_bootstrap_page = AsyncMock(return_value=page)
        client._lw_update = AsyncMock(
            side_effect=[
                {
                    "snapshot": json.dumps(
                        {
                            "data": {
                                "shortQrCode": "111222",
                                "imageQrCode": "data:image/png;base64,"
                                + base64.b64encode(png_v1).decode("ascii"),
                            }
                        }
                    )
                },
                {
                    "snapshot": json.dumps(
                        {
                            "data": {
                                "shortQrCode": "333444",
                                "imageQrCode": "data:image/png;base64,"
                                + base64.b64encode(png_v2).decode("ascii"),
                            }
                        }
                    )
                },
            ]
        )

        # First call fetches from Bringme
        assert client.has_qr_code is False
        code, png = await client.async_get_pickup_qr()
        assert code == "111222"
        assert png == png_v1
        assert client.has_qr_code is True
        assert client._lw_update.await_count == 1

        # Second call returns cached value without hitting the network
        code_cached, png_cached = await client.async_get_pickup_qr()
        assert code_cached == "111222"
        assert png_cached == png_v1
        assert client._lw_update.await_count == 1

        # force_refresh=True fetches fresh values
        code_fresh, png_fresh = await client.async_get_pickup_qr(force_refresh=True)
        assert code_fresh == "333444"
        assert png_fresh == png_v2
        assert client._lw_update.await_count == 2


def test_diagnostics_redacts_personal_fields() -> None:
    """Verify diagnostics TO_REDACT includes all personal and secret keys."""
    diag_path = (
        Path(__file__).resolve().parent.parent
        / "custom_components"
        / "bringme"
        / "diagnostics.py"
    )
    tree = ast.parse(diag_path.read_text(encoding="utf-8"))
    to_redact: set[str] | None = None
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == "TO_REDACT":
                    to_redact = ast.literal_eval(node.value)
                    break

    assert to_redact is not None
    expected = {
        "box_name",
        "carrier",
        "compartment_id",
        "cookies",
        "description",
        "email",
        "id",
        "manual_pickup_code",
        "organisation_id",
        "pickup_code",
        "pickup_point",
        "process_id",
        "reference",
        "short_qr_code",
    }
    assert expected.issubset(to_redact)


async def test_fetch_data_retries_once_on_post_bootstrap_419() -> None:
    """Verify a transient HTTP 419 right after bootstrap retries and succeeds."""
    async with aiohttp.ClientSession() as session:
        client = api.BringmeClient(session, organisation_id="00000000-0000-0000-0000-000000000001")
        page = api._LivewirePage(
            csrf_token="csrf",
            update_uri="https://app.bringme.com/livewire/update",
            components={"bringme.deliveries": ('{"data":{}}', "lazy-token")},
        )
        client._async_bootstrap_page = AsyncMock(return_value=page)
        client._lw_update = AsyncMock(
            side_effect=[
                api.BringmeCsrfError("Bringme session/CSRF token expired (HTTP 419)"),
                {"snapshot": json.dumps({"data": {"active": {"items": []}, "inactive": {"items": []}}})},
            ]
        )

        data = await client.async_fetch_data()
        assert data.organisation_id == "00000000-0000-0000-0000-000000000001"
        assert client._async_bootstrap_page.await_count == 2
        assert client._lw_update.await_count == 2


async def test_fetch_data_persistent_post_bootstrap_419_raises_connection_error() -> None:
    """Verify repeated HTTP 419 after authenticated bootstrap raises BringmeConnectionError, not BringmeAuthError."""
    async with aiohttp.ClientSession() as session:
        client = api.BringmeClient(session, organisation_id="00000000-0000-0000-0000-000000000001")
        page = api._LivewirePage(
            csrf_token="csrf",
            update_uri="https://app.bringme.com/livewire/update",
            components={"bringme.deliveries": ('{"data":{}}', "lazy-token")},
        )
        client._async_bootstrap_page = AsyncMock(return_value=page)
        client._lw_update = AsyncMock(
            side_effect=api.BringmeCsrfError("Bringme session/CSRF token expired (HTTP 419)")
        )

        with pytest.raises(api.BringmeConnectionError):
            await client.async_fetch_data()

        assert client._async_bootstrap_page.await_count == 2
        assert client._lw_update.await_count == 2


async def test_fetch_data_401_still_raises_auth_error() -> None:
    """Verify a real HTTP 401/403 still raises BringmeAuthError to trigger reauth."""
    async with aiohttp.ClientSession() as session:
        client = api.BringmeClient(session, organisation_id="00000000-0000-0000-0000-000000000001")
        page = api._LivewirePage(
            csrf_token="csrf",
            update_uri="https://app.bringme.com/livewire/update",
            components={"bringme.deliveries": ('{"data":{}}', "lazy-token")},
        )
        client._async_bootstrap_page = AsyncMock(return_value=page)
        client._lw_update = AsyncMock(
            side_effect=api.BringmeAuthError("Bringme rejected request (HTTP 401)")
        )

        with pytest.raises(api.BringmeAuthError):
            await client.async_fetch_data()

        assert client._async_bootstrap_page.await_count == 1
        assert client._lw_update.await_count == 1


async def test_get_pickup_qr_lazy_load_populates_directly() -> None:
    """Verify lazy-loaded QR component uses __lazyLoad and returns immediately when populated."""
    png_bytes = b"\x89PNG\r\n\x1a\nlazy-direct"

    async with aiohttp.ClientSession() as session:
        client = api.BringmeClient(session, organisation_id="00000000-0000-0000-0000-000000000001")
        page = api._LivewirePage(
            csrf_token="csrf",
            update_uri="https://app.bringme.com/livewire/update",
            components={
                "bringme.bringme-qr-code-component": (
                    '{"data":{},"memo":{"name":"bringme.bringme-qr-code-component","lazyLoaded":false}}',
                    "lazy-qr-token",
                )
            },
        )
        client._async_bootstrap_page = AsyncMock(return_value=page)
        client._lw_update = AsyncMock(
            return_value={
                "snapshot": json.dumps(
                    {
                        "data": {
                            "shortQrCode": "555666",
                            "imageQrCode": "data:image/png;base64,"
                            + base64.b64encode(png_bytes).decode("ascii"),
                        }
                    }
                )
            }
        )

        code, png = await client.async_get_pickup_qr()
        assert code == "555666"
        assert png == png_bytes
        assert client._lw_update.await_count == 1
        call_kwargs = client._lw_update.await_args.kwargs
        assert call_kwargs["calls"] == [
            {"method": "__lazyLoad", "params": ["lazy-qr-token"], "metadata": {}}
        ]


async def test_get_pickup_qr_lazy_load_then_load_qr_code() -> None:
    """Verify lazy-loaded QR component falls through to loadQrCode when __lazyLoad only hydrates."""
    png_bytes = b"\x89PNG\r\n\x1a\nlazy-two-step"
    hydrated_snap = json.dumps(
        {
            "data": {"shortQrCode": None, "imageQrCode": None},
            "memo": {"name": "bringme.bringme-qr-code-component"},
        }
    )

    async with aiohttp.ClientSession() as session:
        client = api.BringmeClient(session, organisation_id="00000000-0000-0000-0000-000000000001")
        page = api._LivewirePage(
            csrf_token="csrf",
            update_uri="https://app.bringme.com/livewire/update",
            components={
                "bringme.bringme-qr-code-component": (
                    '{"data":{},"memo":{"name":"bringme.bringme-qr-code-component","lazyLoaded":false}}',
                    "lazy-qr-token",
                )
            },
        )
        client._async_bootstrap_page = AsyncMock(return_value=page)
        client._lw_update = AsyncMock(
            side_effect=[
                {"snapshot": hydrated_snap},
                {
                    "snapshot": json.dumps(
                        {
                            "data": {
                                "shortQrCode": "777888",
                                "imageQrCode": "data:image/png;base64,"
                                + base64.b64encode(png_bytes).decode("ascii"),
                            }
                        }
                    )
                },
            ]
        )

        code, png = await client.async_get_pickup_qr()
        assert code == "777888"
        assert png == png_bytes
        assert client._lw_update.await_count == 2
        first_call = client._lw_update.await_args_list[0].kwargs
        second_call = client._lw_update.await_args_list[1].kwargs
        assert first_call["calls"] == [
            {"method": "__lazyLoad", "params": ["lazy-qr-token"], "metadata": {}}
        ]
        assert second_call["snapshot"] == hydrated_snap
        assert second_call["calls"] == [{"method": "loadQrCode", "params": [], "metadata": {}}]


async def test_get_pickup_qr_retries_once_on_419_without_clearing_deliveries_snapshot() -> None:
    """Verify QR HTTP 419 retries once and preserves cached deliveries snapshot."""
    png_bytes = b"\x89PNG\r\n\x1a\nretry-ok"

    async with aiohttp.ClientSession() as session:
        client = api.BringmeClient(session, organisation_id="00000000-0000-0000-0000-000000000001")
        client._deliveries_snapshot = '{"cached":"deliveries"}'
        page = api._LivewirePage(
            csrf_token="csrf",
            update_uri="https://app.bringme.com/livewire/update",
            components={"bringme.bringme-qr-code-component": ('{"data":{}}', "lazy-qr-token")},
        )
        client._async_bootstrap_page = AsyncMock(return_value=page)
        client._lw_update = AsyncMock(
            side_effect=[
                api.BringmeCsrfError("Bringme session/CSRF token expired (HTTP 419)"),
                {
                    "snapshot": json.dumps(
                        {
                            "data": {
                                "shortQrCode": "999000",
                                "imageQrCode": "data:image/png;base64,"
                                + base64.b64encode(png_bytes).decode("ascii"),
                            }
                        }
                    )
                },
            ]
        )

        code, png = await client.async_get_pickup_qr()
        assert code == "999000"
        assert png == png_bytes
        assert client._async_bootstrap_page.await_count == 2
        assert client._deliveries_snapshot == '{"cached":"deliveries"}'



