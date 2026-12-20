"""Telegram 消息链接与目标解析。"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional, Union
from urllib.parse import parse_qs, unquote, urlparse

ChatRef = Union[int, str]


class LinkParseError(ValueError):
    """无法解析用户输入的消息目标。"""


@dataclass(frozen=True)
class MessageTarget:
    """解析后的消息目标。

    chat 是可直接传给 Telethon get_entity 的引用：
    用户名（不含 @）或带 -100 前缀的频道/超级群整数 ID。
    """

    chat: ChatRef
    message_id: int
    topic_id: Optional[int] = None


_HOSTS = {
    "t.me",
    "www.t.me",
    "telegram.me",
    "www.telegram.me",
    "telegram.dog",
    "www.telegram.dog",
}
_NUMERIC_RE = re.compile(r"^\d+$")
_INT_RE = re.compile(r"^-?\d+$")
_CHANNEL_MARK = 1000000000000

# t.me 上不是用户名的保留路径
_RESERVED_PATHS = {
    "addemoji",
    "addlist",
    "addstickers",
    "boost",
    "confirmphone",
    "contact",
    "iv",
    "joinchat",
    "login",
    "proxy",
    "setlanguage",
    "share",
    "socks",
}


def _normalize_chat_ref(raw: str) -> ChatRef:
    raw = raw.strip()
    if not raw:
        raise LinkParseError("聊天用户名或 ID 不能为空")
    if _INT_RE.match(raw):
        return int(raw)
    if raw.startswith("@"):
        return raw[1:]
    return raw


def _parse_numeric_segments(segments: list[str], original: str) -> tuple[int, Optional[int]]:
    """从路径剩余段里取消息 ID 和可选的 topic/thread ID。

    Telegram 的链接可能是：
      /<username>/<msg_id>
      /<username>/<topic_id>/<msg_id>
      /c/<channel_id>/<msg_id>
      /c/<channel_id>/<topic_id>/<msg_id>
    """
    if not segments or not all(_NUMERIC_RE.match(seg) for seg in segments):
        raise LinkParseError(f"链接中没有有效的消息 ID: {original}")
    message_id = int(segments[-1])
    topic_id = int(segments[-2]) if len(segments) >= 2 else None
    if message_id <= 0:
        raise LinkParseError(f"消息 ID 必须是正整数: {original}")
    return message_id, topic_id


def _marked_channel_id(channel_id: int) -> int:
    """把内部频道 ID 转成 Telethon/Bot API 风格的 -100... 标记 ID。"""
    if channel_id > _CHANNEL_MARK:
        # 已经带了 100 前缀（例如 -1001234567890 形式的字符串被截出来的情况）
        return -channel_id
    return -(1000000000000 + channel_id)


def _parse_tg_scheme(parsed) -> MessageTarget:
    host = (parsed.netloc or "").lower()
    params = parse_qs(parsed.query)

    if host == "resolve":
        domain = (params.get("domain") or [""])[0].strip().lstrip("@")
        post = (params.get("post") or [""])[0].strip()
        if not domain:
            raise LinkParseError("tg://resolve 链接缺少 domain 参数")
        if not _NUMERIC_RE.match(post) or int(post) <= 0:
            raise LinkParseError("tg://resolve 链接缺少有效的 post 参数")
        return MessageTarget(chat=domain, message_id=int(post))

    if host == "privatepost":
        channel = (params.get("channel") or [""])[0].strip()
        post = (params.get("post") or [""])[0].strip()
        if not _NUMERIC_RE.match(channel):
            raise LinkParseError("tg://privatepost 链接缺少有效的 channel 参数")
        if not _NUMERIC_RE.match(post) or int(post) <= 0:
            raise LinkParseError("tg://privatepost 链接缺少有效的 post 参数")
        return MessageTarget(chat=_marked_channel_id(int(channel)), message_id=int(post))

    raise LinkParseError(f"不支持这种 tg:// 链接: {parsed.geturl()}")


def _parse_url(url: str) -> MessageTarget:
    parsed = urlparse(url)
    scheme = parsed.scheme.lower()
    if scheme == "tg":
        return _parse_tg_scheme(parsed)

    if scheme not in ("http", "https") or parsed.netloc.lower() not in _HOSTS:
        raise LinkParseError(f"不支持的链接地址: {url}")

    segments = [unquote(seg) for seg in parsed.path.split("/") if seg]
    # 网页预览链接 t.me/s/<username>/<id>
    if segments and segments[0] == "s":
        segments = segments[1:]

    if not segments:
        raise LinkParseError(f"链接中缺少聊天和消息 ID: {url}")

    first = segments[0]

    if first == "c":
        if len(segments) < 3:
            raise LinkParseError(f"私有频道链接格式应为 https://t.me/c/<频道ID>/<消息ID>: {url}")
        channel_str = segments[1]
        if not _NUMERIC_RE.match(channel_str):
            raise LinkParseError(f"无效的私有频道 ID: {url}")
        message_id, topic_id = _parse_numeric_segments(segments[2:], url)
        return MessageTarget(
            chat=_marked_channel_id(int(channel_str)),
            message_id=message_id,
            topic_id=topic_id,
        )

    if first.startswith("+") or first in _RESERVED_PATHS:
        raise LinkParseError(
            "这是邀请链接或非消息链接，无法定位具体消息。"
            "请使用形如 https://t.me/<用户名>/<消息ID> 或 https://t.me/c/<频道ID>/<消息ID> 的链接。"
        )

    if len(segments) < 2:
        raise LinkParseError(f"链接中缺少消息 ID: {url}")

    message_id, topic_id = _parse_numeric_segments(segments[1:], url)
    return MessageTarget(chat=first.lstrip("@"), message_id=message_id, topic_id=topic_id)


def parse_chat_ref(value: str) -> ChatRef:
    """解析聊天引用：@username / username / 数字 ID / t.me 消息链接。"""
    raw = (value or "").strip()
    if not raw:
        raise LinkParseError("聊天用户名或 ID 不能为空")
    lowered = raw.lower()
    if lowered.startswith(("http://", "https://", "tg://")) or "t.me/" in lowered:
        return parse_target(raw).chat
    return _normalize_chat_ref(raw)


def parse_target(target: str, message_id: Optional[int] = None) -> MessageTarget:
    """解析命令行传入的消息目标。

    支持：
      - https://t.me/<username>/<msg_id>
      - https://t.me/c/<channel_id>/<msg_id>
      - https://t.me/<username>/<topic_id>/<msg_id>（论坛主题）
      - tg://resolve?domain=<username>&post=<msg_id>
      - tg://privatepost?channel=<channel_id>&post=<msg_id>
      - <chat> <msg_id>（chat 可以是 @username、用户名、数字 ID）
      - <chat>:<msg_id> 简写
    """
    raw = (target or "").strip()
    if not raw:
        raise LinkParseError("目标不能为空")

    if message_id is not None:
        if message_id <= 0:
            raise LinkParseError("消息 ID 必须是正整数")
        if raw.lower().startswith(("http://", "https://", "tg://")) or "t.me/" in raw.lower():
            raise LinkParseError(
                "target 已经是消息链接时，不要再额外指定 message_id"
            )
        return MessageTarget(chat=_normalize_chat_ref(raw), message_id=message_id)

    lowered = raw.lower()
    if lowered.startswith(("http://", "https://", "tg://")):
        return _parse_url(raw)

    # 支持 chat:message_id 简写（用户名不含冒号，数字 ID 也不会）
    if ":" in raw:
        chat_part, _, id_part = raw.rpartition(":")
        id_part = id_part.strip()
        if chat_part.strip() and _NUMERIC_RE.match(id_part):
            parsed_id = int(id_part)
            if parsed_id <= 0:
                raise LinkParseError("消息 ID 必须是正整数")
            return MessageTarget(chat=_normalize_chat_ref(chat_part), message_id=parsed_id)

    # 容忍不带协议的链接，如 t.me/user/123
    candidate = "https://" + raw
    parsed = urlparse(candidate)
    if parsed.netloc.lower() in _HOSTS:
        return _parse_url(candidate)

    if _NUMERIC_RE.match(raw):
        raise LinkParseError(
            f"无法识别目标：只收到了一个数字参数 {raw}，缺少聊天名。"
            "如果你在 Windows PowerShell 中写的是「@用户名 消息ID」，PowerShell 会把 @用户名 "
            "当成 splatting 语法吞掉。请给用户名加引号（例如 \"@nvgaoshaonv\" 8392），"
            "或去掉 @（nvgaoshaonv 8392），也可以写成 nvgaoshaonv:8392。"
        )

    raise LinkParseError(
        "无法识别目标。请使用消息链接（如 https://t.me/channel/123 或 "
        "https://t.me/c/1234567890/123），或提供 <chat> <message_id>"
        "（PowerShell 中 @ 开头的用户名请加引号，或直接省略 @）。"
    )
