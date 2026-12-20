"""列出当前账号的聊天/频道/群组，支持分页与关键词过滤。"""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass
from datetime import datetime
from typing import Any, List, Optional, Sequence

from telethon import utils

from .metadata import entity_title, entity_type, entity_username

log = logging.getLogger("tgmsg.chats")

CHAT_TYPE_LABELS = {
    "channel": "频道",
    "supergroup": "超级群",
    "group": "群组",
    "private": "私聊",
    "unknown": "未知",
}

_TYPE_ALIASES = {
    "channel": "channel",
    "频道": "channel",
    "supergroup": "supergroup",
    "超级群": "supergroup",
    "group": "group",
    "群组": "group",
    "private": "private",
    "user": "private",
    "私聊": "private",
}


@dataclass
class ChatEntry:
    entity: Any
    id: int  # 带标记 ID：用户为正数，普通群为 -id，频道/超级群为 -100...
    raw_id: int
    title: str
    chat_type: str
    username: Optional[str] = None
    archived: bool = False
    unread: int = 0
    date: Optional[datetime] = None


@dataclass
class ChatPage:
    items: List[ChatEntry]
    page: int
    pages: int
    total: int
    page_size: int


def make_chat_entry(dialog) -> ChatEntry:
    entity = dialog.entity
    try:
        marked_id = utils.get_peer_id(entity)
    except Exception:  # noqa: BLE001
        marked_id = getattr(entity, "id", 0)
    return ChatEntry(
        entity=entity,
        id=marked_id,
        raw_id=getattr(entity, "id", 0),
        title=entity_title(entity),
        chat_type=entity_type(entity),
        username=entity_username(entity),
        archived=bool(getattr(dialog, "archived", False)),
        unread=int(getattr(dialog, "unread_count", 0) or 0),
        date=getattr(dialog, "date", None),
    )


async def fetch_chats(client, include_archived: bool = True) -> List[ChatEntry]:
    """读取账号的全部对话（主列表 + 可选归档），保持 Telegram 返回的顺序。"""
    entries: List[ChatEntry] = []
    async for dialog in client.iter_dialogs(folder=0):
        entries.append(make_chat_entry(dialog))

    if include_archived:
        try:
            async for dialog in client.iter_dialogs(folder=1):
                entries.append(make_chat_entry(dialog))
        except Exception as exc:  # noqa: BLE001 - 读取归档失败不影响主列表
            log.debug("读取归档聊天失败: %s", exc)
    return entries


def normalize_chat_type(value: Optional[str]) -> Optional[str]:
    if not value:
        return None
    key = str(value).strip().lower()
    if key in _TYPE_ALIASES:
        return _TYPE_ALIASES[key]
    original = str(value).strip()
    if original in _TYPE_ALIASES:
        return _TYPE_ALIASES[original]
    raise ValueError(f"不支持的聊天类型: {value}")


def filter_chats(
    entries: Sequence[ChatEntry],
    keyword: str = "",
    chat_type: Optional[str] = None,
) -> List[ChatEntry]:
    """按关键词和类型过滤聊天。

    keyword 空格分隔多个词时需全部命中；匹配标题、用户名、@用户名、带标记 ID 和内部 ID，
    不区分大小写。
    """
    tokens = [token.lower() for token in (keyword or "").split() if token]
    normalized_type = normalize_chat_type(chat_type) if chat_type else None

    result: List[ChatEntry] = []
    for entry in entries:
        if normalized_type and entry.chat_type != normalized_type:
            continue
        if tokens:
            parts = [entry.title or "", entry.username or ""]
            if entry.username:
                parts.append(f"@{entry.username}")
            parts.append(str(entry.id))
            parts.append(str(entry.raw_id))
            haystack = "\n".join(parts).lower()
            if not all(token in haystack for token in tokens):
                continue
        result.append(entry)
    return result


def paginate_chats(
    entries: Sequence[ChatEntry], page: int, page_size: int
) -> ChatPage:
    if page_size <= 0:
        raise ValueError("page_size must be positive")
    items = list(entries)
    total = len(items)
    pages = math.ceil(total / page_size) if total else 0
    if pages:
        page = max(1, min(page, pages))
    else:
        page = 1
    start = (page - 1) * page_size
    page_items = items[start : start + page_size] if total else []
    return ChatPage(
        items=page_items, page=page, pages=pages, total=total, page_size=page_size
    )


def format_chat_row(index: int, entry: ChatEntry) -> str:
    type_label = CHAT_TYPE_LABELS.get(entry.chat_type, entry.chat_type)
    name = entry.title or "(无标题)"
    if len(name) > 48:
        name = name[:47] + "…"
    extras = []
    if entry.username:
        extras.append(f"@{entry.username}")
    if entry.archived:
        extras.append("归档")
    if entry.unread:
        extras.append(f"未读 {entry.unread}")
    suffix = f" ({', '.join(extras)})" if extras else ""
    return f"{index:>3} | {type_label:<4} | {entry.id:>16} | {name}{suffix}"


def format_chats_page(
    chat_page: ChatPage, keyword: str = "", chat_type: Optional[str] = None
) -> str:
    filters = []
    if keyword:
        filters.append(f"关键词: {keyword}")
    if chat_type:
        normalized = normalize_chat_type(chat_type)
        filters.append(f"类型: {CHAT_TYPE_LABELS.get(normalized, chat_type)}")
    filter_text = f" | {' | '.join(filters)}" if filters else ""

    lines: List[str] = ["当前账号的聊天列表（按最近活跃顺序）"]
    if chat_page.total == 0:
        lines.append(f"共 0 个聊天{filter_text}")
    else:
        lines.append(
            f"共 {chat_page.total} 个聊天{filter_text} | "
            f"第 {chat_page.page}/{chat_page.pages} 页（每页 {chat_page.page_size} 条）"
        )
    lines.append("-" * 72)
    if not chat_page.items:
        lines.append("（没有匹配的聊天）")
    else:
        lines.append(f"{'序号':>3} | {'类型':<4} | {'聊天ID':>16} | 名称 / 用户名")
        start_index = (chat_page.page - 1) * chat_page.page_size + 1
        for offset, entry in enumerate(chat_page.items):
            lines.append(format_chat_row(start_index + offset, entry))
    lines.append("-" * 72)
    if chat_page.page < chat_page.pages:
        lines.append("还有下一页（n）")
    elif chat_page.page > 1:
        lines.append("已经是最后一页（p 返回上一页）")
    else:
        lines.append("已经是最后一页" if chat_page.total else "没有结果")
    return "\n".join(lines)


def select_chat_from_input(
    value: str,
    page_items: Sequence[ChatEntry],
    all_entries: Sequence[ChatEntry],
) -> Optional[ChatEntry]:
    """解析交互输入：当前页序号、聊天 ID、@用户名或精确标题。"""
    text = (value or "").strip()
    if not text:
        return None

    # 优先把 1..页面条数 的数字视为当前页序号
    if text.isdigit():
        index = int(text)
        if 1 <= index <= len(page_items):
            return page_items[index - 1]

    cleaned = text.lstrip("@").lower()
    for entry in all_entries:
        if text in (str(entry.id), str(entry.raw_id)):
            return entry
        if entry.username and cleaned == entry.username.lower():
            return entry
    for entry in all_entries:
        if entry.title and entry.title.strip().lower() == text.lower():
            return entry
    return None
