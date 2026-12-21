"""Diagnostics support for the TickTick To-Do integration."""

from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.core import HomeAssistant

from . import TickTickConfigEntry

TO_REDACT = {
    "access_token",
    "client_id",
    "client_secret",
    "code",
    "id_token",
    "refresh_token",
    "token",
}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: TickTickConfigEntry
) -> dict[str, Any]:
    """Return anonymized diagnostics for a TickTick config entry."""
    coordinator = entry.runtime_data

    projects_summary: list[dict[str, Any]] = []
    for project_id, project_info in coordinator.projects.items():
        tasks_container = project_info.get("tasks", {})
        projects_summary.append(
            {
                "is_default_inbox": bool(
                    project_info.get("is_default_inbox", False)
                ),
                "has_id": bool(project_id),
                "open_tasks_count": len(tasks_container.get("tasks", [])),
                "completed_tasks_count": len(
                    tasks_container.get("completed", [])
                ),
            }
        )

    habits_summary: list[dict[str, Any]] = []
    for habit_info in coordinator.habits.values():
        habit = habit_info.get("habit", {})
        habits_summary.append(
            {
                "type": habit.get("type", "Boolean"),
                "goal": habit_info.get("goal"),
                "step": habit_info.get("step"),
                "unit": habit_info.get("unit"),
                "is_completed_today": habit_info.get(
                    "is_completed_today", False
                ),
            }
        )

    return {
        "entry": {
            "version": entry.version,
            "has_unique_id": entry.unique_id is not None,
            "data": async_redact_data(dict(entry.data), TO_REDACT),
            "options": dict(entry.options),
        },
        "coordinator": {
            "last_update_success": coordinator.last_update_success,
            "update_interval_seconds": (
                coordinator.update_interval.total_seconds()
                if coordinator.update_interval
                else None
            ),
            "enable_habits": coordinator.enable_habits,
            "project_count": len(coordinator.projects),
            "habit_count": len(coordinator.habits),
            "projects": projects_summary,
            "habits": habits_summary,
        },
    }
