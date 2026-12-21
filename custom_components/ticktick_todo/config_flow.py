"""Config and options flow for the TickTick To-Do integration."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
import logging
from typing import Any

import aiohttp
import voluptuous as vol

from homeassistant.config_entries import (
    SOURCE_REAUTH,
    ConfigEntry,
    ConfigFlowResult,
)
from homeassistant.core import callback
from homeassistant.helpers import config_entry_oauth2_flow
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    BooleanSelector,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
)

from .const import (
    API_BASE_URL,
    CONF_ENABLE_HABITS,
    CONF_UPDATE_INTERVAL,
    DEFAULT_ENABLE_HABITS,
    DEFAULT_UPDATE_INTERVAL_SECONDS,
    DOMAIN,
    INBOX_PROJECT_ID,
    MAX_UPDATE_INTERVAL_SECONDS,
    MIN_UPDATE_INTERVAL_SECONDS,
    OAUTH_SCOPES,
    REQUEST_TIMEOUT,
)

try:
    from homeassistant.config_entries import (
        OptionsFlowWithReload as _OptionsFlowBase,
    )

    HAS_OPTIONS_FLOW_WITH_RELOAD = True
except ImportError:
    from homeassistant.config_entries import OptionsFlow as _OptionsFlowBase

    HAS_OPTIONS_FLOW_WITH_RELOAD = False

_LOGGER = logging.getLogger(__name__)


def _extract_account_unique_id(inbox_data: Any) -> str | None:
    """Derive a stable TickTick account unique_id from /project/inbox/data if present."""
    if not isinstance(inbox_data, dict):
        return None

    candidates: list[str] = []
    project = inbox_data.get("project")
    if isinstance(project, dict) and isinstance(project.get("id"), str):
        candidates.append(project["id"])

    for list_key in ("tasks", "completed"):
        items = inbox_data.get(list_key)
        if isinstance(items, list):
            for task in items:
                if isinstance(task, dict) and isinstance(
                    task.get("projectId"), str
                ):
                    candidates.append(task["projectId"])
                    break

    for candidate in candidates:
        cleaned = candidate.strip()
        if cleaned.startswith(INBOX_PROJECT_ID) and len(cleaned) > len(
            INBOX_PROJECT_ID
        ):
            return cleaned

    return None


class TickTickOAuth2FlowHandler(
    config_entry_oauth2_flow.AbstractOAuth2FlowHandler, domain=DOMAIN
):
    """Handle standard OAuth2 flow for TickTick."""

    DOMAIN = DOMAIN

    @property
    def logger(self) -> logging.Logger:
        """Return logger."""
        return _LOGGER

    @property
    def extra_authorize_data(self) -> dict[str, Any]:
        """Extra data that needs to be appended to the authorize URL."""
        return {"scope": OAUTH_SCOPES}

    @staticmethod
    @callback
    def async_get_options_flow(
        config_entry: ConfigEntry,
    ) -> TickTickOptionsFlowHandler:
        """Return the options flow handler."""
        return TickTickOptionsFlowHandler()

    async def _async_resolve_account_unique_id(
        self, data: dict[str, Any]
    ) -> str | None:
        """Best-effort lookup of a stable account ID without blocking setup."""
        token = data.get("token")
        access_token = (
            token.get("access_token") if isinstance(token, dict) else None
        )
        if not access_token:
            return None

        session = async_get_clientsession(self.hass)
        headers = {"Authorization": f"Bearer {access_token}"}
        try:
            async with asyncio.timeout(REQUEST_TIMEOUT):
                async with session.get(
                    f"{API_BASE_URL}/project/{INBOX_PROJECT_ID}/data",
                    headers=headers,
                ) as resp:
                    if resp.status != 200:
                        return None
                    payload = await resp.json()
                    return _extract_account_unique_id(payload)
        except (aiohttp.ClientError, TimeoutError, ValueError):
            return None

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """Perform reauth upon an API authentication error."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Confirm reauth dialog."""
        if user_input is None:
            return self.async_show_form(step_id="reauth_confirm")
        return await self.async_step_user()

    async def async_oauth_create_entry(
        self, data: dict[str, Any]
    ) -> ConfigFlowResult:
        """Create an oauth config entry or update existing entry for reauth."""
        account_id = await self._async_resolve_account_unique_id(data)

        if self.source == SOURCE_REAUTH:
            reauth_entry = self._get_reauth_entry()
            if account_id:
                await self.async_set_unique_id(account_id)
                if reauth_entry.unique_id:
                    self._abort_if_unique_id_mismatch(
                        reason="reauth_account_mismatch"
                    )
                else:
                    # Seamless upgrade for existing entries created before unique_id support
                    existing = self.hass.config_entries.async_entry_for_domain_unique_id(
                        DOMAIN, account_id
                    )
                    if existing is None:
                        self.hass.config_entries.async_update_entry(
                            reauth_entry, unique_id=account_id
                        )
            return self.async_update_reload_and_abort(
                reauth_entry,
                data=data,
            )

        if account_id:
            await self.async_set_unique_id(account_id)
            self._abort_if_unique_id_configured()

        return await super().async_oauth_create_entry(data)


class TickTickOptionsFlowHandler(_OptionsFlowBase):
    """Handle options flow for the TickTick To-Do integration."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Manage TickTick options."""
        if user_input is not None:
            normalized = {
                CONF_UPDATE_INTERVAL: int(user_input[CONF_UPDATE_INTERVAL]),
                CONF_ENABLE_HABITS: bool(user_input[CONF_ENABLE_HABITS]),
            }
            return self.async_create_entry(data=normalized)

        current_interval = self.config_entry.options.get(
            CONF_UPDATE_INTERVAL, DEFAULT_UPDATE_INTERVAL_SECONDS
        )
        current_enable_habits = self.config_entry.options.get(
            CONF_ENABLE_HABITS, DEFAULT_ENABLE_HABITS
        )

        schema = vol.Schema(
            {
                vol.Required(
                    CONF_UPDATE_INTERVAL, default=current_interval
                ): NumberSelector(
                    NumberSelectorConfig(
                        min=MIN_UPDATE_INTERVAL_SECONDS,
                        max=MAX_UPDATE_INTERVAL_SECONDS,
                        step=10,
                        unit_of_measurement="s",
                        mode=NumberSelectorMode.BOX,
                    )
                ),
                vol.Required(
                    CONF_ENABLE_HABITS, default=current_enable_habits
                ): BooleanSelector(),
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema)
