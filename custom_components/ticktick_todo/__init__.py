"""The TickTick To-Do integration."""

from __future__ import annotations

import aiohttp
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady
from homeassistant.helpers import config_entry_oauth2_flow
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.typing import ConfigType

from .api import TickTickApiClient
from .config_flow import HAS_OPTIONS_FLOW_WITH_RELOAD
from .const import DOMAIN
from .coordinator import TickTickDataUpdateCoordinator
from .services import async_setup_services

PLATFORMS: list[Platform] = [
    Platform.TODO,
    Platform.SWITCH,
    Platform.NUMBER,
    Platform.BUTTON,
]

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

type TickTickConfigEntry = ConfigEntry[TickTickDataUpdateCoordinator]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Set up the TickTick To-Do integration."""
    async_setup_services(hass)
    return True


async def _async_update_listener(
    hass: HomeAssistant, entry: TickTickConfigEntry
) -> None:
    """Reload config entry when options change (fallback for HA < 2025.8)."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_setup_entry(
    hass: HomeAssistant, entry: TickTickConfigEntry
) -> bool:
    """Set up TickTick To-Do from a config entry."""
    implementation = (
        await config_entry_oauth2_flow.async_get_config_entry_implementation(
            hass, entry
        )
    )
    session = config_entry_oauth2_flow.OAuth2Session(
        hass, entry, implementation
    )

    try:
        await session.async_ensure_token_valid()
    except (ConfigEntryAuthFailed, ConfigEntryNotReady):
        raise
    except aiohttp.ClientResponseError as err:
        if 400 <= err.status < 500 and err.status != 429:
            raise ConfigEntryAuthFailed(
                f"TickTick OAuth2 token validation failed ({err.status})"
            ) from err
        raise ConfigEntryNotReady(
            f"Temporary error refreshing TickTick OAuth2 token ({err.status})"
        ) from err
    except (aiohttp.ClientError, TimeoutError) as err:
        raise ConfigEntryNotReady(
            f"Network error refreshing TickTick OAuth2 token: {err}"
        ) from err

    api_client = TickTickApiClient(hass, session)
    coordinator = TickTickDataUpdateCoordinator(hass, entry, api_client)

    await coordinator.async_config_entry_first_refresh()

    entry.runtime_data = coordinator

    if not HAS_OPTIONS_FLOW_WITH_RELOAD:
        entry.async_on_unload(
            entry.add_update_listener(_async_update_listener)
        )

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(
    hass: HomeAssistant, entry: TickTickConfigEntry
) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
