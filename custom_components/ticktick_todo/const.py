"""Constants for the TickTick To-Do integration."""

from datetime import timedelta

DOMAIN = "ticktick_todo"

# TickTick OAuth2 Configuration
OAUTH_AUTHORIZE_URL = "https://ticktick.com/oauth/authorize"
OAUTH_TOKEN_URL = "https://ticktick.com/oauth/token"
OAUTH_SCOPES = "tasks:write tasks:read"

# TickTick Open API v1
API_BASE_URL = "https://api.ticktick.com/open/v1"
INBOX_PROJECT_ID = "inbox"

# Configuration Options & Defaults
CONF_UPDATE_INTERVAL = "update_interval"
CONF_ENABLE_HABITS = "enable_habits"
DEFAULT_UPDATE_INTERVAL_SECONDS = 60
MIN_UPDATE_INTERVAL_SECONDS = 30
MAX_UPDATE_INTERVAL_SECONDS = 3600
DEFAULT_ENABLE_HABITS = True

# Coordinator & HTTP Settings
DEFAULT_UPDATE_INTERVAL = timedelta(seconds=DEFAULT_UPDATE_INTERVAL_SECONDS)
DEFAULT_RETRY_AFTER_SECONDS = 60.0
MAX_CONCURRENT_REQUESTS = 5
REQUEST_TIMEOUT = 15

# TickTick Task Status Constants
TICKTICK_STATUS_NORMAL = 0
TICKTICK_STATUS_COMPLETED = (2, -1)

# TickTick Habit Constants
HABIT_STATUS_ACTIVE = 0
HABIT_CHECKIN_COMPLETED = 2

# Service Names & Attributes
SERVICE_HABIT_CHECKIN = "habit_checkin"
ATTR_HABIT_ID = "habit_id"
ATTR_VALUE = "value"
ATTR_ADD_VALUE = "add_value"
ATTR_DATE = "date"
