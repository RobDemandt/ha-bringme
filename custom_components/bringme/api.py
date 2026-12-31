"""Async API client for Bringme (app.bringme.com Livewire backend)."""

from __future__ import annotations

import base64
from dataclasses import dataclass, field
from datetime import datetime, timezone
import html
from http.cookies import SimpleCookie
import json
import logging
import re
from typing import Any
from urllib.parse import urlparse

import aiohttp

from .const import (
    BASE_URL,
    COOKIE_DOMAIN,
    LOGIN_URL,
    LW_COMPONENT_DELIVERIES,
    LW_COMPONENT_LOGIN,
    LW_COMPONENT_QR_CODE,
    STATUS_READY_FOR_PICKUP,
)

_LOGGER = logging.getLogger(__name__)

_UUID_RE = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$",
    re.IGNORECASE,
)
_CSRF_RE = re.compile(r'<meta\s+name="csrf-token"\s+content="([^"]+)"', re.IGNORECASE)
_UPDATE_URI_RE = re.compile(r'data-update-uri="([^"]+)"', re.IGNORECASE)
_SNAPSHOT_TAG_RE = re.compile(
    r"<[a-zA-Z0-9:-]+[^>]*\bwire:snapshot=\"([^\"]+)\"[^>]*>",
    re.DOTALL,
)
_LAZY_LOAD_ARG_RE = re.compile(r"""__lazyLoad\(['"]([^'"]+)['"]\)""")

_DEFAULT_HEADERS = {
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Safari/605.1.15"
    ),
}


class BringmeError(Exception):
    """Base error for Bringme client."""


class BringmeAuthError(BringmeError):
    """Authentication or session expired error."""


class BringmeCsrfError(BringmeAuthError):
    """HTTP 419 CSRF or Livewire snapshot expired error."""


class BringmeConnectionError(BringmeError):
    """Network or unexpected server error."""


@dataclass
class BringmeDelivery:
    """Normalized representation of a Bringme Box delivery/pickup."""

    id: str
    box_name: str | None
    carrier: str | None
    status: str
    is_active: bool
    is_completed: bool
    user_role: str | None
    last_event_time: str | None
    description: str | None = None
    reference: str | None = None
    pickup_code: str | None = None
    manual_pickup_code: str | None = None
    pickup_point: str | None = None
    compartment_id: str | None = None
    process_id: str | None = None
    warning_status: str | None = None
    delivery_type: str | None = None

    @property
    def is_ready_for_pickup(self) -> bool:
        """Return True if the parcel is waiting in the box for collection."""
        return (
            self.is_active
            and not self.is_completed
            and (self.status == STATUS_READY_FOR_PICKUP or self.user_role == "Receiver")
        )

    def as_dict(self) -> dict[str, Any]:
        """Serialize non-sensitive delivery details for sensor attributes and events."""
        return {
            "id": self.id,
            "box_name": self.box_name,
            "carrier": self.carrier,
            "status": self.status,
            "is_active": self.is_active,
            "is_completed": self.is_completed,
            "user_role": self.user_role,
            "last_event_time": self.last_event_time,
            "description": self.description,
            "reference": self.reference,
            "pickup_point": self.pickup_point,
            "compartment_id": self.compartment_id,
            "warning_status": self.warning_status,
            "delivery_type": self.delivery_type,
        }


@dataclass
class BringmeData:
    """Aggregated Bringme state returned by a coordinator poll."""

    organisation_id: str
    box_name: str | None
    active: list[BringmeDelivery] = field(default_factory=list)
    inactive: list[BringmeDelivery] = field(default_factory=list)
    last_updated: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    @property
    def waiting_parcels(self) -> list[BringmeDelivery]:
        """Return active parcels waiting for pickup by the user."""
        return [d for d in self.active if d.is_ready_for_pickup]

    @property
    def outgoing_parcels(self) -> list[BringmeDelivery]:
        """Return active parcels where the user is the sender."""
        return [d for d in self.active if d.is_active and d.user_role == "Sender"]


def unwrap_livewire(obj: Any) -> Any:
    """Recursively unwrap Livewire v3 synthesized array/object tuples.

    Livewire encodes PHP arrays/collections as `[value, {"s": "arr"}]`
    and value objects as `[{"value": ...}, {"class": ..., "s": ...}]`.
    """
    if isinstance(obj, list):
        if (
            len(obj) == 2
            and isinstance(obj[1], dict)
            and "s" in obj[1]
            and isinstance(obj[1]["s"], str)
        ):
            inner = obj[0]
            meta = obj[1]
            if meta["s"] == "arr":
                return unwrap_livewire(inner)
            if isinstance(inner, dict) and "value" in inner and len(inner) == 1:
                return inner["value"]
            return unwrap_livewire(inner)
        return [unwrap_livewire(item) for item in obj]
    if isinstance(obj, dict):
        return {k: unwrap_livewire(v) for k, v in obj.items()}
    return obj


def _parse_iso_utc(raw: str | None) -> str | None:
    """Normalize Bringme timestamp strings to ISO 8601 UTC."""
    if not raw:
        return None
    # Bringme returns e.g. '2026-12-17T17:34:50.7498321' (7 fractional digits, UTC naive)
    cleaned = raw.strip()
    m = re.match(r"^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})(?:\.(\d+))?(Z|[+-]\d{2}:\d{2})?$", cleaned)
    if not m:
        return cleaned
    base, frac, tz = m.groups()
    if frac:
        frac = frac[:6].ljust(6, "0")
        iso = f"{base}.{frac}{tz or '+00:00'}"
    else:
        iso = f"{base}{tz or '+00:00'}"
    try:
        dt = datetime.fromisoformat(iso.replace("Z", "+00:00"))
        return dt.astimezone(timezone.utc).isoformat()
    except ValueError:
        return cleaned


def parse_delivery_item(raw: dict[str, Any]) -> BringmeDelivery:
    """Convert an unwrapped Livewire delivery dict into a BringmeDelivery."""
    state = raw.get("state") or {}
    if not isinstance(state, dict):
        state = {}
    other_party = raw.get("otherParty") or {}
    if not isinstance(other_party, dict):
        other_party = {}

    return BringmeDelivery(
        id=str(raw.get("id", "")),
        box_name=raw.get("boxName"),
        carrier=other_party.get("fullName"),
        status=str(state.get("status") or "Unknown"),
        is_active=bool(raw.get("isActive", False)),
        is_completed=bool(state.get("isCompleted", False)),
        user_role=raw.get("userRole"),
        last_event_time=_parse_iso_utc(raw.get("lastEventTime")),
        description=raw.get("description"),
        reference=raw.get("reference"),
        pickup_code=raw.get("pickupCode"),
        manual_pickup_code=raw.get("manualPickupCode"),
        pickup_point=raw.get("pickupPoint"),
        compartment_id=raw.get("compartmentId"),
        process_id=raw.get("processId"),
        warning_status=state.get("warningStatus"),
        delivery_type=raw.get("deliveryType"),
    )


def parse_deliveries_snapshot(snapshot_data: dict[str, Any]) -> tuple[list[BringmeDelivery], list[BringmeDelivery]]:
    """Extract active and inactive BringmeDelivery lists from a deliveries snapshot."""
    unwrapped = unwrap_livewire(snapshot_data)
    active_raw = (unwrapped.get("active") or {}).get("items") or []
    inactive_raw = (unwrapped.get("inactive") or {}).get("items") or []

    active = [
        parse_delivery_item(item)
        for item in active_raw
        if isinstance(item, dict) and item.get("id")
    ]
    inactive = [
        parse_delivery_item(item)
        for item in inactive_raw
        if isinstance(item, dict) and item.get("id")
    ]
    return active, inactive


@dataclass
class _LivewirePage:
    csrf_token: str
    update_uri: str
    components: dict[str, tuple[str, str | None]]  # name -> (snapshot_str, lazy_param)
    component_tags: dict[str, str] = field(default_factory=dict)  # name -> tag without snapshot


def extract_livewire_page(page_html: str) -> _LivewirePage:
    """Parse CSRF token, update URI, and Livewire component snapshots from HTML."""
    csrf_match = _CSRF_RE.search(page_html)
    upd_match = _UPDATE_URI_RE.search(page_html)
    if not csrf_match or not upd_match:
        raise BringmeConnectionError("Could not find Livewire metadata on Bringme page")

    components: dict[str, tuple[str, str | None]] = {}
    component_tags: dict[str, str] = {}
    for match in _SNAPSHOT_TAG_RE.finditer(page_html):
        tag_html = match.group(0)
        snap_str = html.unescape(match.group(1))
        try:
            snap_obj = json.loads(snap_str)
        except json.JSONDecodeError:
            continue
        comp_name = (snap_obj.get("memo") or {}).get("name")
        if not comp_name:
            continue

        lazy_param: str | None = None
        tag_without_snap = re.sub(r'\s*wire:snapshot="[^"]*"', "", tag_html)
        lazy_match = _LAZY_LOAD_ARG_RE.search(html.unescape(tag_without_snap))
        if lazy_match:
            lazy_param = lazy_match.group(1)

        components[comp_name] = (snap_str, lazy_param)
        component_tags[comp_name] = tag_without_snap[:300]

    return _LivewirePage(
        csrf_token=csrf_match.group(1),
        update_uri=upd_match.group(1),
        components=components,
        component_tags=component_tags,
    )


class BringmeClient:
    """Async client for Bringme's web app (app.bringme.com)."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        organisation_id: str | None = None,
        cookies: dict[str, str] | None = None,
    ) -> None:
        """Initialize the Bringme client."""
        self._session = session
        self.organisation_id = organisation_id
        self._csrf_token: str | None = None
        self._update_uri: str | None = None
        self._login_snapshot: str | None = None
        self._deliveries_snapshot: str | None = None
        self._qr_code_png: bytes | None = None
        self._short_qr_code: str | None = None
        self._box_name: str | None = None

        if cookies:
            self.load_cookies(cookies)

    @property
    def has_qr_code(self) -> bool:
        """Return True if a personal QR code is currently cached in memory."""
        return self._qr_code_png is not None

    def load_cookies(self, cookies: dict[str, str]) -> None:
        """Seed the aiohttp session cookie jar with persisted Bringme cookies.

        Bringme sets its cookies on the parent domain. Seed them there too: cookies stored
        for app.bringme.com would take precedence over every refreshed one.
        """
        seeded: SimpleCookie = SimpleCookie()
        for name, value in cookies.items():
            seeded[name] = value
            seeded[name]["domain"] = COOKIE_DOMAIN
            seeded[name]["path"] = "/"
        self._session.cookie_jar.update_cookies(seeded, response_url=aiohttp.client.URL(BASE_URL))

    def export_cookies(self) -> dict[str, str]:
        """Export current cookies for app.bringme.com so they can be persisted."""
        jar_cookies = self._session.cookie_jar.filter_cookies(aiohttp.client.URL(BASE_URL))
        return {name: morsel.value for name, morsel in jar_cookies.items()}

    async def _lw_update(
        self,
        snapshot: str,
        updates: dict[str, Any] | None = None,
        calls: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Execute a single-component Livewire update request."""
        if not self._csrf_token or not self._update_uri:
            raise BringmeConnectionError("Livewire session not initialized")

        payload = {
            "_token": self._csrf_token,
            "components": [
                {
                    "snapshot": snapshot,
                    "updates": updates or {},
                    "calls": calls or [],
                }
            ],
        }
        headers = {
            **_DEFAULT_HEADERS,
            "Accept": "application/json, text/plain, */*",
            "Content-Type": "application/json",
            "X-Livewire": "1",
            "Origin": BASE_URL,
            "Referer": f"{BASE_URL}/{self.organisation_id}" if self.organisation_id else LOGIN_URL,
        }
        try:
            async with self._session.post(
                self._update_uri,
                json=payload,
                headers=headers,
                timeout=aiohttp.ClientTimeout(total=20),
            ) as resp:
                if resp.status in (401, 403):
                    raise BringmeAuthError(f"Bringme rejected request (HTTP {resp.status})")
                if resp.status == 419:
                    # CSRF / Livewire snapshot expired
                    body_snippet = (await resp.text())[:300]
                    _LOGGER.warning(
                        "Bringme Livewire update returned HTTP 419 (url=%s, body=%r)",
                        self._update_uri,
                        body_snippet,
                    )
                    raise BringmeCsrfError("Bringme session/CSRF token expired (HTTP 419)")
                if resp.status >= 400:
                    raise BringmeConnectionError(f"Bringme HTTP {resp.status}")
                data = await resp.json()
        except aiohttp.ClientError as err:
            raise BringmeConnectionError(f"Network error talking to Bringme: {err}") from err

        comps = data.get("components") or []
        if not comps:
            raise BringmeConnectionError("Empty Livewire response from Bringme")
        return comps[0]

    async def async_start_login(self, email: str) -> None:
        """Step 1 of login: fetch /login and request a 6-digit email verification code."""
        try:
            async with self._session.get(
                LOGIN_URL,
                headers=_DEFAULT_HEADERS,
                timeout=aiohttp.ClientTimeout(total=20),
            ) as resp:
                if resp.status >= 400:
                    raise BringmeConnectionError(f"Failed to load login page (HTTP {resp.status})")
                page_html = await resp.text()
        except aiohttp.ClientError as err:
            raise BringmeConnectionError(f"Cannot connect to Bringme: {err}") from err

        page = extract_livewire_page(page_html)
        if LW_COMPONENT_LOGIN not in page.components:
            raise BringmeConnectionError("Login component not found on Bringme login page")

        self._csrf_token = page.csrf_token
        self._update_uri = page.update_uri
        login_snap, _ = page.components[LW_COMPONENT_LOGIN]

        res_comp = await self._lw_update(
            snapshot=login_snap,
            updates={"email": email.strip(), "remember": True},
            calls=[{"method": "sendAuthenticationCode", "params": [], "metadata": {}}],
        )

        new_snap_str = res_comp.get("snapshot")
        if not new_snap_str:
            raise BringmeAuthError("No snapshot returned after requesting login code")

        new_snap = json.loads(new_snap_str)
        errors = (new_snap.get("memo") or {}).get("errors")
        if errors:
            raise BringmeAuthError(f"Email rejected by Bringme: {errors}")

        self._login_snapshot = new_snap_str

    async def async_verify_code(self, code: str) -> tuple[str, dict[str, str]]:
        """Step 2 of login: verify the 6-digit email code and discover organisation_id."""
        if not self._login_snapshot:
            raise BringmeAuthError("Login flow not started")

        digits = re.sub(r"\s+", "", code)
        if len(digits) != 6:
            raise BringmeAuthError("Verification code must be 6 characters")

        res_comp = await self._lw_update(
            snapshot=self._login_snapshot,
            updates={"code": list(digits)},
            calls=[{"method": "__dispatch", "params": ["verifyCode", {}], "metadata": {}}],
        )

        new_snap = json.loads(res_comp.get("snapshot", "{}"))
        errors = (new_snap.get("memo") or {}).get("errors")
        if errors:
            raise BringmeAuthError(f"Invalid verification code: {errors}")

        redirect_url = (res_comp.get("effects") or {}).get("redirect") or BASE_URL

        # Follow redirect to discover organisation UUID from the final URL path
        try:
            async with self._session.get(
                redirect_url,
                headers=_DEFAULT_HEADERS,
                allow_redirects=True,
                timeout=aiohttp.ClientTimeout(total=20),
            ) as resp:
                final_url = str(resp.url)
                if "/login" in urlparse(final_url).path:
                    raise BringmeAuthError("Verification succeeded but session was not established")
                path_parts = [p for p in urlparse(final_url).path.split("/") if p]
                org_id = next((p for p in path_parts if _UUID_RE.match(p)), None)
                if not org_id:
                    raise BringmeConnectionError(
                        f"Could not determine Bringme organisation ID from URL: {final_url}"
                    )
                self.organisation_id = org_id
                page_html = await resp.text()
        except aiohttp.ClientError as err:
            raise BringmeConnectionError(f"Failed to load Bringme dashboard: {err}") from err

        # Warm the Livewire page state so the first poll is immediate
        try:
            page = extract_livewire_page(page_html)
            self._csrf_token = page.csrf_token
            self._update_uri = page.update_uri
        except BringmeError:
            pass

        return self.organisation_id, self.export_cookies()

    async def _async_bootstrap_page(self) -> _LivewirePage:
        """Load the organisation page to obtain fresh CSRF token and component snapshots."""
        if not self.organisation_id:
            raise BringmeAuthError("No Bringme organisation ID configured")

        url = f"{BASE_URL}/{self.organisation_id}"
        try:
            async with self._session.get(
                url,
                headers=_DEFAULT_HEADERS,
                allow_redirects=True,
                timeout=aiohttp.ClientTimeout(total=20),
            ) as resp:
                final_url = str(resp.url)
                if "/login" in urlparse(final_url).path:
                    raise BringmeAuthError("Bringme session expired; please re-authenticate")
                if resp.status >= 400:
                    raise BringmeConnectionError(f"Failed to load Bringme page (HTTP {resp.status})")
                page_html = await resp.text()
        except aiohttp.ClientError as err:
            raise BringmeConnectionError(f"Network error loading Bringme page: {err}") from err

        page = extract_livewire_page(page_html)
        self._csrf_token = page.csrf_token
        self._update_uri = page.update_uri
        return page

    async def async_fetch_data(self) -> BringmeData:
        """Fetch current active & inactive deliveries."""
        if not self.organisation_id:
            raise BringmeAuthError("No Bringme organisation ID configured")

        res_comp: dict[str, Any] | None = None

        # Fast path: reuse cached deliveries snapshot via refreshDeliveries
        if self._deliveries_snapshot and self._csrf_token and self._update_uri:
            try:
                res_comp = await self._lw_update(
                    snapshot=self._deliveries_snapshot,
                    calls=[{"method": "refreshDeliveries", "params": [], "metadata": {"type": "poll"}}],
                )
            except BringmeAuthError:
                # Session token or snapshot expired; fall through to full page bootstrap
                self._deliveries_snapshot = None

        # Full bootstrap path: load organisation page and lazy-load bringme.deliveries
        if res_comp is None:
            for attempt in range(2):
                page = await self._async_bootstrap_page()
                if LW_COMPONENT_DELIVERIES not in page.components:
                    raise BringmeConnectionError(
                        "Deliveries component not found on Bringme page"
                    )
                deliv_snap, lazy_param = page.components[LW_COMPONENT_DELIVERIES]
                calls = (
                    [{"method": "__lazyLoad", "params": [lazy_param], "metadata": {}}]
                    if lazy_param
                    else [{"method": "refreshDeliveries", "params": [], "metadata": {}}]
                )
                try:
                    res_comp = await self._lw_update(
                        snapshot=deliv_snap,
                        calls=calls,
                    )
                    break
                except BringmeCsrfError as err:
                    if attempt == 0:
                        _LOGGER.debug(
                            "Bringme returned HTTP 419 right after page bootstrap; retrying once"
                        )
                        continue
                    raise BringmeConnectionError(
                        f"Bringme rejected Livewire update after fresh bootstrap: {err}"
                    ) from err

        assert res_comp is not None

        new_snap_str = res_comp.get("snapshot")
        if not new_snap_str:
            raise BringmeConnectionError("Bringme deliveries update returned no snapshot")
        self._deliveries_snapshot = new_snap_str

        snap_obj = json.loads(new_snap_str)
        active, inactive = parse_deliveries_snapshot(snap_obj.get("data") or {})

        for item in (*active, *inactive):
            if item.box_name:
                self._box_name = item.box_name
                break

        return BringmeData(
            organisation_id=self.organisation_id,
            box_name=self._box_name,
            active=active,
            inactive=inactive,
            last_updated=datetime.now(timezone.utc),
        )

    def _extract_qr_from_snapshot(self, snapshot_str: str) -> bool:
        """Extract shortQrCode and imageQrCode from a QR component snapshot."""
        try:
            qr_data = unwrap_livewire(json.loads(snapshot_str).get("data") or {})
        except json.JSONDecodeError:
            return False
        if not isinstance(qr_data, dict):
            return False

        found = False
        img_data_uri = qr_data.get("imageQrCode") or ""
        if isinstance(img_data_uri, str) and img_data_uri.startswith("data:image/png;base64,"):
            b64_part = img_data_uri.split(",", 1)[1]
            self._qr_code_png = base64.b64decode(b64_part)
            found = True
        short_code = qr_data.get("shortQrCode")
        if short_code:
            self._short_qr_code = str(short_code)
            found = True
        return found

    async def async_get_pickup_qr(
        self, force_refresh: bool = False
    ) -> tuple[str | None, bytes | None]:
        """Return personal (short_qr_code, qr_code_png), fetching on demand."""
        if not force_refresh and (
            self._qr_code_png is not None or self._short_qr_code is not None
        ):
            return self._short_qr_code, self._qr_code_png

        for attempt in range(2):
            page = await self._async_bootstrap_page()
            if LW_COMPONENT_QR_CODE not in page.components:
                raise BringmeConnectionError(
                    "QR code component not found on Bringme page"
                )
            qr_snap, lazy_param = page.components[LW_COMPONENT_QR_CODE]
            if _LOGGER.isEnabledFor(logging.DEBUG):
                try:
                    qr_obj = json.loads(qr_snap)
                    memo = qr_obj.get("memo") or {}
                    _LOGGER.debug(
                        "Bringme QR bootstrap: has_lazy=%s, tag=%r, lazyLoaded=%s, data_keys=%s",
                        bool(lazy_param),
                        page.component_tags.get(LW_COMPONENT_QR_CODE),
                        memo.get("lazyLoaded"),
                        list((qr_obj.get("data") or {}).keys()),
                    )
                except Exception:  # noqa: BLE001
                    pass
            try:
                await self._async_fetch_qr_code(qr_snap, lazy_param=lazy_param)
                break
            except BringmeCsrfError as err:
                if attempt == 0:
                    _LOGGER.debug(
                        "Bringme returned HTTP 419 fetching QR code after bootstrap; retrying once"
                    )
                    continue
                raise BringmeConnectionError(
                    f"Bringme rejected QR Livewire update after fresh bootstrap: {err}"
                ) from err
        return self._short_qr_code, self._qr_code_png

    async def _async_fetch_qr_code(
        self, qr_snapshot: str, lazy_param: str | None = None
    ) -> None:
        """Load the user's personal Bringme Box pickup QR code."""
        if self._extract_qr_from_snapshot(qr_snapshot):
            return

        if lazy_param:
            qr_comp = await self._lw_update(
                snapshot=qr_snapshot,
                calls=[{"method": "__lazyLoad", "params": [lazy_param], "metadata": {}}],
            )
            hydrated_snap = qr_comp.get("snapshot") or ""
            if hydrated_snap:
                if self._extract_qr_from_snapshot(hydrated_snap):
                    return
                if _LOGGER.isEnabledFor(logging.DEBUG):
                    try:
                        hydrated_obj = json.loads(hydrated_snap)
                        _LOGGER.debug(
                            "Bringme QR after __lazyLoad: data_keys=%s",
                            list((hydrated_obj.get("data") or {}).keys()),
                        )
                    except Exception:  # noqa: BLE001
                        pass
                qr_snapshot = hydrated_snap

        qr_comp = await self._lw_update(
            snapshot=qr_snapshot,
            calls=[{"method": "loadQrCode", "params": [], "metadata": {}}],
        )
        self._extract_qr_from_snapshot(qr_comp.get("snapshot") or "{}")
