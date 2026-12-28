from __future__ import annotations

import sqlite3
from datetime import timedelta
from functools import partial
from pathlib import Path
from typing import Any

from homeassistant.const import Platform
from homeassistant.core import Event, HomeAssistant
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.typing import ConfigType

from . import chat_websocket_api, legacy, migration, websocket_api  # noqa: F401 (registers ws commands)
from .calendar_scheduler import async_setup_calendar_notifications
from .chat_store import ChatStore
from .config_snapshot import async_write_config_snapshot
from .const import (
    ACK_ACTION_PREFIX,
    CONF_CHANNELS,
    CONF_CHAT_HISTORY_MAX_DAYS,
    CONF_CHAT_HISTORY_MAX_MESSAGES,
    CONF_CHATROOMS,
    CONF_HISTORY_MAX_RECORDS,
    CONF_HISTORY_RETENTION_DAYS,
    CONF_STORAGE_PATH,
    DATA_STORAGE_DIR,
    DATABASE_FILENAME,
    DEFAULT_CHAT_HISTORY_MAX_DAYS,
    DEFAULT_CHAT_HISTORY_MAX_MESSAGES,
    DEFAULT_HISTORY_MAX_RECORDS,
    DEFAULT_HISTORY_RETENTION_DAYS,
    DOMAIN,
    MAX_SNOOZE_MINUTES,
    SIGNAL_CONFIG_UPDATED,
    SIGNAL_DELETED,
    SNOOZE_ACTION_PREFIX,
)
from .database import Database
from .dispatch import (
    async_acknowledge,
    async_clear_inactive_live_recipients,
    async_end_live_notifications,
    async_register_persistent_notification_listener,
    async_resend,
    async_restore_persistent_notifications,
    async_snooze,
)
from .images import async_delete_chat_images, async_prune_orphaned_images
from .options import normalize_options
from .reminders import ReminderManager
from .runtime import SentinelConfigEntry, SentinelData
from .scheduler import async_setup_scheduled_notifications
from .services import async_register_services
from .store import NotificationStore
from .ws import async_register_commands

PLATFORMS: list[Platform] = [Platform.SENSOR]
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

MOBILE_APP_ACTION_EVENT = "mobile_app_notification_action"
PRUNE_INTERVAL = timedelta(hours=1)
INACTIVITY_CHECK_INTERVAL = timedelta(minutes=1)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    async_register_services(hass)
    async_register_commands(hass)
    return True


async def _async_open_storage(
    hass: HomeAssistant, entry: SentinelConfigEntry, options: dict[str, Any]
) -> SentinelData:
    def _prepare() -> Path:
        directory = migration.resolve_storage_dir(hass, options.get(CONF_STORAGE_PATH))
        migration.migrate_storage_dir(hass, directory, entry.data.get(DATA_STORAGE_DIR))
        migration.copy_legacy_images(hass)  # legacy
        return directory

    db = Database(hass, await hass.async_add_executor_job(_prepare) / DATABASE_FILENAME)
    await db.async_open()
    try:
        return await _async_load_runtime(hass, entry, options, db)
    except BaseException:
        await db.async_close()
        raise


async def _async_load_runtime(
    hass: HomeAssistant, entry: SentinelConfigEntry, options: dict[str, Any], db: Database
) -> SentinelData:
    storage_dir = db.path.parent
    if entry.data.get(DATA_STORAGE_DIR) != str(storage_dir):
        hass.config_entries.async_update_entry(entry, data={**entry.data, DATA_STORAGE_DIR: str(storage_dir)})
    runtime = SentinelData(
        entry=entry, options=options, db=db, store=NotificationStore(db), chat_store=ChatStore(db)
    )
    await runtime.store.async_load()
    await runtime.chat_store.async_load()

    if db.created:
        imported = await hass.async_add_executor_job(migration.import_legacy_json, hass, storage_dir)
        if imported:
            await runtime.store.async_add_many(imported)

    records, messages = await hass.async_add_executor_job(  # legacy
        migration.rewrite_image_urls, hass, runtime.store.async_list(), runtime.chat_store.async_all_messages()
    )
    for record in records:
        await runtime.store.async_update_record(record)
    for message in messages:
        await runtime.chat_store.async_update_message(message)
    return runtime


async def async_setup_entry(hass: HomeAssistant, entry: SentinelConfigEntry) -> bool:
    unloaded_legacy = await legacy.async_unload_legacy_entries(hass)  # legacy

    options = normalize_options(entry.options)
    if options != dict(entry.options):
        hass.config_entries.async_update_entry(entry, options=options)

    try:
        runtime = await _async_open_storage(hass, entry, options)
    except (OSError, sqlite3.Error) as err:
        await legacy.async_restore_legacy_entries(hass, unloaded_legacy)  # legacy
        raise ConfigEntryNotReady(f"Sentinel storage is unavailable: {err}") from err
    await legacy.async_adopt_legacy_entries(hass, entry)  # legacy
    entry.runtime_data = runtime
    entry.async_on_unload(runtime.db.async_close)
    runtime.reminders = ReminderManager(hass, runtime.store, partial(async_resend, hass, runtime))
    runtime.reminders.async_resume()
    entry.async_on_unload(runtime.reminders.async_shutdown)
    await _async_refresh_user_names(hass, runtime)
    await async_write_config_snapshot(hass, runtime.storage_dir, options)

    async def _on_started(_hass: HomeAssistant) -> None:
        await async_end_live_notifications(hass, runtime)
        async_restore_persistent_notifications(hass, runtime)
        await _async_prune(hass, runtime)

    if hass.is_running:
        # Added or reloaded: live notifications are still live, keep them.
        async_restore_persistent_notifications(hass, runtime)
    else:
        entry.async_on_unload(async_at_started(hass, _on_started))

    ack_prefixes = (ACK_ACTION_PREFIX, *legacy.ack_action_prefixes())  # legacy

    async def _on_mobile_action(event: Event) -> None:
        action = event.data.get("action")
        if not isinstance(action, str):
            return
        if action.startswith(SNOOZE_ACTION_PREFIX):
            minutes, _, notification_id = action.removeprefix(SNOOZE_ACTION_PREFIX).partition("__")
            if minutes.isdecimal() and 0 < int(minutes) <= MAX_SNOOZE_MINUTES:
                await async_snooze(hass, runtime, notification_id, int(minutes))
            return
        for prefix in ack_prefixes:
            if action.startswith(prefix):
                await async_acknowledge(
                    hass, runtime, action[len(prefix) :], "mobile_action", event.context.user_id
                )
                return

    async def _on_prune(_now) -> None:
        await _async_prune(hass, runtime)

    async def _on_check_inactive(_now) -> None:
        await async_clear_inactive_live_recipients(hass, runtime)

    async def _on_user_changed(_event: Event) -> None:
        await _async_refresh_user_names(hass, runtime)

    for unsub in (
        hass.bus.async_listen(MOBILE_APP_ACTION_EVENT, _on_mobile_action),
        *(hass.bus.async_listen(e, _on_user_changed) for e in ("user_added", "user_updated", "user_removed")),
        async_track_time_interval(hass, _on_prune, PRUNE_INTERVAL),
        async_track_time_interval(hass, _on_check_inactive, INACTIVITY_CHECK_INTERVAL),
        async_register_persistent_notification_listener(hass, runtime),
        async_setup_scheduled_notifications(hass, runtime),
        async_setup_calendar_notifications(hass, runtime),
        entry.add_update_listener(_async_reload_entry),
    ):
        entry.async_on_unload(unsub)

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    hass.async_create_task(legacy.async_check_legacy_folder(hass))  # legacy

    async_dispatcher_send(hass, SIGNAL_CONFIG_UPDATED, websocket_api.config_payload(options))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: SentinelConfigEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def _async_reload_entry(hass: HomeAssistant, entry: SentinelConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def _async_refresh_user_names(hass: HomeAssistant, runtime: SentinelData) -> None:
    runtime.user_names = {user.id: user.name for user in await hass.auth.async_get_users()}


async def _async_prune(hass: HomeAssistant, runtime: SentinelData) -> None:
    options = runtime.options
    pruned = await runtime.store.async_prune(
        options.get(CONF_CHANNELS, []),
        options.get(CONF_HISTORY_MAX_RECORDS, DEFAULT_HISTORY_MAX_RECORDS),
        options.get(CONF_HISTORY_RETENTION_DAYS, DEFAULT_HISTORY_RETENTION_DAYS),
    )
    if pruned:
        async_dispatcher_send(hass, SIGNAL_DELETED, pruned)
    removed = await runtime.chat_store.async_prune(
        options.get(CONF_CHATROOMS, []),
        options.get(CONF_CHAT_HISTORY_MAX_DAYS, DEFAULT_CHAT_HISTORY_MAX_DAYS),
        options.get(CONF_CHAT_HISTORY_MAX_MESSAGES, DEFAULT_CHAT_HISTORY_MAX_MESSAGES),
    )
    for chatroom_id, message_ids in removed.items():
        await async_delete_chat_images(hass, chatroom_id, message_ids)
    await async_prune_orphaned_images(hass, runtime.store.async_list())
