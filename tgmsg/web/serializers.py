"""把 Telethon 对象转换为前端使用的 JSON 结构。"""

from __future__ import annotations

from typing import Any, Dict, Optional

from telethon import utils

from ..metadata import (
    classify_media,
    entity_title,
    entity_type,
    entity_username,
    message_link,
    to_local_iso,
)
from .media import profile_photo_id, thumbnail_meta

MEDIA_LABELS = {
    "text": "文本",
    "photo": "图片",
    "video": "视频",
    "video_note": "视频",
    "audio": "音频",
    "voice": "语音",
    "sticker": "贴纸",
    "gif": "动图",
    "document": "文件",
    "webpage": "网页",
    "contact": "联系人",
    "location": "位置",
    "poll": "投票",
    "dice": "骰子",
    "game": "游戏",
    "story": "故事",
}

CHAT_TYPE_LABELS = {
    "channel": "频道",
    "supergroup": "超级群",
    "group": "群组",
    "private": "私聊",
    "unknown": "未知",
}


def _display_name(obj: Any) -> str:
    if obj is None:
        return ""
    try:
        return utils.get_display_name(obj) or ""
    except Exception:  # noqa: BLE001
        return ""


def _sender_name(message) -> str:
    sender = None
    try:
        sender = message.sender
    except Exception:  # noqa: BLE001
        sender = None
    name = _display_name(sender)
    if name:
        return name
    return getattr(message, "post_author", None) or ""


def serialize_user(me) -> Optional[Dict[str, Any]]:
    if me is None:
        return None
    first = getattr(me, "first_name", None) or ""
    last = getattr(me, "last_name", None) or ""
    name = " ".join(part for part in (first, last) if part).strip()
    if not name:
        name = _display_name(me) or getattr(me, "username", None) or "Telegram 用户"
    return {
        "id": getattr(me, "id", None),
        "name": name,
        "username": getattr(me, "username", None),
    }


def serialize_chat_entry(entry) -> Dict[str, Any]:
    photo_id = profile_photo_id(entry.entity)
    return {
        "id": entry.id,
        "raw_id": entry.raw_id,
        "title": entry.title,
        "chat_type": entry.chat_type,
        "chat_type_label": CHAT_TYPE_LABELS.get(entry.chat_type, entry.chat_type),
        "username": entry.username,
        "archived": bool(entry.archived),
        "unread": int(entry.unread or 0),
        "date": to_local_iso(entry.date),
        "has_photo": photo_id is not None,
        "photo_id": str(photo_id) if photo_id is not None else None,
    }


def serialize_chat_info(entity) -> Dict[str, Any]:
    try:
        marked_id = utils.get_peer_id(entity)
    except Exception:  # noqa: BLE001
        marked_id = getattr(entity, "id", 0)
    photo_id = profile_photo_id(entity)
    return {
        "id": marked_id,
        "title": entity_title(entity),
        "chat_type": entity_type(entity),
        "chat_type_label": CHAT_TYPE_LABELS.get(
            entity_type(entity), entity_type(entity)
        ),
        "username": entity_username(entity),
        "has_photo": photo_id is not None,
        "photo_id": str(photo_id) if photo_id is not None else None,
    }


def serialize_message_summary(message, entity=None) -> Dict[str, Any]:
    kind = classify_media(message)
    raw = (
        getattr(message, "raw_text", None)
        or getattr(message, "message", None)
        or getattr(message, "text", None)
        or ""
    )
    if not isinstance(raw, str):
        raw = str(raw)
    text = " ".join(raw.split())
    preview = text if len(text) <= 180 else text[:179] + "…"
    media = getattr(message, "media", None)
    has_media = media is not None and kind not in ("text",)
    has_thumbnail, thumbnail_version = thumbnail_meta(message)
    replies = getattr(message, "replies", None)
    grouped_id = getattr(message, "grouped_id", None)
    return {
        "id": getattr(message, "id", 0),
        "date": to_local_iso(getattr(message, "date", None)),
        "media_type": kind,
        "media_label": MEDIA_LABELS.get(kind, kind),
        "has_media": has_media,
        "has_thumbnail": has_thumbnail,
        "thumbnail_version": (
            str(thumbnail_version) if thumbnail_version is not None else None
        ),
        "text": preview,
        "sender": _sender_name(message),
        "grouped_id": str(grouped_id) if grouped_id is not None else None,
        "views": getattr(message, "views", None),
        "forwards": getattr(message, "forwards", None),
        "reply_to_msg_id": getattr(message, "reply_to_msg_id", None),
        "comments_enabled": replies is not None,
        "link": message_link(entity, getattr(message, "id", 0)) if entity else None,
    }
