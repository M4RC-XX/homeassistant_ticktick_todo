"""Shared base entities for the TickTick To-Do integration."""

from __future__ import annotations

from typing import Any

from homeassistant.core import callback
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import TickTickDataUpdateCoordinator


class TickTickEntity(CoordinatorEntity[TickTickDataUpdateCoordinator]):
    """Base entity for all TickTick entities."""

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: TickTickDataUpdateCoordinator,
        entry_id: str,
    ) -> None:
        """Initialize the shared TickTick entity metadata."""
        super().__init__(coordinator)
        self._entry_id = entry_id
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry_id)},
            name="TickTick",
            manufacturer="TickTick",
            model="Open API v1",
            entry_type=DeviceEntryType.SERVICE,
            configuration_url="https://ticktick.com",
        )


class TickTickHabitEntity(TickTickEntity):
    """Base entity for TickTick Habit entities."""

    def __init__(
        self,
        coordinator: TickTickDataUpdateCoordinator,
        habit_info: dict[str, Any],
        habit_id: str,
        entry_id: str,
    ) -> None:
        """Initialize the TickTick Habit base entity."""
        super().__init__(coordinator, entry_id)
        self._habit_id = habit_id
        habit_name = str(habit_info.get("habit", {}).get("name") or habit_id)
        self._attr_translation_placeholders = {"habit_name": habit_name}

    @property
    def _habit_info(self) -> dict[str, Any]:
        """Return current habit info from the coordinator."""
        return self.coordinator.habits.get(self._habit_id, {})

    @property
    def available(self) -> bool:
        """Return True if the habit entity is available."""
        return super().available and self._habit_id in self.coordinator.habits

    @callback
    def _handle_coordinator_update(self) -> None:
        """Update dynamic habit name placeholder on coordinator refresh."""
        if info := self._habit_info:
            habit_name = str(info.get("habit", {}).get("name") or self._habit_id)
            self._attr_translation_placeholders = {"habit_name": habit_name}
        super()._handle_coordinator_update()
