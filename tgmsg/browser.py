"""按时间倒序分页浏览聊天消息。"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import List, Optional

from telethon import utils

from .metadata import classify_media, entity_title, entity_type

_MEDIA_LABELS = {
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


def _format_time(dt: Optional[datetime]) -> str:
    if dt is None:
        return "????-??-?? ??:??"
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone().strftime("%Y-%m-%d %H:%M")


def _sender_name(message) -> str:
    sender = None
    try:
        sender = message.sender
    except Exception:  # noqa: BLE001
        sender = None
    if sender is not None:
        try:
            name = utils.get_display_name(sender)
            if name:
                return name
        except Exception:  # noqa: BLE001
            pass
    return getattr(message, "post_author", None) or ""


def format_message_row(message) -> str:
    """格式化单条消息为列表中的一行。"""
    kind = classify_media(message)
    date_text = _format_time(getattr(message, "date", None))
    raw = (
        getattr(message, "raw_text", None)
        or getattr(message, "message", None)
        or getattr(message, "text", None)
        or ""
    )
    snippet = " ".join(str(raw).split())
    if len(snippet) > 48:
        snippet = snippet[:48] + "…"
    if not snippet:
        snippet = f"[{_MEDIA_LABELS.get(kind, kind)}]"
    sender = _sender_name(message)
    columns = [
        f"{getattr(message, 'id', '?'):>8}",
        date_text,
        f"{_MEDIA_LABELS.get(kind, kind):<4}",
    ]
    if sender:
        columns.append(sender)
    columns.append(snippet)
    return " | ".join(columns)


def format_page(browser: "MessageBrowser", entity) -> str:
    """渲染当前页的消息列表。"""
    try:
        chat_id = utils.get_peer_id(entity)
    except Exception:  # noqa: BLE001
        chat_id = getattr(entity, "id", "?")

    lines: List[str] = [
        f"聊天: {entity_title(entity)} [{entity_type(entity)}] | ID: {chat_id}",
        f"第 {browser.page} 页（每页 {browser.page_size} 条，按时间倒序，最新在前）",
        "-" * 72,
    ]
    if not browser.messages:
        lines.append("（没有消息）")
    else:
        lines.append(f"{'消息ID':>8} | 时间             | 类型 | 发送者 / 内容")
        for message in browser.messages:
            lines.append(format_message_row(message))
    lines.append("-" * 72)
    if browser.has_more:
        lines.append(f"当前显示 {len(browser.messages)} 条 | 还有更早的消息")
    else:
        lines.append(f"当前显示 {len(browser.messages)} 条 | 已经是最后一页")
    return "\n".join(lines)


class MessageBrowser:
    """使用 offset_id 游标实现 Telegram 消息的向后翻页。"""

    def __init__(self, client, entity, page_size: int = 20):
        if page_size <= 0:
            raise ValueError("page_size must be positive")
        self.client = client
        self.entity = entity
        self.page_size = page_size
        self.page = 1
        self.cursor = 0
        self.history: List[int] = []
        self.messages: list = []
        self.next_cursor: Optional[int] = None
        self.has_more = False

    async def _load(self, cursor: int, page: int, history: List[int]):
        fetched = await self.client.get_messages(
            self.entity, limit=self.page_size + 1, offset_id=cursor
        )
        fetched = list(fetched or [])
        self.messages = fetched[: self.page_size]
        self.has_more = len(fetched) > self.page_size
        self.cursor = cursor
        self.page = page
        self.history = history
        self.next_cursor = (
            self.messages[-1].id if (self.messages and self.has_more) else None
        )
        return self.messages

    async def goto_page(self, page: int) -> int:
        """跳到指定页；如果超出最后一页则停在最后一页，返回实际页码。"""
        if page < 1:
            page = 1
        await self._load(0, 1, [])
        while self.page < page and self.has_more:
            history = self.history + [self.cursor]
            await self._load(self.next_cursor, self.page + 1, history)
        return self.page

    async def next_page(self) -> bool:
        """翻到下一页（更早的消息）；没有更多消息时返回 False。"""
        if not self.has_more or not self.messages:
            return False
        history = self.history + [self.cursor]
        await self._load(self.next_cursor, self.page + 1, history)
        return True

    async def prev_page(self) -> bool:
        """返回上一页（更新的消息）；已是第一页时返回 False。"""
        if not self.history:
            return False
        cursor = self.history[-1]
        history = self.history[:-1]
        await self._load(cursor, max(1, self.page - 1), history)
        return True
