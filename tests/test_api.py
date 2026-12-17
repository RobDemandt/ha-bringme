"""Unit tests for the Bringme Livewire API parser and client."""

from __future__ import annotations

import json

from custom_components.bringme.api import (
    extract_livewire_page,
    parse_deliveries_snapshot,
    unwrap_livewire,
)


def test_unwrap_livewire_nested_arrays() -> None:
    """Verify recursive unwrapping of Livewire v3 synthesized array tuples."""
    payload = [
        {
            "items": [
                [
                    [{"id": "parcel-1", "state": [{"status": "ReadyForPickup"}, {"s": "arr"}]}, {"s": "arr"}],
                ],
                {"s": "arr"},
            ],
            "nextCursor": None,
        },
        {"s": "arr"},
    ]
    unwrapped = unwrap_livewire(payload)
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

    active, inactive = parse_deliveries_snapshot(snapshot_data)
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
    page = extract_livewire_page(sample_html)
    assert page.csrf_token == "test-csrf-token"
    assert page.update_uri == "https://app.bringme.com/livewire-abc123/update"
    assert "bringme.deliveries" in page.components
    assert page.components["bringme.deliveries"][1] == "eyJ0ZXN0IjoxfQ=="
