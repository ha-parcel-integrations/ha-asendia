"""Asendia tracking API client."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
import json
import logging
import re
import time
from typing import Any

import aiohttp

from .const import (
    BROWSER_USER_AGENT,
    CONFIG_RETRY_SECONDS,
    CUSTOMER_PATH,
    SETTINGS_CHECK_MAX_AGE_SECONDS,
    TRACKER_SCRIPT_URL,
    TRACKING_PATH,
)
from .parcels import NEW_ISSUE_URL

_LOGGER = logging.getLogger(__name__)

_CONFIG_PATTERN = re.compile(r"JSON\.parse\('(.*?)'\.toString", re.DOTALL)
_TRACKING_KEY_PATTERN = re.compile(r'const e=window\.location\.href,a="([^"]+)"')
_REFUSED_UA_MARKER = "error code: 1010"
_PIECE_ID_PATTERN = re.compile(r"\d{11}")

_warned: set[str] = set()


def _warn_once(kind: str, message: str) -> None:
    if kind in _warned:
        return
    _warned.add(kind)
    _LOGGER.warning("%s. Please report it: %s", message, NEW_ISSUE_URL)


class AsendiaApiError(Exception):
    """Raised when an Asendia API call returns an unexpected response."""

    def __init__(
        self,
        detail: str,
        *,
        status_code: int | None = None,
        retry_after: float | None = None,
    ) -> None:
        """Store the status code and the ``Retry-After`` header, if any."""
        super().__init__(f"Asendia API request failed: {detail}")
        self.detail = detail
        self.status_code = status_code
        self.retry_after = retry_after


@dataclass(frozen=True)
class _RequestSettings:
    base_url: str
    headers: dict[str, str]
    tracking_key: str


def parse_tracker_script(script: str) -> _RequestSettings | None:
    """Parse the tracker page's script, or ``None`` when it cannot be used."""
    config_match = _CONFIG_PATTERN.search(script)
    key_match = _TRACKING_KEY_PATTERN.search(script)
    if config_match is None or key_match is None:
        return None
    try:
        config = json.loads(config_match.group(1).replace("\\n", ""))
    except ValueError:
        return None
    if not isinstance(config, dict):
        return None
    base_url = config.get("baseUrl")
    authorization = config.get("authorizationHeaderValue")
    api_key = config.get("a1ApiKeyHeaderValue")
    if not (
        isinstance(authorization, str)
        and authorization
        and isinstance(api_key, str)
        and api_key
        and isinstance(base_url, str)
        and base_url.startswith("https://")
    ):
        return None
    return _RequestSettings(
        base_url=base_url.rstrip("/"),
        headers={"Authorization": authorization, "X-AsendiaOne-ApiKey": api_key},
        tracking_key=key_match.group(1),
    )


def _rejected(err: AsendiaApiError) -> bool:
    return err.status_code in (401, 403) and err.detail != "client refused"


def _response_status(body: dict[str, Any]) -> int | None:
    status = body.get("responseStatus")
    if not isinstance(status, dict):
        return None
    code = status.get("responseStatusCode")
    return code if isinstance(code, int) else None


class AsendiaApiClient:
    """Client for the Asendia tracker's JSON API.

    ``async_get_parcel`` returns the full response for a known parcel and
    ``None`` for a code the tracker does not know, which is a normal state.
    """

    def __init__(self, session: aiohttp.ClientSession) -> None:
        """Initialise the client with an aiohttp session."""
        self._session = session
        self._settings: _RequestSettings | None = None
        self._settings_failed_at: float | None = None
        self._settings_error: AsendiaApiError | None = None
        self._checked_at: float | None = None
        self._lock = asyncio.Lock()

    async def _async_read_settings(self) -> _RequestSettings:
        async with self._session.get(
            TRACKER_SCRIPT_URL,
            headers={"User-Agent": BROWSER_USER_AGENT},
            allow_redirects=False,
        ) as response:
            if response.status != 200:
                raise AsendiaApiError(
                    f"tracker page HTTP {response.status}",
                    status_code=response.status,
                )
            script = await response.text()
        settings = parse_tracker_script(script)
        if settings is None:
            _warn_once(
                "settings",
                "The Asendia tracking page changed and tracking cannot "
                "continue until the integration is updated",
            )
            raise AsendiaApiError("tracker page unusable")
        return settings

    async def _async_load_settings(self) -> _RequestSettings:
        if (
            self._settings_failed_at is not None
            and self._settings_error is not None
            and time.monotonic() - self._settings_failed_at < CONFIG_RETRY_SECONDS
        ):
            raise self._settings_error
        try:
            settings = await self._async_read_settings()
        except AsendiaApiError as err:
            self._settings_failed_at = time.monotonic()
            self._settings_error = err
            raise
        except aiohttp.ClientError as err:
            self._settings_failed_at = time.monotonic()
            self._settings_error = AsendiaApiError(f"tracker page unreachable ({err})")
            raise
        self._settings_failed_at = None
        self._settings_error = None
        self._settings = settings
        self._checked_at = None
        return settings

    async def _async_settings(self) -> _RequestSettings:
        async with self._lock:
            if self._settings is not None:
                return self._settings
            return await self._async_load_settings()

    async def _async_call(
        self, settings: _RequestSettings, path: str, params: dict[str, str]
    ) -> dict[str, Any]:
        headers = {
            "User-Agent": BROWSER_USER_AGENT,
            "Accept": "application/json",
            **settings.headers,
        }
        async with self._session.get(
            f"{settings.base_url}{path}",
            params=params,
            headers=headers,
            allow_redirects=False,
        ) as response:
            if response.status == 429:
                retry_after_header = response.headers.get("Retry-After")
                try:
                    retry_after = (
                        float(retry_after_header) if retry_after_header else None
                    )
                except ValueError:
                    retry_after = None  # an HTTP-date, not seconds; let the caller's own backoff handle it
                raise AsendiaApiError(
                    "HTTP 429", status_code=429, retry_after=retry_after
                )
            if response.status != 200:
                text = await response.text()
                if response.status == 403 and _REFUSED_UA_MARKER in text:
                    raise AsendiaApiError("client refused", status_code=403)
                raise AsendiaApiError(
                    f"HTTP {response.status}", status_code=response.status
                )
            try:
                body = await response.json(content_type=None)
            except ValueError as err:
                raise AsendiaApiError(f"unparseable body ({err})") from err
        if not isinstance(body, dict):
            raise AsendiaApiError("unexpected body (not a JSON object)")
        return body

    async def _async_settings_accepted(self, settings: _RequestSettings) -> bool:
        try:
            body = await self._async_call(
                settings, CUSTOMER_PATH, {"trackingKey": settings.tracking_key}
            )
        except AsendiaApiError as err:
            if _rejected(err):
                return False
            raise
        if _response_status(body) == 200:
            self._checked_at = time.monotonic()
            return True
        return False

    async def _async_track(
        self, settings: _RequestSettings, tracking_code: str
    ) -> tuple[int | None, dict[str, Any]]:
        body = await self._async_call(
            settings,
            TRACKING_PATH,
            {"trackingKey": settings.tracking_key, "trackingNumber": tracking_code},
        )
        return _response_status(body), body

    async def _async_renew(self) -> None:
        """Read the page again and check it; the caller holds the lock."""
        self._settings = None
        renewed = await self._async_load_settings()
        if not await self._async_settings_accepted(renewed):
            self._settings = None
            _warn_once(
                "check",
                "Asendia no longer accepts the integration's requests and "
                "tracking is paused until the integration is updated",
            )
            raise AsendiaApiError("tracking page check failed")

    async def _async_confirm_not_found(self, settings: _RequestSettings) -> bool:
        """Whether a "no data" answer really means the code is unknown.

        ``False`` means the settings were renewed and the lookup must be retried.
        """
        async with self._lock:
            if self._settings is None:
                # A concurrent lookup's check just failed; this 204 proves nothing.
                raise AsendiaApiError("tracking page check failed")
            if self._settings is not settings:
                return False
            if (
                self._checked_at is not None
                and time.monotonic() - self._checked_at < SETTINGS_CHECK_MAX_AGE_SECONDS
            ):
                return True
            if await self._async_settings_accepted(settings):
                return True
            await self._async_renew()
            return False

    async def _async_handle_rejection(self, settings: _RequestSettings) -> None:
        async with self._lock:
            if self._settings is None:
                raise AsendiaApiError("tracking page check failed")
            if self._settings is settings:
                await self._async_renew()

    async def _async_lookup(self, tracking_code: str) -> dict[str, Any] | None:
        for attempt in range(2):
            settings = await self._async_settings()
            try:
                status, body = await self._async_track(settings, tracking_code)
            except AsendiaApiError as err:
                if not _rejected(err) or attempt:
                    raise
                await self._async_handle_rejection(settings)
                continue
            if status == 200:
                return body
            if status != 204:
                raise AsendiaApiError(f"response status {status}")
            if await self._async_confirm_not_found(settings):
                return None
        raise AsendiaApiError("tracking page check failed")

    async def async_get_parcel(self, tracking_code: str) -> dict[str, Any] | None:
        """Fetch one parcel's tracking details, or ``None`` when it is unknown."""
        body = await self._async_lookup(tracking_code)
        if body is None and _PIECE_ID_PATTERN.fullmatch(tracking_code):
            # Code entry drops the hyphen these piece ids are only known by.
            body = await self._async_lookup(f"{tracking_code[:10]}-{tracking_code[10]}")
        return body
