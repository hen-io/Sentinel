from __future__ import annotations

DOMAIN = "sentinel"
NAME = "Sentinel"

# Fired after a notification has been processed; informational, for automations.
EVENT_NOTIFICATION = f"{DOMAIN}_notification"
EVENT_ACKNOWLEDGED = f"{DOMAIN}_acknowledged"
SIGNAL_UPDATED = f"{DOMAIN}_updated"
SIGNAL_DELETED = f"{DOMAIN}_deleted"
SIGNAL_CONFIG_UPDATED = f"{DOMAIN}_config_updated"
SIGNAL_CHAT_MESSAGE = f"{DOMAIN}_chat_message"
SIGNAL_CHAT_READ = f"{DOMAIN}_chat_read"
SIGNAL_CHAT_REACTION = f"{DOMAIN}_chat_reaction"
SIGNAL_CHAT_DELETED = f"{DOMAIN}_chat_deleted"
CHAT_ALERT_LIVE_ID_PREFIX = "chat_"

DEFAULT_CHANNEL = "default"
CHAT_CHANNEL = "chat"

IMPORTANCE_LEVELS = ["low", "normal", "high", "critical"]
DEFAULT_IMPORTANCE = "normal"
DEFAULT_QUIET_MIN_IMPORTANCE = "high"

BUILTIN_CHANNELS = [
    {"key": "info", "name": "Info", "min_importance": "low"},
    {"key": "alert", "name": "Alert", "min_importance": "high"},
    {"key": "event", "name": "Event", "min_importance": "normal"},
    {"key": "reminder", "name": "Reminder", "min_importance": "normal"},
    {"key": "security", "name": "Security", "min_importance": "high"},
    {"key": "system", "name": "System", "min_importance": "normal"},
    {"key": CHAT_CHANNEL, "name": "Chat", "min_importance": "normal"},
]

ANDROID_IMPORTANCE_MAP = {"low": "low", "normal": "default", "high": "high", "critical": "max"}
IOS_INTERRUPTION_MAP = {
    "low": "passive",
    "normal": "active",
    "high": "time-sensitive",
    "critical": "critical",
}

ACK_ACTION_PREFIX = "SENTINEL_ACK__"
SNOOZE_ACTION_PREFIX = "SENTINEL_SNOOZE__"  # + "<minutes>__<notification id>"
MAX_ACTIONS = 3
DEFAULT_SNOOZE_MINUTES = 60
MAX_SNOOZE_MINUTES = 7 * 24 * 60

CONF_RECIPIENTS = "recipients"
CONF_CHANNELS = "channels"
CONF_SCHEDULED_NOTIFICATIONS = "scheduled_notifications"
CONF_CALENDAR_NOTIFICATIONS = "calendar_notifications"
CONF_CHATROOMS = "chatrooms"
CONF_CHAT_HISTORY_MAX_DAYS = "chat_history_max_days"
CONF_CHAT_HISTORY_MAX_MESSAGES = "chat_history_max_messages"
CONF_CHAT_REACTION_EMOJI = "chat_reaction_emoji"
CONF_HISTORY_RETENTION_DAYS = "history_retention_days"
CONF_HISTORY_MAX_RECORDS = "history_max_records"
CONF_LANGUAGE = "language"
CONF_LIVE_INACTIVITY_TIMEOUT_MINUTES = "live_inactivity_timeout_minutes"
CONF_STORAGE_PATH = "storage_path"
# Entry data: folder in use, so history can follow when storage_path changes.
DATA_STORAGE_DIR = "storage_dir"

DEFAULT_ALL_DAY_TIME = "08:00:00"
DEFAULT_HISTORY_RETENTION_DAYS = 90
DEFAULT_HISTORY_MAX_RECORDS = 500
DEFAULT_CHAT_HISTORY_MAX_DAYS = 365
DEFAULT_CHAT_HISTORY_MAX_MESSAGES = 200
DEFAULT_CHAT_REACTION_EMOJI = ["👍", "❤️", "😂", "😮", "😢", "🙏"]
DEFAULT_LANGUAGE = "auto"
DEFAULT_LIVE_INACTIVITY_TIMEOUT_MINUTES = 0
DEFAULT_STORAGE_PATH = ""

# Data folder in the HA config dir, and image folder under www/ (served as /local/).
STORAGE_DIR_NAME = "sentinel"
DATABASE_FILENAME = "database.db"
CONFIG_SNAPSHOT_FILENAME = "config.json"
IMAGES_DIR_NAME = "sentinel"
IMAGES_WEB_PATH = f"/local/{IMAGES_DIR_NAME}"
NOTIFICATION_IMAGES_SUBDIR = "notifications"
CHAT_IMAGES_SUBDIR = "chat"

SUPPORTED_LANGUAGES = ["en", "no"]
ACK_ACTION_LABELS = {"en": "Acknowledge", "no": "Bekreft"}
SNOOZE_ACTION_LABELS = {"en": "Snooze {minutes} min", "no": "Utsett {minutes} min"}
TEST_MESSAGES = {
    "en": ("Sentinel test", "Test notification for {name}. Delivery works!"),
    "no": ("Sentinel-test", "Testvarsel for {name}. Leveringen fungerer!"),
}

CHAT_MESSAGE_MAX_LENGTH = 4000
