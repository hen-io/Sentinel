from __future__ import annotations

from typing import Any, TypedDict


class RecipientDelivery(TypedDict):

    notify_service: str
    matched: bool
    dispatched: bool
    dispatch_error: str | None
    dispatched_at: str | None


class NotificationRecord(TypedDict):

    id: str
    created: str
    updated_at: str | None
    live_id: str | None
    title: str
    message: str
    icon: str | None
    image: str | None
    image_managed: bool
    channel: str
    channels: list[str]
    labels: list[str]
    importance: str
    actions: list[dict[str, str]]
    persistent: bool
    data: dict[str, Any]
    recipients: dict[str, RecipientDelivery]
    requires_ack: bool
    acknowledged: bool
    acknowledged_at: str | None
    acknowledged_via: str | None
    acknowledged_by: str | None
    snoozed_until: str | None
    dismissed: bool
    source: str | None
    target_recipients: list[str] | None
    home_only: bool
    interactive_only: bool
    show_in_history: bool
    dismiss_on_action: bool
    clear_on_acknowledge: bool
    repeat_minutes: int | None
    repeat_count: int | None
    repeats_sent: int


class Recipient(TypedDict):

    id: str
    name: str
    notify_service: str
    min_importance: str
    allowed_channels: list[str]
    channel_importance: dict[str, str]
    enabled: bool
    person_entity_id: str | None
    interactive_entity_id: str | None
    linked_user_id: str | None
    quiet_start: str | None
    quiet_end: str | None
    quiet_min_importance: str


class Label(TypedDict):

    key: str
    name: str


class Channel(TypedDict):

    id: str
    key: str
    name: str
    min_importance: str
    enabled: bool
    color: str | None
    retention_days: int | None
    max_records: int | None
    labels: list[Label]


class ChatRoom(TypedDict):

    id: str
    name: str
    icon: str | None
    enabled: bool
    access_mode: str
    allowed_user_ids: list[str]
    history_max_messages: int | None
    history_max_days: int | None
    new_message_alert: bool
    navigate_url: str | None


class ChatMessage(TypedDict):

    id: str
    chatroom_id: str
    sender_user_id: str | None
    sender_name: str | None
    sender_icon: str | None
    message: str
    created: str
    source: str | None
    image: str | None


class ScheduledNotification(TypedDict):

    id: str
    name: str
    enabled: bool
    cron: str
    title: str
    message: str
    icon: str | None
    channel: str
    labels: list[str]
    importance: str
    persistent: bool
    home_only: bool
    target_recipients: list[str]
