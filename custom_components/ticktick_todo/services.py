"""Service actions for the TickTick To-Do integration."""

from __future__ import annotations

import voluptuous as vol
from homeassistant.const import ATTR_ENTITY_ID
from homeassistant.core import HomeAssistant, ServiceCall, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import service as service_helper

from .const import (
    ATTR_ADD_VALUE,
    ATTR_DATE,
    ATTR_HABIT_ID,
    ATTR_VALUE,
    DOMAIN,
    SERVICE_HABIT_CHECKIN,
)
from .coordinator import TickTickDataUpdateCoordinator

SERVICE_HABIT_CHECKIN_SCHEMA = vol.Schema(
    {
        **cv.ENTITY_SERVICE_FIELDS,
        vol.Optional(ATTR_HABIT_ID): cv.string,
        vol.Optional(ATTR_VALUE): vol.Coerce(float),
        vol.Optional(ATTR_ADD_VALUE): vol.Coerce(float),
        vol.Optional(ATTR_DATE): cv.date,
    }
)


async def _async_extract_call_entity_ids(
    hass: HomeAssistant, call: ServiceCall
) -> set[str]:
    """Extract target entity IDs compatibly across HA 2025.x and 2026.x."""
    try:
        return await service_helper.async_extract_entity_ids(call)
    except TypeError:
        # Compatibility fallback for Home Assistant versions prior to 2025.10
        return await service_helper.async_extract_entity_ids(hass, call)


@callback
def async_setup_services(hass: HomeAssistant) -> None:
    """Register TickTick actions globally during integration setup."""
    if hass.services.has_service(DOMAIN, SERVICE_HABIT_CHECKIN):
        return

    async def _async_handle_habit_checkin(call: ServiceCall) -> None:
        """Handle the ticktick_todo.habit_checkin action call."""
        loaded_entries = hass.config_entries.async_loaded_entries(DOMAIN)
        coordinators: list[TickTickDataUpdateCoordinator] = [
            entry.runtime_data
            for entry in loaded_entries
            if getattr(entry, "runtime_data", None) is not None
        ]
        if not coordinators:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="no_active_config",
            )

        value: float | None = call.data.get(ATTR_VALUE)
        add_value: float | None = call.data.get(ATTR_ADD_VALUE)
        if value is not None and add_value is not None:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="mutually_exclusive_values",
            )

        target_date = call.data.get(ATTR_DATE)
        target_habits: list[str] = []

        if habit_id_arg := call.data.get(ATTR_HABIT_ID):
            target_habits.append(str(habit_id_arg))

        explicit_entity_ids = set(call.data.get(ATTR_ENTITY_ID) or ())
        extracted_entity_ids = await _async_extract_call_entity_ids(hass, call)

        for entity_id in sorted(extracted_entity_ids):
            state = hass.states.get(entity_id)
            if state and (h_id := state.attributes.get("habit_id")):
                target_habits.append(str(h_id))
            elif entity_id in explicit_entity_ids:
                raise ServiceValidationError(
                    translation_domain=DOMAIN,
                    translation_key="invalid_habit_entity",
                    translation_placeholders={"entity_id": entity_id},
                )

        # Deduplicate while preserving order (e.g., if area/label targeted switch + button)
        unique_targets = list(dict.fromkeys(target_habits))
        if not unique_targets:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="missing_habit_target",
            )

        for target in unique_targets:
            matched_coordinator: TickTickDataUpdateCoordinator | None = None
            for coord in coordinators:
                if coord.resolve_habit_id(target) is not None:
                    matched_coordinator = coord
                    break

            if matched_coordinator is None:
                raise ServiceValidationError(
                    translation_domain=DOMAIN,
                    translation_key="habit_not_found",
                    translation_placeholders={"habit": target},
                )

            await matched_coordinator.async_checkin_habit(
                target,
                value=value,
                add_value=add_value,
                target_date=target_date,
            )

    hass.services.async_register(
        DOMAIN,
        SERVICE_HABIT_CHECKIN,
        _async_handle_habit_checkin,
        schema=SERVICE_HABIT_CHECKIN_SCHEMA,
    )
