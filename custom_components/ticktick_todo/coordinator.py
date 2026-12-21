"""DataUpdateCoordinator for the TickTick To-Do integration."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
import datetime
import logging
from typing import Any, NoReturn

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import (
    ConfigEntryAuthFailed,
    ConfigEntryNotReady,
    HomeAssistantError,
    ServiceValidationError,
)
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import (
    TickTickApiClient,
    TickTickApiError,
    TickTickForbiddenError,
    TickTickRateLimitError,
)
from .const import (
    CONF_ENABLE_HABITS,
    CONF_UPDATE_INTERVAL,
    DEFAULT_ENABLE_HABITS,
    DEFAULT_UPDATE_INTERVAL_SECONDS,
    DOMAIN,
    HABIT_CHECKIN_COMPLETED,
    HABIT_STATUS_ACTIVE,
    INBOX_PROJECT_ID,
    MAX_UPDATE_INTERVAL_SECONDS,
    MIN_UPDATE_INTERVAL_SECONDS,
)

_LOGGER = logging.getLogger(__name__)


@dataclass
class TickTickData:
    """Typed container for TickTick coordinator state."""

    projects: dict[str, dict[str, Any]] = field(default_factory=dict)
    habits: dict[str, dict[str, Any]] = field(default_factory=dict)


def _raise_update_failed(
    message: str,
    *,
    retry_after: float | None = None,
    cause: BaseException | None = None,
) -> NoReturn:
    """Raise UpdateFailed with retry_after support on HA 2025.12+ and fallback for older HA."""
    if retry_after is not None:
        try:
            err = UpdateFailed(message, retry_after=retry_after)
        except TypeError:
            err = UpdateFailed(message)
    else:
        err = UpdateFailed(message)

    if cause is not None:
        raise err from cause
    raise err


def _build_project_entry(
    project_id: str,
    project_name: str,
    is_default_inbox: bool,
    data: dict[str, Any],
) -> dict[str, Any]:
    """Normalize raw TickTick project data into the coordinator cache structure."""
    task_map: dict[str, str] = {}
    tasks_by_id: dict[str, dict[str, Any]] = {}
    all_tasks = data.get("tasks", []) + data.get("completed", [])
    for task in all_tasks:
        task_id = task.get("id")
        if not task_id:
            continue
        task_map[task_id] = task.get("projectId", project_id)
        tasks_by_id[task_id] = task

    return {
        "name": project_name,
        "is_default_inbox": is_default_inbox,
        "tasks": data,
        "task_map": task_map,
        "tasks_by_id": tasks_by_id,
    }


def extract_checkin_for_stamp(
    checkins_response: Any,
    habit_id: str,
    target_stamp: int,
) -> dict[str, Any] | None:
    """Extract the latest check-in entry for a given habit and YYYYMMDD stamp."""
    entries: list[dict[str, Any]] = []

    if isinstance(checkins_response, list):
        for item in checkins_response:
            if isinstance(item, dict) and item.get("habitId") == habit_id:
                raw = item.get("checkins")
                if isinstance(raw, list):
                    entries.extend(c for c in raw if isinstance(c, dict))
    elif isinstance(checkins_response, dict):
        container = checkins_response.get("checkins", checkins_response)
        if isinstance(container, dict):
            raw = container.get(habit_id)
            if isinstance(raw, list):
                entries.extend(c for c in raw if isinstance(c, dict))

    matching = [entry for entry in entries if entry.get("stamp") == target_stamp]
    return matching[-1] if matching else None


class TickTickDataUpdateCoordinator(DataUpdateCoordinator[TickTickData]):
    """Coordinator to manage fetching TickTick projects, tasks, and habits."""

    config_entry: ConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        client: TickTickApiClient,
    ) -> None:
        """Initialize the TickTick data coordinator."""
        raw_interval = entry.options.get(
            CONF_UPDATE_INTERVAL, DEFAULT_UPDATE_INTERVAL_SECONDS
        )
        try:
            interval_seconds = int(raw_interval)
        except (TypeError, ValueError):
            interval_seconds = DEFAULT_UPDATE_INTERVAL_SECONDS
        interval_seconds = max(
            MIN_UPDATE_INTERVAL_SECONDS,
            min(interval_seconds, MAX_UPDATE_INTERVAL_SECONDS),
        )

        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN}_{entry.entry_id}",
            update_interval=datetime.timedelta(seconds=interval_seconds),
        )
        self.client = client
        self.enable_habits: bool = bool(
            entry.options.get(CONF_ENABLE_HABITS, DEFAULT_ENABLE_HABITS)
        )
        self._habits_forbidden_logged = False

    @property
    def projects(self) -> dict[str, dict[str, Any]]:
        """Return cached projects dictionary."""
        return self.data.projects if self.data else {}

    @property
    def habits(self) -> dict[str, dict[str, Any]]:
        """Return cached habits dictionary."""
        return self.data.habits if self.data else {}

    async def _async_fetch_habits_data(self) -> dict[str, dict[str, Any]]:
        """Fetch active habits and their check-in status for today."""
        if not self.enable_habits:
            return {}

        cached_habits = self.habits

        try:
            raw_habits = await self.client.async_get_habits()
        except (ConfigEntryAuthFailed, ConfigEntryNotReady, TickTickRateLimitError):
            raise
        except TickTickForbiddenError as err:
            if not self._habits_forbidden_logged:
                _LOGGER.info(
                    "TickTick habit endpoint is not accessible for this account/token (%s); skipping habits",
                    err,
                )
                self._habits_forbidden_logged = True
            return {}
        except TickTickApiError as err:
            _LOGGER.warning("Could not load TickTick habits: %s", err)
            return cached_habits

        self._habits_forbidden_logged = False

        active_habits = [
            h
            for h in raw_habits
            if isinstance(h, dict)
            and h.get("id")
            and h.get("status", HABIT_STATUS_ACTIVE) == HABIT_STATUS_ACTIVE
        ]

        if not active_habits:
            return {}

        today_stamp = int(dt_util.now().strftime("%Y%m%d"))
        habit_ids = [str(h["id"]) for h in active_habits]

        try:
            checkins_response = await self.client.async_get_habit_checkins(
                habit_ids, today_stamp, today_stamp
            )
        except (ConfigEntryAuthFailed, ConfigEntryNotReady, TickTickRateLimitError):
            raise
        except TickTickApiError as err:
            _LOGGER.warning(
                "Could not load TickTick habit check-ins (preserving cached state): %s",
                err,
            )
            # Preserve cached values instead of falsely resetting all habits to 0 / off
            if cached_habits:
                return cached_habits
            checkins_response = []

        habits_data: dict[str, dict[str, Any]] = {}
        for habit in active_habits:
            h_id = str(habit["id"])
            goal = float(habit.get("goal") or 1.0)
            step = float(habit.get("step") or 1.0)
            unit = habit.get("unit") or None

            today_checkin = extract_checkin_for_stamp(
                checkins_response, h_id, today_stamp
            )
            current_value = (
                float(today_checkin.get("value", 0.0))
                if today_checkin is not None
                else 0.0
            )
            checkin_status = (
                today_checkin.get("status", 0)
                if today_checkin is not None
                else 0
            )
            is_completed_today = (
                current_value >= goal or checkin_status == HABIT_CHECKIN_COMPLETED
            )

            habits_data[h_id] = {
                "habit": habit,
                "today_stamp": today_stamp,
                "today_checkin": today_checkin,
                "current_value": current_value,
                "goal": goal,
                "step": step,
                "unit": unit,
                "is_completed_today": is_completed_today,
            }

        return habits_data

    async def _async_update_data(self) -> TickTickData:
        """Fetch all projects, tasks, and habits from TickTick."""
        try:
            projects = await self.client.async_get_projects()
        except (ConfigEntryAuthFailed, ConfigEntryNotReady):
            raise
        except TickTickRateLimitError as err:
            _raise_update_failed(
                str(err), retry_after=err.retry_after, cause=err
            )
        except TickTickApiError as err:
            _raise_update_failed(
                f"Error communicating with TickTick API: {err}", cause=err
            )

        # Add the default Inbox project if TickTick does not list it explicitly
        if not any(p.get("id") == INBOX_PROJECT_ID for p in projects):
            projects.append(
                {
                    "id": INBOX_PROJECT_ID,
                    "name": "Inbox",
                    "is_default_inbox": True,
                }
            )

        cached_projects = self.projects

        async def _async_fetch_project(
            project: dict[str, Any],
        ) -> tuple[str, dict[str, Any] | None, bool]:
            p_id: str = project["id"]
            try:
                data = await self.client.async_get_project_data(p_id)
            except (
                ConfigEntryAuthFailed,
                ConfigEntryNotReady,
                TickTickRateLimitError,
            ):
                raise
            except TickTickApiError as err:
                _LOGGER.warning(
                    "Failed to load data for TickTick project '%s' (%s): %s",
                    project.get("name", p_id),
                    p_id,
                    err,
                )
                if p_id in cached_projects:
                    return p_id, cached_projects[p_id], True
                return p_id, None, True

            return (
                p_id,
                _build_project_entry(
                    p_id,
                    project.get("name", p_id),
                    bool(project.get("is_default_inbox", False)),
                    data,
                ),
                False,
            )

        try:
            project_results, habits_data = await asyncio.gather(
                asyncio.gather(
                    *(_async_fetch_project(project) for project in projects)
                ),
                self._async_fetch_habits_data(),
            )
        except (ConfigEntryAuthFailed, ConfigEntryNotReady):
            raise
        except TickTickRateLimitError as err:
            _raise_update_failed(
                str(err), retry_after=err.retry_after, cause=err
            )
        except Exception as err:
            _raise_update_failed(
                f"Unexpected error fetching TickTick data: {err}", cause=err
            )

        full_projects: dict[str, dict[str, Any]] = {}
        failed_count = 0
        for p_id, project_data, failed in project_results:
            if failed:
                failed_count += 1
            if project_data is not None:
                full_projects[p_id] = project_data

        if projects and failed_count == len(projects) and not full_projects:
            _raise_update_failed("Failed to load data for all TickTick projects")

        return TickTickData(projects=full_projects, habits=habits_data)

    async def async_refresh_project(self, project_id: str) -> None:
        """Refresh a single project without re-polling every project and habit."""
        if not self.data or project_id not in self.data.projects:
            await self.async_request_refresh()
            return

        existing = self.data.projects[project_id]
        try:
            raw_data = await self.client.async_get_project_data(project_id)
        except ConfigEntryAuthFailed:
            raise
        except TickTickApiError as err:
            _LOGGER.debug(
                "Selective refresh for project %s failed (%s), falling back to full refresh",
                project_id,
                err,
            )
            await self.async_request_refresh()
            return

        updated_projects = dict(self.data.projects)
        updated_projects[project_id] = _build_project_entry(
            project_id,
            existing.get("name", project_id),
            bool(existing.get("is_default_inbox", False)),
            raw_data,
        )
        self.async_set_updated_data(
            TickTickData(projects=updated_projects, habits=self.data.habits)
        )

    async def async_refresh_habits(self) -> None:
        """Refresh only habits without re-polling every project."""
        if not self.data:
            await self.async_request_refresh()
            return

        try:
            habits_data = await self._async_fetch_habits_data()
        except ConfigEntryAuthFailed:
            raise
        except TickTickApiError as err:
            _LOGGER.debug(
                "Selective refresh for habits failed (%s), falling back to full refresh",
                err,
            )
            await self.async_request_refresh()
            return

        self.async_set_updated_data(
            TickTickData(projects=self.data.projects, habits=habits_data)
        )

    def resolve_habit_id(self, habit_id_or_name: str) -> str | None:
        """Resolve a habit ID from an exact ID or case-insensitive habit name."""
        cleaned = habit_id_or_name.strip()
        if cleaned in self.habits:
            return cleaned

        lowered = cleaned.lower()
        for h_id, h_info in self.habits.items():
            name = str(h_info.get("habit", {}).get("name", "")).strip().lower()
            if name == lowered:
                return h_id
        return None

    async def async_checkin_habit(
        self,
        habit_id_or_name: str,
        *,
        value: float | None = None,
        add_value: float | None = None,
        target_date: datetime.date | None = None,
    ) -> None:
        """Perform a habit check-in or add progress/time towards a habit."""
        if value is not None and add_value is not None:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="mutually_exclusive_values",
            )

        habit_id = self.resolve_habit_id(habit_id_or_name)
        if habit_id is None:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="habit_not_found",
                translation_placeholders={"habit": habit_id_or_name},
            )

        habit_info = self.habits.get(habit_id)
        goal = float(habit_info["goal"]) if habit_info else 1.0
        today_date = dt_util.now().date()
        checkin_date = target_date or today_date
        target_stamp = int(checkin_date.strftime("%Y%m%d"))

        base_value = 0.0
        if habit_info and checkin_date == today_date:
            base_value = float(habit_info.get("current_value", 0.0))
        elif add_value is not None:
            # Fetch existing value for the custom target_date so add_value is accurate
            try:
                resp = await self.client.async_get_habit_checkins(
                    [habit_id], target_stamp, target_stamp
                )
                entry = extract_checkin_for_stamp(resp, habit_id, target_stamp)
                if entry is not None:
                    base_value = float(entry.get("value", 0.0))
            except ConfigEntryAuthFailed:
                raise
            except TickTickApiError:
                base_value = 0.0

        if value is not None:
            new_value = max(0.0, float(value))
        elif add_value is not None:
            new_value = max(0.0, base_value + float(add_value))
        else:
            new_value = goal

        status = (
            HABIT_CHECKIN_COMPLETED
            if new_value >= goal and goal > 0
            else 0
        )
        now_iso = dt_util.utcnow().strftime("%Y-%m-%dT%H:%M:%S.000+0000")

        payload: dict[str, Any] = {
            "stamp": target_stamp,
            "value": new_value,
            "goal": goal,
            "status": status,
            "time": now_iso,
            "opTime": now_iso,
        }

        try:
            await self.client.async_checkin_habit(habit_id, payload)
        except ConfigEntryAuthFailed:
            raise
        except TickTickApiError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="habit_checkin_failed",
                translation_placeholders={
                    "habit": habit_id_or_name,
                    "error": str(err),
                },
            ) from err

        await self.async_refresh_habits()
