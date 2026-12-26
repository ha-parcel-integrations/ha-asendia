"""Tests for the Asendia API client."""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any
from unittest.mock import patch

import aiohttp
import pytest

from custom_components.asendia import api
from custom_components.asendia.api import (
    AsendiaApiClient,
    AsendiaApiError,
    parse_tracker_script,
)
from custom_components.asendia.const import (
    CUSTOMER_PATH,
    TRACKER_SCRIPT_URL,
    TRACKING_PATH,
)

from .payloads import ACTIVE_CODE, a1_chain_sample, customer_body, not_found_body

BASE = "https://api.example.test"
PLACEHOLDER_AUTH = "placeholder-authorization"
PLACEHOLDER_API = "placeholder-api-header"
PLACEHOLDER_KEY = "placeholder-tracking-key"


def script(
    base: str = BASE, auth: str = PLACEHOLDER_AUTH, key: str = PLACEHOLDER_KEY
) -> str:
    config = json.dumps(
        {
            "baseUrl": base,
            "authorizationHeaderValue": auth,
            "a1ApiKeyHeaderValue": PLACEHOLDER_API,
        }
    )
    return (
        "!function(){var c=JSON.parse('"
        + config
        + "'.toString());"
        + f'const e=window.location.href,a="{key}";'
        + "}();"
    )


class _Response:
    def __init__(self, status: int, body: Any, headers: dict | None = None) -> None:
        self.status = status
        self._body = body
        self.headers = headers or {}

    async def text(self) -> str:
        return self._body if isinstance(self._body, str) else json.dumps(self._body)

    async def json(self, content_type: str | None = None) -> Any:
        if isinstance(self._body, str):
            raise json.JSONDecodeError("x", self._body, 0)
        return self._body


class _Ctx:
    def __init__(self, response: _Response) -> None:
        self._response = response

    async def __aenter__(self) -> _Response:
        return self._response

    async def __aexit__(self, *args: object) -> bool:
        return False


class FakeSession:
    """Answers per path; each value is a list consumed in order (last one repeats)."""

    def __init__(self, routes: dict[str, list]) -> None:
        self.routes = routes
        self.calls: list[tuple[str, dict, dict]] = []

    def get(self, url, *, params=None, headers=None, allow_redirects=True):
        assert allow_redirects is False
        self.calls.append((url, params or {}, headers or {}))
        key = "script" if url == TRACKER_SCRIPT_URL else url.removeprefix(BASE)
        queue = self.routes[key]
        item = queue.pop(0) if len(queue) > 1 else queue[0]
        if isinstance(item, Exception):
            raise item
        return _Ctx(item if isinstance(item, _Response) else _Response(200, item))

    def count(self, key: str) -> int:
        return sum(
            1
            for url, _, _ in self.calls
            if ("script" if url == TRACKER_SCRIPT_URL else url.removeprefix(BASE))
            == key
        )


def _session(**routes: list) -> FakeSession:
    table = {"script": [script()]}
    for name, value in routes.items():
        table[
            {"tracking": TRACKING_PATH, "customer": CUSTOMER_PATH, "script": "script"}[
                name
            ]
        ] = value
    return FakeSession(table)


# ---------------------------------------------------------------------------
# reading the tracker page
# ---------------------------------------------------------------------------


def test_parse_tracker_script_reads_the_settings():
    settings = parse_tracker_script(script())
    assert settings is not None
    assert settings.base_url == BASE
    assert settings.tracking_key == PLACEHOLDER_KEY
    assert settings.headers == {
        "Authorization": PLACEHOLDER_AUTH,
        "X-AsendiaOne-ApiKey": PLACEHOLDER_API,
    }


@pytest.mark.parametrize(
    "text",
    [
        "no configuration here",
        script().replace("const e=window.location.href", "let e=x"),
        "JSON.parse('{nope'.toString());const e=window.location.href,a=\"k\";",
        "JSON.parse('[1]'.toString());const e=window.location.href,a=\"k\";",
        script(base="http://insecure.example.test"),
        script(auth=""),
    ],
)
def test_parse_tracker_script_fails_closed(text):
    assert parse_tracker_script(text) is None


# ---------------------------------------------------------------------------
# tracking
# ---------------------------------------------------------------------------


async def test_found_parcel_returns_the_full_response():
    session = _session(tracking=[a1_chain_sample()])
    client = AsendiaApiClient(session)

    body = await client.async_get_parcel(ACTIVE_CODE)

    assert body == a1_chain_sample()
    url, params, headers = session.calls[-1]
    assert url == BASE + TRACKING_PATH
    assert params == {"trackingKey": PLACEHOLDER_KEY, "trackingNumber": ACTIVE_CODE}
    assert headers["Authorization"] == PLACEHOLDER_AUTH
    assert headers["User-Agent"].startswith("Mozilla/5.0")


async def test_the_page_is_read_once_and_cached():
    session = _session(tracking=[a1_chain_sample()])
    client = AsendiaApiClient(session)
    await client.async_get_parcel(ACTIVE_CODE)
    await client.async_get_parcel(ACTIVE_CODE)
    assert session.count("script") == 1


async def test_204_after_a_recent_good_check_is_not_found_without_rechecking():
    session = _session(tracking=[not_found_body()], customer=[customer_body(200)])
    client = AsendiaApiClient(session)
    assert await client.async_get_parcel("AS000000000US") is None
    assert await client.async_get_parcel("AS000000000US") is None
    assert session.count(CUSTOMER_PATH) == 1


async def test_204_rechecks_once_the_check_is_older_than_15_minutes():
    session = _session(tracking=[not_found_body()], customer=[customer_body(200)])
    client = AsendiaApiClient(session)
    with patch.object(api.time, "monotonic", return_value=1000.0):
        assert await client.async_get_parcel("AS000000000US") is None
    with patch.object(api.time, "monotonic", return_value=1000.0 + 15 * 60 + 1):
        assert await client.async_get_parcel("AS000000000US") is None
    assert session.count(CUSTOMER_PATH) == 2


async def test_204_with_a_failing_check_rereads_the_page_and_retries():
    session = _session(
        tracking=[not_found_body(), a1_chain_sample()],
        customer=[customer_body(204), customer_body(200)],
    )
    client = AsendiaApiClient(session)

    body = await client.async_get_parcel(ACTIVE_CODE)

    assert body == a1_chain_sample()
    assert session.count("script") == 2
    assert session.count(TRACKING_PATH) == 2


async def test_204_again_after_renewed_settings_is_not_found():
    session = _session(
        tracking=[not_found_body()],
        customer=[customer_body(204), customer_body(200)],
    )
    client = AsendiaApiClient(session)
    assert await client.async_get_parcel(ACTIVE_CODE) is None


async def test_a_check_that_keeps_failing_is_an_error_and_warns_once(caplog):
    session = _session(tracking=[not_found_body()], customer=[customer_body(204)])
    client = AsendiaApiClient(session)
    with caplog.at_level(logging.WARNING):
        with pytest.raises(AsendiaApiError, match="tracking page check failed"):
            await client.async_get_parcel(ACTIVE_CODE)
        with pytest.raises(AsendiaApiError):
            await client.async_get_parcel(ACTIVE_CODE)
    assert caplog.text.count("no longer accepts") == 1
    assert "issues/new?template=unrecognised_status.yml" in caplog.text
    assert PLACEHOLDER_AUTH not in caplog.text
    assert PLACEHOLDER_KEY not in caplog.text


async def test_a_lookup_racing_a_renewal_retries_with_the_new_settings():
    session = _session(tracking=[a1_chain_sample()])
    client = AsendiaApiClient(session)
    stale = await client._async_settings()
    client._settings = parse_tracker_script(script(key="renewed"))
    assert await client._async_confirm_not_found(stale) is False


async def test_a_lookup_after_a_concurrent_failed_check_is_an_error():
    client = AsendiaApiClient(_session(tracking=[a1_chain_sample()]))
    stale = await client._async_settings()
    client._settings = None
    with pytest.raises(AsendiaApiError, match="tracking page check failed"):
        await client._async_confirm_not_found(stale)


class _YieldingSession(FakeSession):
    """Yields to the loop on every request, as real I/O does."""

    def get(self, url, **kwargs):
        ctx = super().get(url, **kwargs)

        class _Yield:
            async def __aenter__(self):
                await asyncio.sleep(0)
                return await ctx.__aenter__()

            async def __aexit__(self, *args):
                return await ctx.__aexit__(*args)

        return _Yield()


async def test_a_failing_check_fails_every_concurrent_lookup():
    session = _YieldingSession(
        {
            "script": [script()],
            TRACKING_PATH: [not_found_body()],
            CUSTOMER_PATH: [customer_body(204)],
        }
    )
    client = AsendiaApiClient(session)
    results = await asyncio.gather(
        *(client.async_get_parcel(f"AS00000000{n}US") for n in range(3)),
        return_exceptions=True,
    )
    assert all(isinstance(result, AsendiaApiError) for result in results)


@pytest.mark.parametrize("status", [401, 403])
async def test_a_rejected_lookup_rereads_the_page_and_retries(status):
    session = _session(
        tracking=[_Response(status, {}), a1_chain_sample()],
        customer=[customer_body(200)],
    )
    client = AsendiaApiClient(session)
    assert await client.async_get_parcel(ACTIVE_CODE) == a1_chain_sample()
    assert session.count("script") == 2
    assert session.count(TRACKING_PATH) == 2


async def test_a_rejection_that_persists_is_an_error_after_one_reread():
    session = _session(tracking=[_Response(401, {})], customer=[_Response(401, {})])
    client = AsendiaApiClient(session)
    with pytest.raises(AsendiaApiError, match="tracking page check failed"):
        await client.async_get_parcel(ACTIVE_CODE)
    assert session.count("script") == 2
    assert session.count(TRACKING_PATH) == 1


async def test_a_rejection_after_renewal_is_an_error():
    session = _session(tracking=[_Response(401, {})], customer=[customer_body(200)])
    client = AsendiaApiClient(session)
    with pytest.raises(AsendiaApiError) as err:
        await client.async_get_parcel(ACTIVE_CODE)
    assert err.value.status_code == 401
    assert session.count(TRACKING_PATH) == 2


async def test_a_lookup_racing_a_rejection_renewal_retries_without_rereading():
    client = AsendiaApiClient(_session(tracking=[a1_chain_sample()]))
    stale = await client._async_settings()
    client._settings = parse_tracker_script(script(key="renewed"))
    await client._async_handle_rejection(stale)
    assert client._settings is not None


async def test_a_check_that_errors_otherwise_propagates():
    session = _session(tracking=[not_found_body()], customer=[_Response(500, {})])
    with pytest.raises(AsendiaApiError) as err:
        await AsendiaApiClient(session).async_get_parcel(ACTIVE_CODE)
    assert err.value.status_code == 500


async def test_a_rejection_after_a_concurrent_failed_check_is_an_error():
    client = AsendiaApiClient(_session(tracking=[a1_chain_sample()]))
    stale = await client._async_settings()
    client._settings = None
    with pytest.raises(AsendiaApiError, match="tracking page check failed"):
        await client._async_handle_rejection(stale)


async def test_settings_that_change_on_every_try_are_an_error():
    session = _session(tracking=[not_found_body()], customer=[customer_body(200)])
    client = AsendiaApiClient(session)

    async def renewed(settings):
        return False

    client._async_confirm_not_found = renewed
    with pytest.raises(AsendiaApiError, match="tracking page check failed"):
        await client.async_get_parcel(ACTIVE_CODE)
    assert session.count(TRACKING_PATH) == 2


async def test_a_unknown_piece_id_is_retried_with_its_hyphen():
    session = _session(
        tracking=[not_found_body(), a1_chain_sample()],
        customer=[customer_body(200)],
    )
    client = AsendiaApiClient(session)
    assert await client.async_get_parcel("12345678901") == a1_chain_sample()
    assert session.calls[-1][1]["trackingNumber"] == "1234567890-1"


async def test_other_unknown_codes_are_not_retried_with_a_hyphen():
    session = _session(tracking=[not_found_body()], customer=[customer_body(200)])
    client = AsendiaApiClient(session)
    assert await client.async_get_parcel("AS000000000US") is None
    assert session.count(TRACKING_PATH) == 1


@pytest.mark.parametrize("status", [500, 401])
async def test_unexpected_response_status_is_an_error(status):
    body = {"responseStatus": {"responseStatusCode": status}}
    client = AsendiaApiClient(_session(tracking=[body]))
    with pytest.raises(AsendiaApiError, match=f"response status {status}"):
        await client.async_get_parcel(ACTIVE_CODE)


async def test_a_body_without_a_status_is_an_error():
    client = AsendiaApiClient(_session(tracking=[{"responseStatus": None}]))
    with pytest.raises(AsendiaApiError, match="response status None"):
        await client.async_get_parcel(ACTIVE_CODE)


# ---------------------------------------------------------------------------
# transport
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("status", [500, 302])
async def test_http_errors_are_transport_errors(status):
    response = _Response(status, {"responseStatusCode": status})
    client = AsendiaApiClient(_session(tracking=[response]))
    with pytest.raises(AsendiaApiError) as err:
        await client.async_get_parcel(ACTIVE_CODE)
    assert err.value.status_code == status


async def test_a_refused_client_is_named():
    response = _Response(403, "error code: 1010")
    client = AsendiaApiClient(_session(tracking=[response]))
    with pytest.raises(AsendiaApiError, match="client refused"):
        await client.async_get_parcel(ACTIVE_CODE)


@pytest.mark.parametrize(
    ("header", "expected"), [("12", 12.0), (None, None), ("Wed, 21 Oct", None)]
)
async def test_429_carries_retry_after(header, expected):
    response = _Response(429, {}, {"Retry-After": header} if header else {})
    client = AsendiaApiClient(_session(tracking=[response]))
    with pytest.raises(AsendiaApiError) as err:
        await client.async_get_parcel(ACTIVE_CODE)
    assert err.value.status_code == 429
    assert err.value.retry_after == expected


@pytest.mark.parametrize("body", ["not json", ["a", "list"]])
async def test_a_body_that_is_not_an_object_is_an_error(body):
    client = AsendiaApiClient(_session(tracking=[_Response(200, body)]))
    with pytest.raises(AsendiaApiError):
        await client.async_get_parcel(ACTIVE_CODE)


async def test_network_errors_propagate():
    client = AsendiaApiClient(_session(tracking=[aiohttp.ClientError("boom")]))
    with pytest.raises(aiohttp.ClientError):
        await client.async_get_parcel(ACTIVE_CODE)


# ---------------------------------------------------------------------------
# page failures
# ---------------------------------------------------------------------------


async def test_an_unreadable_page_warns_once_and_is_retried_later(caplog):
    session = _session(script=["<html>changed</html>"], tracking=[a1_chain_sample()])
    client = AsendiaApiClient(session)
    with (
        patch.object(api.time, "monotonic", return_value=1000.0),
        caplog.at_level(logging.WARNING),
    ):
        with pytest.raises(AsendiaApiError, match="tracker page unusable"):
            await client.async_get_parcel(ACTIVE_CODE)
        with pytest.raises(AsendiaApiError, match="tracker page unusable"):
            await client.async_get_parcel(ACTIVE_CODE)
    assert session.count("script") == 1
    assert caplog.text.count("tracking page changed") == 1

    session.routes["script"] = [script()]
    with patch.object(api.time, "monotonic", return_value=1000.0 + 61):
        assert await client.async_get_parcel(ACTIVE_CODE) == a1_chain_sample()


async def test_a_page_http_error_is_an_error():
    client = AsendiaApiClient(_session(script=[_Response(503, "down")]))
    with pytest.raises(AsendiaApiError) as err:
        await client.async_get_parcel(ACTIVE_CODE)
    assert err.value.status_code == 503


async def test_an_unreachable_page_is_remembered_as_an_api_error():
    session = _session(script=[aiohttp.ClientError("boom")])
    client = AsendiaApiClient(session)
    with patch.object(api.time, "monotonic", return_value=1000.0):
        with pytest.raises(aiohttp.ClientError):
            await client.async_get_parcel(ACTIVE_CODE)
        with pytest.raises(AsendiaApiError, match="tracker page unreachable"):
            await client.async_get_parcel(ACTIVE_CODE)
    assert session.count("script") == 1
