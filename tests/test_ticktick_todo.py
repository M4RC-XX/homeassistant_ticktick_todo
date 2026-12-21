"""Unit tests for TickTick To-Do helpers, parsing, and compatibility guarantees."""

from __future__ import annotations

from dataclasses import dataclass
import datetime
from enum import IntFlag, StrEnum
import json
from pathlib import Path
import sys
import types
import unittest

REPO_ROOT = Path(__file__).resolve().parent.parent
INTEGRATION_DIR = REPO_ROOT / "custom_components" / "ticktick_todo"


def _install_ha_stubs() -> None:
    """Install lightweight Home Assistant stubs when HA is not installed locally."""
    if "homeassistant" in sys.modules:
        return

    ha = types.ModuleType("homeassistant")
    sys.modules["homeassistant"] = ha

    # aiohttp stub (only needed if aiohttp is not installed in the test runner)
    if "aiohttp" not in sys.modules:
        aiohttp_mod = types.ModuleType("aiohttp")

        class ClientError(Exception):
            pass

        class ClientResponseError(ClientError):
            def __init__(self, status: int = 500, headers: dict | None = None) -> None:
                super().__init__(f"HTTP {status}")
                self.status = status
                self.headers = headers or {}

        aiohttp_mod.ClientError = ClientError
        aiohttp_mod.ClientResponseError = ClientResponseError
        sys.modules["aiohttp"] = aiohttp_mod

    # voluptuous stub
    if "voluptuous" not in sys.modules:
        vol_mod = types.ModuleType("voluptuous")
        vol_mod.Schema = lambda x, **kw: x
        vol_mod.Optional = lambda x, **kw: x
        vol_mod.Required = lambda x, **kw: x
        vol_mod.Coerce = lambda t: t
        sys.modules["voluptuous"] = vol_mod

    # homeassistant.const
    const_mod = types.ModuleType("homeassistant.const")
    const_mod.ATTR_ENTITY_ID = "entity_id"

    class Platform(StrEnum):
        TODO = "todo"
        SWITCH = "switch"
        NUMBER = "number"
        BUTTON = "button"

    const_mod.Platform = Platform
    sys.modules["homeassistant.const"] = const_mod

    # homeassistant.core
    core_mod = types.ModuleType("homeassistant.core")
    core_mod.HomeAssistant = object
    core_mod.ServiceCall = object
    core_mod.callback = lambda fn: fn
    sys.modules["homeassistant.core"] = core_mod

    # homeassistant.exceptions
    exc_mod = types.ModuleType("homeassistant.exceptions")

    class HomeAssistantError(Exception):
        def __init__(self, *args, **kwargs) -> None:
            super().__init__(*args)
            self.translation_domain = kwargs.get("translation_domain")
            self.translation_key = kwargs.get("translation_key")
            self.translation_placeholders = kwargs.get("translation_placeholders")

    class ServiceValidationError(HomeAssistantError):
        pass

    class ConfigEntryAuthFailed(HomeAssistantError):
        pass

    class ConfigEntryNotReady(HomeAssistantError):
        pass

    exc_mod.HomeAssistantError = HomeAssistantError
    exc_mod.ServiceValidationError = ServiceValidationError
    exc_mod.ConfigEntryAuthFailed = ConfigEntryAuthFailed
    exc_mod.ConfigEntryNotReady = ConfigEntryNotReady
    sys.modules["homeassistant.exceptions"] = exc_mod

    # homeassistant.config_entries
    ce_mod = types.ModuleType("homeassistant.config_entries")
    ce_mod.SOURCE_REAUTH = "reauth"

    class ConfigEntry:
        def __class_getitem__(cls, item):
            return cls

    class OptionsFlowWithReload:
        pass

    ce_mod.ConfigEntry = ConfigEntry
    ce_mod.ConfigFlowResult = dict
    ce_mod.OptionsFlow = object
    ce_mod.OptionsFlowWithReload = OptionsFlowWithReload
    sys.modules["homeassistant.config_entries"] = ce_mod

    # homeassistant.util.dt
    util_mod = types.ModuleType("homeassistant.util")
    dt_mod = types.ModuleType("homeassistant.util.dt")
    dt_mod.DEFAULT_TIME_ZONE = datetime.timezone.utc

    def _parse_datetime(value: str) -> datetime.datetime | None:
        try:
            return datetime.datetime.fromisoformat(value)
        except ValueError:
            return None

    def _as_utc(value: datetime.datetime) -> datetime.datetime:
        if value.tzinfo is None:
            return value.replace(tzinfo=datetime.timezone.utc)
        return value.astimezone(datetime.timezone.utc)

    def _as_local(value: datetime.datetime) -> datetime.datetime:
        return value.astimezone(dt_mod.DEFAULT_TIME_ZONE)

    def _get_time_zone(tz_name: str) -> datetime.tzinfo | None:
        if tz_name == "UTC":
            return datetime.timezone.utc
        if tz_name == "Europe/Berlin":
            return datetime.timezone(datetime.timedelta(hours=1))
        return None

    def _start_of_local_day(value: datetime.date) -> datetime.datetime:
        return datetime.datetime(
            value.year, value.month, value.day, tzinfo=dt_mod.DEFAULT_TIME_ZONE
        )

    dt_mod.parse_datetime = _parse_datetime
    dt_mod.as_utc = _as_utc
    dt_mod.as_local = _as_local
    dt_mod.get_time_zone = _get_time_zone
    dt_mod.start_of_local_day = _start_of_local_day
    dt_mod.now = lambda: datetime.datetime.now(dt_mod.DEFAULT_TIME_ZONE)
    dt_mod.utcnow = lambda: datetime.datetime.now(datetime.timezone.utc)
    util_mod.dt = dt_mod
    sys.modules["homeassistant.util"] = util_mod
    sys.modules["homeassistant.util.dt"] = dt_mod

    # homeassistant.helpers.*
    helpers_mod = types.ModuleType("homeassistant.helpers")
    sys.modules["homeassistant.helpers"] = helpers_mod

    oauth_mod = types.ModuleType("homeassistant.helpers.config_entry_oauth2_flow")

    class AbstractOAuth2FlowHandler:
        def __init_subclass__(cls, **kwargs) -> None:
            pass

    oauth_mod.AbstractOAuth2FlowHandler = AbstractOAuth2FlowHandler
    oauth_mod.OAuth2Session = object
    oauth_mod.async_get_config_entry_implementation = None
    helpers_mod.config_entry_oauth2_flow = oauth_mod
    sys.modules["homeassistant.helpers.config_entry_oauth2_flow"] = oauth_mod

    cv_mod = types.ModuleType("homeassistant.helpers.config_validation")
    cv_mod.ENTITY_SERVICE_FIELDS = {}
    cv_mod.string = str
    cv_mod.date = object
    cv_mod.comp_entity_ids = list
    cv_mod.config_entry_only_config_schema = lambda domain: (lambda cfg: cfg)
    helpers_mod.config_validation = cv_mod
    sys.modules["homeassistant.helpers.config_validation"] = cv_mod

    svc_mod = types.ModuleType("homeassistant.helpers.service")
    svc_mod.async_extract_entity_ids = None
    helpers_mod.service = svc_mod
    sys.modules["homeassistant.helpers.service"] = svc_mod

    aio_mod = types.ModuleType("homeassistant.helpers.aiohttp_client")
    aio_mod.async_get_clientsession = lambda hass: None
    sys.modules["homeassistant.helpers.aiohttp_client"] = aio_mod

    typing_mod = types.ModuleType("homeassistant.helpers.typing")
    typing_mod.ConfigType = dict
    sys.modules["homeassistant.helpers.typing"] = typing_mod

    sel_mod = types.ModuleType("homeassistant.helpers.selector")
    sel_mod.BooleanSelector = object
    sel_mod.NumberSelector = object
    sel_mod.NumberSelectorConfig = object
    sel_mod.NumberSelectorMode = types.SimpleNamespace(BOX="box")
    sys.modules["homeassistant.helpers.selector"] = sel_mod

    dr_mod = types.ModuleType("homeassistant.helpers.device_registry")
    dr_mod.DeviceEntryType = types.SimpleNamespace(SERVICE="service")
    dr_mod.DeviceInfo = dict
    sys.modules["homeassistant.helpers.device_registry"] = dr_mod

    ep_mod = types.ModuleType("homeassistant.helpers.entity_platform")
    ep_mod.AddEntitiesCallback = object
    sys.modules["homeassistant.helpers.entity_platform"] = ep_mod

    uc_mod = types.ModuleType("homeassistant.helpers.update_coordinator")

    class UpdateFailed(Exception):
        def __init__(self, *args, retry_after: float | None = None) -> None:
            super().__init__(*args)
            self.retry_after = retry_after

    class DataUpdateCoordinator:
        def __class_getitem__(cls, item):
            return cls

    class CoordinatorEntity:
        def __class_getitem__(cls, item):
            return cls

    uc_mod.UpdateFailed = UpdateFailed
    uc_mod.DataUpdateCoordinator = DataUpdateCoordinator
    uc_mod.CoordinatorEntity = CoordinatorEntity
    sys.modules["homeassistant.helpers.update_coordinator"] = uc_mod

    # homeassistant.components.*
    comp_mod = types.ModuleType("homeassistant.components")
    sys.modules["homeassistant.components"] = comp_mod

    todo_mod = types.ModuleType("homeassistant.components.todo")

    class TodoItemStatus(StrEnum):
        NEEDS_ACTION = "needs_action"
        COMPLETED = "completed"

    class TodoListEntityFeature(IntFlag):
        CREATE_TODO_ITEM = 1
        DELETE_TODO_ITEM = 2
        UPDATE_TODO_ITEM = 4
        MOVE_TODO_ITEM = 8
        SET_DUE_DATE_ON_ITEM = 16
        SET_DUE_DATETIME_ON_ITEM = 32
        SET_DESCRIPTION_ON_ITEM = 64

    @dataclass
    class TodoItem:
        summary: str | None = None
        uid: str | None = None
        status: TodoItemStatus | None = None
        due: datetime.date | datetime.datetime | None = None
        description: str | None = None

    todo_mod.TodoItem = TodoItem
    todo_mod.TodoItemStatus = TodoItemStatus
    todo_mod.TodoListEntity = object
    todo_mod.TodoListEntityFeature = TodoListEntityFeature
    sys.modules["homeassistant.components.todo"] = todo_mod

    diag_mod = types.ModuleType("homeassistant.components.diagnostics")
    diag_mod.async_redact_data = lambda data, to_redact: {
        k: ("**REDACTED**" if k in to_redact else v) for k, v in data.items()
    }
    sys.modules["homeassistant.components.diagnostics"] = diag_mod


_install_ha_stubs()
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from homeassistant.components.todo import TodoItem  # noqa: E402
from custom_components.ticktick_todo.api import parse_retry_after  # noqa: E402
from custom_components.ticktick_todo.config_flow import (  # noqa: E402
    _extract_account_unique_id,
)
from custom_components.ticktick_todo.const import (  # noqa: E402
    DEFAULT_ENABLE_HABITS,
    DEFAULT_RETRY_AFTER_SECONDS,
    DEFAULT_UPDATE_INTERVAL_SECONDS,
)
from custom_components.ticktick_todo.coordinator import (  # noqa: E402
    extract_checkin_for_stamp,
)
from custom_components.ticktick_todo.diagnostics import TO_REDACT  # noqa: E402
from custom_components.ticktick_todo.todo import (  # noqa: E402
    build_task_payload,
    due_values_equal,
    parse_due_date,
)


class TestApiHelpers(unittest.TestCase):
    """Tests for API helper functions."""

    def test_parse_retry_after_seconds(self) -> None:
        self.assertEqual(parse_retry_after("120"), 120.0)
        self.assertEqual(parse_retry_after("45.5"), 45.5)

    def test_parse_retry_after_clamped(self) -> None:
        self.assertEqual(parse_retry_after("99999"), 3600.0)

    def test_parse_retry_after_invalid_or_empty(self) -> None:
        self.assertEqual(parse_retry_after(None), DEFAULT_RETRY_AFTER_SECONDS)
        self.assertEqual(parse_retry_after(""), DEFAULT_RETRY_AFTER_SECONDS)
        self.assertEqual(parse_retry_after("-5"), DEFAULT_RETRY_AFTER_SECONDS)
        self.assertEqual(
            parse_retry_after("not-a-date"), DEFAULT_RETRY_AFTER_SECONDS
        )

    def test_parse_retry_after_http_date(self) -> None:
        future = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(
            seconds=90
        )
        http_date = future.strftime("%a, %d %b %Y %H:%M:%S GMT")
        parsed = parse_retry_after(http_date)
        self.assertGreater(parsed, 60.0)
        self.assertLessEqual(parsed, 95.0)


class TestCoordinatorHelpers(unittest.TestCase):
    """Tests for coordinator check-in extraction."""

    def test_extract_checkin_from_list(self) -> None:
        response = [
            {
                "habitId": "h1",
                "checkins": [
                    {"stamp": 20261220, "value": 10},
                    {"stamp": 20261221, "value": 15},
                    {"stamp": 20261221, "value": 30},
                ],
            }
        ]
        entry = extract_checkin_for_stamp(response, "h1", 20261221)
        self.assertIsNotNone(entry)
        self.assertEqual(entry["value"], 30)
        self.assertIsNone(extract_checkin_for_stamp(response, "h2", 20261221))

    def test_extract_checkin_from_dict(self) -> None:
        response = {
            "checkins": {
                "h1": [{"stamp": 20261221, "value": 2.0, "status": 2}]
            }
        }
        entry = extract_checkin_for_stamp(response, "h1", 20261221)
        self.assertIsNotNone(entry)
        self.assertEqual(entry["status"], 2)


class TestTodoHelpers(unittest.TestCase):
    """Tests for Todo date parsing and payload building."""

    def test_parse_due_date_all_day_with_timezone(self) -> None:
        task = {
            "dueDate": "2026-12-20T23:00:00.000+0000",
            "isAllDay": True,
            "timeZone": "Europe/Berlin",
        }
        parsed = parse_due_date(task)
        self.assertEqual(parsed, datetime.date(2026, 12, 21))

    def test_parse_due_date_non_utc_offset(self) -> None:
        task = {
            "dueDate": "2026-12-21T14:30:00.000+0200",
            "isAllDay": False,
        }
        parsed = parse_due_date(task)
        self.assertIsInstance(parsed, datetime.datetime)
        assert isinstance(parsed, datetime.datetime)
        self.assertEqual(parsed.hour, 12)
        self.assertEqual(parsed.minute, 30)

    def test_due_values_equal_handles_date_vs_datetime_and_tz(self) -> None:
        d = datetime.date(2026, 12, 21)
        dt_utc = datetime.datetime(
            2026, 12, 21, 10, 0, tzinfo=datetime.timezone.utc
        )
        dt_plus2 = datetime.datetime(
            2026,
            12,
            21,
            12,
            0,
            tzinfo=datetime.timezone(datetime.timedelta(hours=2)),
        )
        self.assertFalse(due_values_equal(d, dt_utc))
        self.assertTrue(due_values_equal(dt_utc, dt_plus2))
        self.assertTrue(due_values_equal(None, None))
        self.assertFalse(due_values_equal(d, None))

    def test_build_task_payload_preserves_metadata_and_untouched_due(self) -> None:
        existing = {
            "id": "t1",
            "title": "Old",
            "projectId": "p1",
            "priority": 5,
            "sortOrder": 12345,
            "tags": ["work"],
            "reminders": ["TRIGGER:PT0S"],
            "repeatFlag": "RRULE:FREQ=WEEKLY",
            "startDate": "2026-12-21T08:00:00.000+0000",
            "dueDate": "2026-12-21T10:00:00.000+0000",
            "isAllDay": False,
            "timeZone": "Europe/Berlin",
            "content": "Old note",
        }
        item = TodoItem(
            uid="t1",
            summary="Renamed",
            due=datetime.datetime(
                2026, 12, 21, 10, 0, tzinfo=datetime.timezone.utc
            ),
            description="New note",
        )
        payload = build_task_payload(item, "p1", existing)
        self.assertEqual(payload["title"], "Renamed")
        self.assertEqual(payload["priority"], 5)
        self.assertEqual(payload["tags"], ["work"])
        self.assertEqual(payload["repeatFlag"], "RRULE:FREQ=WEEKLY")
        # Untouched due preserves original startDate/dueDate/timeZone verbatim
        self.assertEqual(payload["startDate"], existing["startDate"])
        self.assertEqual(payload["dueDate"], existing["dueDate"])
        self.assertEqual(payload["timeZone"], "Europe/Berlin")
        self.assertEqual(payload["content"], "New note")

    def test_build_task_payload_clears_due_and_description(self) -> None:
        existing = {
            "id": "t1",
            "title": "Task",
            "projectId": "p1",
            "startDate": "2026-12-21T10:00:00.000+0000",
            "dueDate": "2026-12-21T10:00:00.000+0000",
            "isAllDay": False,
            "content": "Old note",
        }
        item = TodoItem(uid="t1", summary="Task", due=None, description=None)
        payload = build_task_payload(item, "p1", existing)
        self.assertIsNone(payload["dueDate"])
        self.assertIsNone(payload["startDate"])
        self.assertFalse(payload["isAllDay"])
        self.assertEqual(payload["content"], "")


class TestConfigAndMetadataIntegrity(unittest.TestCase):
    """Tests for account unique_id extraction, backwards-compatible defaults, and JSON metadata."""

    def test_extract_account_unique_id(self) -> None:
        self.assertEqual(
            _extract_account_unique_id({"project": {"id": "inbox123456789"}}),
            "inbox123456789",
        )
        self.assertEqual(
            _extract_account_unique_id(
                {"tasks": [{"projectId": "inbox987654321"}]}
            ),
            "inbox987654321",
        )
        self.assertIsNone(_extract_account_unique_id({"project": {"id": "inbox"}}))
        self.assertIsNone(_extract_account_unique_id({}))

    def test_backwards_compatible_defaults(self) -> None:
        self.assertEqual(DEFAULT_UPDATE_INTERVAL_SECONDS, 60)
        self.assertTrue(DEFAULT_ENABLE_HABITS)

    def test_diagnostics_redacts_secrets(self) -> None:
        for secret_key in ("access_token", "refresh_token", "client_secret", "token"):
            self.assertIn(secret_key, TO_REDACT)

    def test_translations_and_manifest_valid(self) -> None:
        manifest = json.loads((INTEGRATION_DIR / "manifest.json").read_text("utf-8"))
        self.assertEqual(manifest["domain"], "ticktick_todo")
        self.assertTrue(manifest["config_flow"])

        hacs = json.loads((REPO_ROOT / "hacs.json").read_text("utf-8"))
        self.assertNotIn("render_readme", hacs)
        self.assertTrue(hacs["zip_release"])
        self.assertEqual(hacs["filename"], "ticktick_todo.zip")

        # HA 2026.3+ local brand images directory
        self.assertTrue((INTEGRATION_DIR / "brand" / "icon.png").is_file())
        self.assertTrue((INTEGRATION_DIR / "brand" / "logo.png").is_file())
        self.assertFalse((INTEGRATION_DIR / "images").exists())

        strings = json.loads((INTEGRATION_DIR / "strings.json").read_text("utf-8"))
        en = json.loads(
            (INTEGRATION_DIR / "translations" / "en.json").read_text("utf-8")
        )
        de = json.loads(
            (INTEGRATION_DIR / "translations" / "de.json").read_text("utf-8")
        )
        icons = json.loads((INTEGRATION_DIR / "icons.json").read_text("utf-8"))

        self.assertEqual(strings, en)
        self.assertEqual(set(strings.keys()), set(de.keys()))
        self.assertEqual(
            set(strings["exceptions"].keys()), set(de["exceptions"].keys())
        )
        self.assertEqual(
            set(strings["config"]["abort"].keys()),
            set(de["config"]["abort"].keys()),
        )
        self.assertIn("entity", icons)
        self.assertIn("services", icons)


if __name__ == "__main__":
    unittest.main()
