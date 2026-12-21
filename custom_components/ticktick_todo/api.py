"""API client for the TickTick Open API v1."""

from __future__ import annotations

import asyncio
import datetime
from email.utils import parsedate_to_datetime
import json
from typing import Any

import aiohttp

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady
from homeassistant.helpers import config_entry_oauth2_flow
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .const import (
    API_BASE_URL,
    DEFAULT_RETRY_AFTER_SECONDS,
    MAX_CONCURRENT_REQUESTS,
    REQUEST_TIMEOUT,
)

_MAX_ERROR_BODY_LENGTH = 500
_MAX_RETRY_AFTER_SECONDS = 3600.0


class TickTickApiError(Exception):
    """Exception raised for general TickTick API errors."""


class TickTickForbiddenError(TickTickApiError):
    """Exception raised when TickTick denies access (HTTP 403) to an endpoint."""


class TickTickRateLimitError(TickTickApiError):
    """Exception raised when TickTick rate-limits requests (HTTP 429)."""

    def __init__(self, message: str, *, retry_after: float) -> None:
        """Initialize the rate limit error with a backoff duration in seconds."""
        super().__init__(message)
        self.retry_after = retry_after


def parse_retry_after(header_value: str | None) -> float:
    """Parse an HTTP Retry-After header (seconds or HTTP-date) into seconds."""
    if not header_value:
        return DEFAULT_RETRY_AFTER_SECONDS

    cleaned = header_value.strip()
    try:
        seconds = float(cleaned)
        if seconds > 0:
            return min(seconds, _MAX_RETRY_AFTER_SECONDS)
    except ValueError:
        pass

    try:
        target_dt = parsedate_to_datetime(cleaned)
        if target_dt.tzinfo is None:
            target_dt = target_dt.replace(tzinfo=datetime.timezone.utc)
        delta = (
            target_dt - datetime.datetime.now(datetime.timezone.utc)
        ).total_seconds()
        if delta > 0:
            return min(delta, _MAX_RETRY_AFTER_SECONDS)
    except (TypeError, ValueError, OverflowError):
        pass

    return DEFAULT_RETRY_AFTER_SECONDS


class TickTickApiClient:
    """Client to interact with the TickTick Open API v1."""

    def __init__(
        self,
        hass: HomeAssistant,
        session: config_entry_oauth2_flow.OAuth2Session,
    ) -> None:
        """Initialize the API client."""
        self._hass = hass
        self._session = session
        self._semaphore = asyncio.Semaphore(MAX_CONCURRENT_REQUESTS)

    async def _async_get_headers(self) -> dict[str, str]:
        """Ensure the OAuth2 token is valid and return authorization headers."""
        try:
            await self._session.async_ensure_token_valid()
        except (ConfigEntryAuthFailed, ConfigEntryNotReady):
            # Covers HA 2026.3+ OAuth2TokenRequestReauthError & OAuth2TokenRequestTransientError
            raise
        except aiohttp.ClientResponseError as err:
            if err.status in (400, 401, 403):
                raise ConfigEntryAuthFailed(
                    f"TickTick token refresh failed ({err.status})"
                ) from err
            if err.status == 429:
                retry_after = parse_retry_after(
                    err.headers.get("Retry-After") if err.headers else None
                )
                raise TickTickRateLimitError(
                    "TickTick rate limit exceeded while refreshing access token",
                    retry_after=retry_after,
                ) from err
            raise TickTickApiError(
                f"Error refreshing TickTick access token (HTTP {err.status})"
            ) from err
        except (aiohttp.ClientError, TimeoutError) as err:
            raise TickTickApiError(
                f"Network error while refreshing TickTick token: {err}"
            ) from err

        access_token = self._session.token.get("access_token")
        if not access_token:
            raise ConfigEntryAuthFailed("Missing access token in TickTick session")

        return {
            "Authorization": f"Bearer {access_token}",
            "Content-Type": "application/json",
        }

    async def _async_request(
        self,
        method: str,
        endpoint: str,
        json_data: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
    ) -> Any:
        """Execute an HTTP request against the TickTick Open API."""
        headers = await self._async_get_headers()
        client = async_get_clientsession(self._hass)
        url = f"{API_BASE_URL}{endpoint}"

        try:
            async with self._semaphore, asyncio.timeout(REQUEST_TIMEOUT):
                async with client.request(
                    method,
                    url,
                    headers=headers,
                    json=json_data,
                    params=params,
                ) as resp:
                    if resp.status == 401:
                        raise ConfigEntryAuthFailed(
                            "TickTick authentication failed (401)"
                        )
                    if resp.status == 403:
                        raise TickTickForbiddenError(
                            f"TickTick API denied access to {method} {endpoint} (403)"
                        )
                    if resp.status == 429:
                        retry_after = parse_retry_after(
                            resp.headers.get("Retry-After")
                        )
                        raise TickTickRateLimitError(
                            f"TickTick API rate limit exceeded on {method} {endpoint}",
                            retry_after=retry_after,
                        )
                    if resp.status not in (200, 201, 204):
                        body = (await resp.text())[:_MAX_ERROR_BODY_LENGTH]
                        raise TickTickApiError(
                            f"TickTick API request {method} {endpoint} failed with status {resp.status}: {body}"
                        )
                    if resp.status == 204 or resp.content_length == 0:
                        return None
                    # Some TickTick endpoints (like /complete or DELETE) return empty bodies with 200 OK
                    text = await resp.text()
                    if not text.strip():
                        return None
                    try:
                        return json.loads(text)
                    except json.JSONDecodeError as err:
                        raise TickTickApiError(
                            f"Invalid JSON response from TickTick API ({method} {endpoint})"
                        ) from err
        except (ConfigEntryAuthFailed, ConfigEntryNotReady, TickTickApiError):
            raise
        except (aiohttp.ClientError, TimeoutError) as err:
            raise TickTickApiError(
                f"Error communicating with TickTick API ({method} {endpoint}): {err}"
            ) from err

    # --- Project & Task Endpoints ---

    async def async_get_projects(self) -> list[dict[str, Any]]:
        """Fetch all user projects."""
        result = await self._async_request("GET", "/project")
        return result if isinstance(result, list) else []

    async def async_get_project_data(self, project_id: str) -> dict[str, Any]:
        """Fetch project details and tasks for a specific project."""
        result = await self._async_request("GET", f"/project/{project_id}/data")
        return result if isinstance(result, dict) else {}

    async def async_create_task(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Create a new task."""
        result = await self._async_request("POST", "/task", json_data=payload)
        return result if isinstance(result, dict) else {}

    async def async_update_task(
        self, task_id: str, payload: dict[str, Any]
    ) -> dict[str, Any]:
        """Update an existing task."""
        result = await self._async_request(
            "POST", f"/task/{task_id}", json_data=payload
        )
        return result if isinstance(result, dict) else {}

    async def async_complete_task(self, project_id: str, task_id: str) -> None:
        """Mark a task as completed."""
        await self._async_request(
            "POST", f"/project/{project_id}/task/{task_id}/complete"
        )

    async def async_delete_task(self, project_id: str, task_id: str) -> None:
        """Delete a task permanently."""
        await self._async_request(
            "DELETE", f"/project/{project_id}/task/{task_id}"
        )

    # --- Habit Endpoints ---

    async def async_get_habits(self) -> list[dict[str, Any]]:
        """Fetch all habits for the user."""
        result = await self._async_request("GET", "/habit")
        return result if isinstance(result, list) else []

    async def async_get_habit_checkins(
        self,
        habit_ids: list[str],
        from_stamp: int,
        to_stamp: int,
    ) -> Any:
        """Fetch check-in records for the given habits and date range (YYYYMMDD)."""
        if not habit_ids:
            return []
        params = {
            "habitIds": ",".join(habit_ids),
            "from": str(from_stamp),
            "to": str(to_stamp),
        }
        return await self._async_request("GET", "/habit/checkins", params=params)

    async def async_checkin_habit(
        self,
        habit_id: str,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        """Create or update a habit check-in."""
        result = await self._async_request(
            "POST", f"/habit/{habit_id}/checkin", json_data=payload
        )
        return result if isinstance(result, dict) else {}
