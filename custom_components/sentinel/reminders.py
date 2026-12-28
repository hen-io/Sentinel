"""Later pushes of unacknowledged notifications: reminders (repeat_minutes / repeat_count) and snoozes."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import datetime
from functools import partial

from homeassistant.core import CALLBACK_TYPE, HassJob, HomeAssistant, callback
from homeassistant.helpers.event import async_call_later
from homeassistant.util import dt as dt_util

from .models import NotificationRecord
from .store import NotificationStore

Resend = Callable[[NotificationRecord], Awaitable[None]]


# A snooze that ended while Home Assistant was down is sent this long after startup.
_MIN_SNOOZE_SECONDS = 10


def next_push_delay(record: NotificationRecord) -> float | None:
    """Seconds until the notification should be pushed again, or None."""
    if not record.get("requires_ack") or record.get("acknowledged"):
        return None
    if snoozed_until := dt_util.parse_datetime(record.get("snoozed_until") or ""):
        return max(_MIN_SNOOZE_SECONDS, (snoozed_until - dt_util.utcnow()).total_seconds())
    limit = record.get("repeat_count")
    if not record.get("repeat_minutes") or (limit is not None and record.get("repeats_sent", 0) >= limit):
        return None
    return record["repeat_minutes"] * 60


class ReminderManager:
    """One timer per outstanding notification that is to be pushed again."""

    def __init__(self, hass: HomeAssistant, store: NotificationStore, resend: Resend) -> None:
        self._hass = hass
        self._store = store
        self._resend = resend
        self._timers: dict[str, CALLBACK_TYPE] = {}
        self._closed = False

    @callback
    def async_schedule(self, record: NotificationRecord) -> None:
        """(Re)start the reminder timer for a record, if it wants one."""
        self.async_cancel(record["id"])
        delay = next_push_delay(record)
        if self._closed or delay is None:
            return
        job = HassJob(partial(self._async_fire, record["id"]), cancel_on_shutdown=True)
        self._timers[record["id"]] = async_call_later(self._hass, delay, job)

    @callback
    def async_cancel(self, record_id: str) -> None:
        if unsub := self._timers.pop(record_id, None):
            unsub()

    @callback
    def async_resume(self) -> None:
        for record in self._store.async_list(outstanding_only=True):
            self.async_schedule(record)

    @callback
    def async_shutdown(self) -> None:
        self._closed = True  # a resend in progress must not start a new timer
        for unsub in self._timers.values():
            unsub()
        self._timers.clear()

    async def _async_fire(self, record_id: str, _now: datetime | None = None) -> None:
        self._timers.pop(record_id, None)
        record = self._store.async_get(record_id)
        if record is None or next_push_delay(record) is None:
            return
        await self._resend(record)
        self.async_schedule(record)
