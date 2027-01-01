"""下载单条（或同一媒体组）Telegram 消息及其媒体、评论。"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from telethon import TelegramClient

from . import fast_download
from .links import MessageTarget
from .metadata import (
    QualityNotFoundError,
    build_comment_metadata,
    build_media_info,
    build_message_metadata,
    chat_slug,
    classify_media,
    entity_title,
    entity_type,
    format_album_text,
    format_comments_text,
    format_message_text,
    select_video_variant,
)
from .telegram import fetch_album, fetch_comments, fetch_message, resolve_chat
from .utils import format_size

log = logging.getLogger("tgmsg.downloader")


def _write_json(path: Path, data: Any) -> None:
    path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def _create_progress(
    file_name: str,
    total: Optional[int],
    enabled: bool,
    on_progress: Optional[Callable[[Dict[str, Any]], None]] = None,
    message_id: Optional[int] = None,
):
    """创建 tqdm 进度条和 Telethon 进度回调。"""
    if not enabled and on_progress is None:
        return None, None

    bar = None
    if enabled:
        try:
            from tqdm import tqdm
        except ImportError:
            tqdm = None
        if tqdm is not None:
            desc = file_name if len(file_name) <= 32 else file_name[:29] + "..."
            bar = tqdm(
                total=total if total else None,
                unit="B",
                unit_scale=True,
                desc=desc,
                leave=False,
            )
    state = {"last": 0}

    def callback(current, total_bytes=None):
        current = int(current or 0)
        effective_total = total_bytes or total
        if bar is not None:
            if total_bytes and not bar.total:
                bar.total = total_bytes
                bar.refresh()
            if current < state["last"]:
                # 例如切换数据中心后重新下载，进度条归零
                bar.reset(total=total_bytes or bar.total)
                state["last"] = 0
            delta = current - state["last"]
            if delta > 0:
                bar.update(delta)
        state["last"] = current
        if on_progress is not None:
            on_progress(
                {
                    "file_name": file_name,
                    "message_id": message_id,
                    "current": current,
                    "total": effective_total,
                }
            )

    return bar, callback


def _media_dc_id(source) -> Optional[int]:
    """Best-effort Telegram DC id from a Message/Document/Photo-like object."""
    for attr in ("document", "photo"):
        obj = getattr(source, attr, None)
        dc_id = getattr(obj, "dc_id", None)
        if isinstance(dc_id, int) and dc_id > 0:
            return dc_id
    media = getattr(source, "media", None)
    if media is not None:
        for attr in ("document", "photo"):
            obj = getattr(media, attr, None)
            dc_id = getattr(obj, "dc_id", None)
            if isinstance(dc_id, int) and dc_id > 0:
                return dc_id
    return None


async def _download_media(
    client: TelegramClient,
    media_source,
    media_dir: Path,
    file_name: str,
    total: Optional[int],
    quiet: bool,
    *,
    on_progress: Optional[Callable[[Dict[str, Any]], None]] = None,
    message_id: Optional[int] = None,
) -> Optional[Path]:
    """下载单条消息的媒体文件（或指定的 Document），返回实际落盘路径。"""
    media_dir.mkdir(parents=True, exist_ok=True)
    target_path = media_dir / file_name

    bar, callback = _create_progress(
        file_name,
        total,
        enabled=not quiet,
        on_progress=on_progress,
        message_id=message_id,
    )
    dc_token = fast_download.set_download_dc_hint(_media_dc_id(media_source))
    try:
        result = await client.download_media(
            media_source,
            file=str(target_path),
            progress_callback=callback,
        )
    finally:
        fast_download.reset_download_dc_hint(dc_token)
        if bar is not None:
            bar.close()

    if not result:
        return None
    result_path = Path(result)
    if not result_path.exists():
        return None
    return result_path


async def download_target(
    client: TelegramClient,
    target: MessageTarget,
    output_dir: str | Path,
    *,
    entity=None,
    album: bool = True,
    comments: bool = False,
    comments_limit: Optional[int] = 100,
    no_media: bool = False,
    quiet: bool = False,
    quality: Optional[str] = None,
    progress_callback: Optional[Callable[[Dict[str, Any]], None]] = None,
) -> Dict[str, Any]:
    """下载指定消息，返回结果摘要字典。

    quality 用于视频：None/original 下载原始文件，best、worst 或 1080p/720p/480p 等。
    progress_callback 会在媒体下载过程中收到进度字典（供 Web 任务使用）。
    """
    if entity is None:
        entity = await resolve_chat(client, target.chat)
    message = await fetch_message(client, entity, target.message_id)

    if album and getattr(message, "grouped_id", None):
        messages = await fetch_album(client, entity, message)
    else:
        messages = [message]
    comment_source = message
    if len(messages) > 1:
        comment_source = next(
            (msg for msg in messages if getattr(msg, "replies", None) is not None),
            message,
        )

    target_dir = Path(output_dir) / chat_slug(entity) / str(message.id)
    media_root = target_dir / "media"
    target_dir.mkdir(parents=True, exist_ok=True)

    log.info(
        "聊天: %s [%s] | 目标消息: %s | 输出目录: %s",
        entity_title(entity),
        entity_type(entity),
        message.id,
        target_dir,
    )
    if len(messages) > 1:
        log.info("检测到媒体组，共 %s 条消息，将一并下载", len(messages))

    metas: List[Dict[str, Any]] = []
    all_files: List[str] = []

    async with fast_download.DownloadSession(client):
        for msg in messages:
            variant = None
            if quality:
                if classify_media(msg) == "video":
                    try:
                        variant = select_video_variant(msg, quality)
                    except QualityNotFoundError as exc:
                        if msg.id == message.id:
                            raise
                        log.warning("消息 %s: %s，改为下载原始版本", msg.id, exc)
                        variant = None
                elif msg.id == message.id:
                    log.info("该消息不是视频，忽略 --quality 设置")

            media_info = build_media_info(msg, video_variant=variant)
            download_source = (
                variant["doc"] if (variant and not variant.get("is_main")) else msg
            )
            downloaded_files: List[str] = []

            if not no_media and media_info and media_info.get("file_name"):
                media_dir = media_root / str(msg.id)
                try:
                    saved = await _download_media(
                        client,
                        download_source,
                        media_dir,
                        media_info["file_name"],
                        media_info.get("size"),
                        quiet,
                        on_progress=progress_callback,
                        message_id=msg.id,
                    )
                except Exception as exc:  # noqa: BLE001 - 单条消息媒体失败不阻断整体流程
                    log.warning("消息 %s 的媒体下载失败: %s", msg.id, exc)
                    saved = None

                if saved is not None:
                    try:
                        rel = saved.resolve().relative_to(target_dir.resolve()).as_posix()
                    except ValueError:
                        rel = str(saved)
                    downloaded_files.append(rel)
                    all_files.append(rel)
                    try:
                        size_text = format_size(saved.stat().st_size)
                    except OSError:
                        size_text = "未知"
                    log.info("已下载媒体: %s (%s)", saved.name, size_text)

            meta = build_message_metadata(
                msg, entity, downloaded_files, media_info=media_info
            )
            metas.append(meta)

    target_meta = next(m for m in metas if m["id"] == message.id)
    _write_json(target_dir / "message.json", target_meta)
    (target_dir / "message.txt").write_text(
        format_message_text(target_meta), encoding="utf-8"
    )

    if len(metas) > 1:
        _write_json(
            target_dir / "album.json",
            {"grouped_id": message.grouped_id, "messages": metas},
        )
        (target_dir / "album.txt").write_text(
            format_album_text(metas), encoding="utf-8"
        )

    comment_metas: List[Dict[str, Any]] = []
    if comments:
        effective_limit = None if comments_limit in (None, 0) else comments_limit
        raw_comments = await fetch_comments(
            client, entity, comment_source, effective_limit
        )
        comment_metas = [build_comment_metadata(c) for c in raw_comments]
        _write_json(target_dir / "comments.json", comment_metas)
        (target_dir / "comments.txt").write_text(
            format_comments_text(comment_metas), encoding="utf-8"
        )
        log.info("已保存评论 %s 条", len(comment_metas))

    return {
        "chat_title": entity_title(entity),
        "chat_id": getattr(entity, "id", None),
        "message_id": message.id,
        "message_ids": [m["id"] for m in metas],
        "output_dir": str(target_dir),
        "files": all_files,
        "comments_count": len(comment_metas),
        "metadata": target_meta,
    }