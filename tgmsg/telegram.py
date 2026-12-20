"""Telethon 客户端创建、实体解析与消息抓取辅助函数。"""

from __future__ import annotations

import logging
from typing import List, Optional

from telethon import TelegramClient, errors, types

from .config import Config, parse_proxy
from .links import ChatRef

log = logging.getLogger("tgmsg.telegram")


class MessageNotFoundError(LookupError):
    """目标消息不存在或当前账号无权访问。"""


def create_client(config: Config) -> TelegramClient:
    proxy = parse_proxy(config.proxy)
    if proxy:
        log.info("使用代理: %s://%s:%s", proxy["proxy_type"], proxy["addr"], proxy["port"])
    return TelegramClient(
        config.session,
        config.api_id,
        config.api_hash,
        proxy=proxy,
    )


async def _refresh_dialog_cache(client: TelegramClient) -> None:
    """刷新会话缓存中的实体（私有 -100 ID 依赖缓存里的 access_hash）。"""
    try:
        await client.get_dialogs(folder=0)
    except Exception as exc:  # noqa: BLE001 - 单个文件夹失败不应阻断后续尝试
        log.debug("读取主对话列表失败: %s", exc)
    try:
        await client.get_dialogs(folder=1)
    except Exception as exc:  # noqa: BLE001
        log.debug("读取归档对话列表失败: %s", exc)


async def resolve_chat(client: TelegramClient, chat_ref: ChatRef):
    """把用户名 / 数字 ID 解析成 Telethon 实体。

    Telethon 的 get_entity 对数字 ID（尤其 -100 前缀）依赖实体缓存；
    如果缓存里没有，会先尝试刷新一次对话列表再重试。
    """
    try:
        return await client.get_entity(chat_ref)
    except (
        ValueError,
        errors.UsernameInvalidError,
        errors.UsernameNotOccupiedError,
        errors.ChannelPrivateError,
    ) as first_error:
        log.info("会话缓存中没有找到 %s，正在刷新对话列表...", chat_ref)
        await _refresh_dialog_cache(client)
        try:
            return await client.get_entity(chat_ref)
        except Exception as second_error:  # noqa: BLE001
            raise ValueError(
                f"无法获取聊天 {chat_ref!r}。请确认链接/用户名/ID 正确，"
                f"当前账号已加入该群组或频道并且有权限查看目标消息。"
                f"原始错误: {first_error}"
            ) from second_error


async def fetch_message(client: TelegramClient, entity, message_id: int):
    """获取指定 ID 的单条消息。"""
    message = await client.get_messages(entity, ids=message_id)
    if not message or isinstance(message, types.MessageEmpty):
        raise MessageNotFoundError(
            f"未找到消息 {message_id}（可能已被删除、ID 不对，或当前账号无权访问）"
        )
    return message


async def fetch_album(client: TelegramClient, entity, message) -> List:
    """获取与 message 同一媒体组（grouped_id）的所有消息。"""
    grouped_id = getattr(message, "grouped_id", None)
    if not grouped_id:
        return [message]

    # 同一媒体组的消息 ID 通常紧密相邻，取前后 20 条足够覆盖常见相册
    start = max(1, message.id - 20)
    end = message.id + 20
    ids = list(range(start, end + 1))
    try:
        nearby = await client.get_messages(entity, ids=ids)
    except Exception as exc:  # noqa: BLE001
        log.warning("获取相册相邻消息失败，将只下载目标消息: %s", exc)
        return [message]

    album = [
        msg
        for msg in (nearby or [])
        if msg is not None and getattr(msg, "grouped_id", None) == grouped_id
    ]
    if message.id not in {m.id for m in album}:
        album.append(message)
    album.sort(key=lambda m: m.id)
    return album


async def fetch_comments(
    client: TelegramClient,
    entity,
    message,
    limit: Optional[int] = None,
) -> List:
    """获取频道帖子的评论；普通聊天/无评论区时返回空列表。"""
    replies = getattr(message, "replies", None)
    if replies is None:
        log.info("该消息没有评论区")
        return []

    try:
        comments = []
        # reply_to 参数只支持广播频道及其关联讨论组
        async for comment in client.iter_messages(
            entity, reply_to=message.id, limit=limit
        ):
            if comment is not None:
                comments.append(comment)
        return comments
    except errors.PeerIdInvalidError:
        log.warning("该会话不支持评论查询（只有频道帖子支持评论）")
    except errors.RPCError as exc:
        log.warning("读取评论失败: %s", exc)
    return []
