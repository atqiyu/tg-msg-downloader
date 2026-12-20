"""把 Telethon 消息对象转换为可序列化的元数据与可读文本。"""

from __future__ import annotations

import os
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from telethon import utils
from telethon.tl import types

from .utils import format_size, sanitize_filename


# ---------------------------------------------------------------------------
# 时间与实体信息
# ---------------------------------------------------------------------------

def to_local_iso(dt: Optional[datetime]) -> Optional[str]:
    """把 Telethon 的 UTC 时间转换为本地时区 ISO 字符串。"""
    if not dt:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone().isoformat(timespec="seconds")


def entity_type(entity) -> str:
    if isinstance(entity, types.Channel):
        return "channel" if entity.broadcast else "supergroup"
    if isinstance(entity, types.Chat):
        return "group"
    if isinstance(entity, types.User):
        return "private"
    return "unknown"


def entity_title(entity) -> str:
    title = getattr(entity, "title", None)
    if title:
        return title
    name = utils.get_display_name(entity)
    if name:
        return name
    return str(getattr(entity, "id", ""))


def entity_username(entity) -> Optional[str]:
    return getattr(entity, "username", None) or None


def chat_slug(entity) -> str:
    """输出目录中使用的聊天标识：优先用户名，其次类型_ID。"""
    username = entity_username(entity)
    if username:
        return sanitize_filename(username, fallback="chat", max_length=80)
    return f"{entity_type(entity)}_{getattr(entity, 'id', 'unknown')}"


def message_link(entity, message_id: int) -> Optional[str]:
    username = entity_username(entity)
    if username:
        return f"https://t.me/{username}/{message_id}"
    if isinstance(entity, types.Channel):
        return f"https://t.me/c/{entity.id}/{message_id}"
    return None


def _sender_info(obj) -> Dict[str, Any]:
    sender = None
    try:
        sender = obj.sender
    except Exception:
        sender = None

    info: Dict[str, Any] = {
        "id": getattr(obj, "sender_id", None),
        "name": None,
        "username": None,
    }
    if sender is not None:
        try:
            info["id"] = utils.get_peer_id(sender)
        except Exception:
            pass
        name = utils.get_display_name(sender)
        if name:
            info["name"] = name
        info["username"] = getattr(sender, "username", None)
    elif getattr(obj, "post_author", None):
        info["name"] = obj.post_author
    return info


# ---------------------------------------------------------------------------
# 媒体类型与文件名
# ---------------------------------------------------------------------------

def classify_media(message) -> str:
    """根据 Telethon 媒体对象判断媒体类型（修复了 hasattr 误判问题）。"""
    media = getattr(message, "media", None)
    if media is None:
        return "text"

    if isinstance(media, types.MessageMediaPhoto):
        return "photo"

    if isinstance(media, types.MessageMediaDocument):
        doc = media.document
        attrs = list(getattr(doc, "attributes", []) or []) if doc is not None else []

        if any(isinstance(a, types.DocumentAttributeSticker) for a in attrs):
            return "sticker"
        if any(isinstance(a, types.DocumentAttributeAnimated) for a in attrs):
            return "gif"

        video_attrs = [a for a in attrs if isinstance(a, types.DocumentAttributeVideo)]
        if any(getattr(a, "round_message", False) for a in video_attrs):
            return "video_note"

        audio_attrs = [a for a in attrs if isinstance(a, types.DocumentAttributeAudio)]
        if getattr(media, "voice", False) or any(
            getattr(a, "voice", False) for a in audio_attrs
        ):
            return "voice"
        if getattr(media, "video", False) or video_attrs:
            return "video"
        if getattr(media, "audio", False) or audio_attrs:
            return "audio"
        return "document"

    if isinstance(media, types.MessageMediaWebPage):
        return "webpage"
    if isinstance(media, types.MessageMediaContact):
        return "contact"
    if isinstance(
        media,
        (types.MessageMediaGeo, types.MessageMediaGeoLive, types.MessageMediaVenue),
    ):
        return "location"
    if isinstance(media, types.MessageMediaPoll):
        return "poll"
    if isinstance(media, types.MessageMediaDice):
        return "dice"
    if isinstance(media, types.MessageMediaGame):
        return "game"
    if isinstance(media, types.MessageMediaStory):
        return "story"

    name = type(media).__name__.replace("MessageMedia", "").lower()
    return name or "media"


def _downloadable_parts(message) -> Tuple[Optional[Any], Optional[Any]]:
    """返回 (Document, Photo) 中实际可下载的那个。"""
    media = getattr(message, "media", None)
    if media is None:
        return None, None

    doc = getattr(media, "document", None)
    photo = getattr(media, "photo", None)

    if isinstance(media, types.MessageMediaWebPage):
        web = media.webpage
        if isinstance(web, types.WebPage):
            doc = web.document or doc
            photo = web.photo or photo

    if isinstance(doc, types.Document):
        return doc, None
    if isinstance(photo, types.Photo):
        return None, photo
    return None, None


def _doc_attributes(doc) -> Dict[str, Any]:
    result: Dict[str, Any] = {
        "original_file_name": None,
        "width": None,
        "height": None,
        "duration": None,
        "performer": None,
        "title": None,
        "video_codec": None,
    }
    for attr in getattr(doc, "attributes", []) or []:
        if isinstance(attr, types.DocumentAttributeFilename) and attr.file_name:
            result["original_file_name"] = attr.file_name
        elif isinstance(attr, types.DocumentAttributeVideo):
            result["width"] = attr.w
            result["height"] = attr.h
            result["duration"] = attr.duration
            result["video_codec"] = getattr(attr, "video_codec", None)
        elif isinstance(attr, types.DocumentAttributeAudio):
            result["duration"] = attr.duration
            result["performer"] = attr.performer
            result["title"] = attr.title
    return result


class QualityNotFoundError(ValueError):
    """请求的视频分辨率/画质不存在。"""


def _video_attr(doc):
    if not isinstance(doc, types.Document):
        return None
    for attr in getattr(doc, "attributes", []) or []:
        if isinstance(attr, types.DocumentAttributeVideo):
            return attr
    return None


def list_video_versions(message) -> List[Dict[str, Any]]:
    """列出视频消息的可选版本（主文档 + alt_documents 中的 MP4 版本）。

    返回的字典中 doc 字段是 Telethon 的 Document 对象，不要直接 JSON 序列化。
    """
    media = getattr(message, "media", None)
    if not isinstance(media, types.MessageMediaDocument):
        return []

    docs: List[Tuple[Any, bool]] = []
    main_doc = getattr(media, "document", None)
    if isinstance(main_doc, types.Document):
        docs.append((main_doc, True))
    for alt in getattr(media, "alt_documents", None) or []:
        if isinstance(alt, types.Document) and alt is not main_doc:
            docs.append((alt, False))

    versions: List[Dict[str, Any]] = []
    seen_ids = set()
    for doc, is_main in docs:
        attr = _video_attr(doc)
        if attr is None or doc.id in seen_ids:
            continue
        mime = (getattr(doc, "mime_type", "") or "").lower()
        if not (mime.startswith("video/") or mime == "application/octet-stream"):
            continue
        width = getattr(attr, "w", None)
        height = getattr(attr, "h", None)
        if not width or not height:
            continue
        seen_ids.add(doc.id)
        versions.append(
            {
                "doc": doc,
                "is_main": is_main,
                "width": width,
                "height": height,
                "duration": getattr(attr, "duration", None),
                "codec": getattr(attr, "video_codec", None),
                "size": getattr(doc, "size", None),
                "mime_type": getattr(doc, "mime_type", None),
                "resolution": f"{min(width, height)}p",
                "file_name": _doc_attributes(doc)["original_file_name"],
            }
        )
    return versions


def _pick_preferred_variant(candidates: List[Dict[str, Any]]) -> Dict[str, Any]:
    """同一分辨率有多个编码时优先 H.264（兼容性最好）。"""
    h264 = [
        v
        for v in candidates
        if (v.get("codec") or "").lower() in ("h264", "avc", "avc1")
    ]
    return (h264 or candidates)[0]


def select_video_variant(message, quality: Optional[str]) -> Optional[Dict[str, Any]]:
    """按画质参数选择视频版本。

    非视频消息返回 None。
    quality 支持：original/原版（默认）、best、worst、以及 1080p/720p/480p/720 等分辨率。
    """
    versions = list_video_versions(message)
    if not versions:
        return None

    main = next((v for v in versions if v["is_main"]), None)
    if quality is None:
        return main or versions[0]

    raw = str(quality).strip().lower()
    if raw in ("", "original", "orig", "原版", "原始", "best", "highest", "最高"):
        if main is not None:
            return main
        return max(versions, key=lambda v: min(v["width"], v["height"]))

    if raw in ("worst", "lowest", "smallest", "最低", "最小"):
        alternatives = [v for v in versions if not v["is_main"]]
        pool = alternatives or versions
        lowest = min(min(v["width"], v["height"]) for v in pool)
        candidates = [
            v for v in pool if min(v["width"], v["height"]) == lowest
        ]
        return _pick_preferred_variant(candidates)

    digits = raw[:-1] if raw.endswith("p") else raw
    if not digits.isdigit() or int(digits) <= 0:
        raise QualityNotFoundError(
            f"无法识别的画质参数 {quality!r}；"
            "可用值: original / best / worst，或分辨率如 1080p、720p、480p"
        )
    target = int(digits)

    alternatives = [
        v
        for v in versions
        if not v["is_main"] and min(v["width"], v["height"]) == target
    ]
    if alternatives:
        return _pick_preferred_variant(alternatives)

    if main is not None and min(main["width"], main["height"]) == target:
        return main

    available = sorted(
        {min(v["width"], v["height"]) for v in versions}, reverse=True
    )
    available_text = ", ".join(f"{value}p" for value in available)
    raise QualityNotFoundError(
        f"该视频没有 {target}p 版本；可用分辨率: {available_text}"
    )


def variant_filename(message, kind: str, variant: Dict[str, Any]) -> str:
    """给选中的视频版本生成文件名（非主版本追加 _720p 之类的后缀）。"""
    base = resolve_media_filename(message, kind)
    if variant.get("is_main"):
        return base
    stem, ext = os.path.splitext(base)
    if not ext:
        ext = utils.get_extension(variant["doc"]) or ".mp4"
    resolution = variant.get("resolution") or "alt"
    return sanitize_filename(
        f"{stem}_{resolution}{ext}",
        fallback=f"video_{message.id}_{resolution}{ext}",
    )


def _public_variant(variant: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "resolution": variant.get("resolution"),
        "width": variant.get("width"),
        "height": variant.get("height"),
        "codec": variant.get("codec"),
        "size": variant.get("size"),
        "file_name": variant.get("file_name"),
        "is_main": bool(variant.get("is_main")),
    }


def _photo_size_info(photo) -> Dict[str, Any]:
    best = None
    best_size = 0
    for size in getattr(photo, "sizes", []) or []:
        if isinstance(size, types.PhotoSize):
            current = size.size or 0
        elif isinstance(size, types.PhotoSizeProgressive):
            current = max(size.sizes) if size.sizes else 0
        else:
            continue
        if current >= best_size:
            best_size = current
            best = size
    if best is None:
        return {}
    info: Dict[str, Any] = {"mime_type": "image/jpeg"}
    if best_size:
        info["size"] = best_size
    if getattr(best, "w", None):
        info["width"] = best.w
    if getattr(best, "h", None):
        info["height"] = best.h
    return info


def resolve_media_filename(message, kind: str) -> str:
    """确定媒体保存时使用的文件名（不含目录）。"""
    doc, photo = _downloadable_parts(message)

    if doc is not None:
        attrs = _doc_attributes(doc)
        ext = utils.get_extension(doc) or ""
        original = attrs["original_file_name"]
        if original:
            name = sanitize_filename(original, fallback=f"{kind}_{message.id}")
            if not os.path.splitext(name)[1] and ext:
                name += ext
            return name

        if attrs["performer"] and attrs["title"]:
            base = f"{attrs['performer']} - {attrs['title']}"
        else:
            base = f"{kind}_{message.id}"
        return sanitize_filename(f"{base}{ext}", fallback=f"file_{message.id}")

    if photo is not None:
        return f"photo_{message.id}.jpg"

    if isinstance(getattr(message, "media", None), types.MessageMediaContact):
        return f"contact_{message.id}.vcard"

    return sanitize_filename(f"{kind}_{message.id}", fallback=f"file_{message.id}")


def build_media_info(
    message, video_variant: Optional[Dict[str, Any]] = None
) -> Optional[Dict[str, Any]]:
    """构建媒体元数据；没有媒体时返回 None。

    传入 video_variant 时，元数据中的文件信息会反映选中的视频画质版本。
    """
    media = getattr(message, "media", None)
    if media is None:
        return None

    kind = classify_media(message)
    info: Dict[str, Any] = {"type": kind}

    doc, photo = _downloadable_parts(message)
    use_alt = bool(video_variant and not video_variant.get("is_main"))
    if use_alt:
        doc = video_variant["doc"]
    downloadable = (
        doc is not None
        or photo is not None
        or isinstance(media, types.MessageMediaContact)
    )

    if downloadable:
        if use_alt:
            info["file_name"] = variant_filename(message, kind, video_variant)
        else:
            info["file_name"] = resolve_media_filename(message, kind)

    if doc is not None:
        attrs = _doc_attributes(doc)
        info["mime_type"] = getattr(doc, "mime_type", None)
        info["size"] = getattr(doc, "size", None)
        if attrs["original_file_name"]:
            info["original_file_name"] = attrs["original_file_name"]
        for key in ("width", "height", "duration", "performer", "title"):
            if attrs[key] is not None:
                info[key] = attrs[key]
        if attrs["video_codec"]:
            info["codec"] = attrs["video_codec"]
    elif photo is not None:
        info.update(_photo_size_info(photo))

    if kind == "video":
        versions = list_video_versions(message)
        if versions:
            selected = video_variant or next(
                (v for v in versions if v["is_main"]), versions[0]
            )
            if selected.get("resolution"):
                info["resolution"] = selected["resolution"]
            if selected.get("codec"):
                info["codec"] = selected["codec"]
            if selected.get("is_main"):
                info["is_original"] = True
            info["available_versions"] = [
                _public_variant(variant) for variant in versions
            ]

    if isinstance(media, types.MessageMediaWebPage):
        web = media.webpage
        if isinstance(web, types.WebPage):
            info["webpage"] = {
                "url": web.url,
                "display_url": getattr(web, "display_url", None),
                "title": getattr(web, "title", None),
                "description": getattr(web, "description", None),
                "site_name": getattr(web, "site_name", None),
                "type": type(web).__name__,
            }

    elif isinstance(media, types.MessageMediaContact):
        info.update(
            {
                "first_name": media.first_name,
                "last_name": media.last_name,
                "phone_number": media.phone_number,
            }
        )

    elif isinstance(
        media,
        (types.MessageMediaGeo, types.MessageMediaGeoLive, types.MessageMediaVenue),
    ):
        geo = getattr(media, "geo", None)
        if geo is not None:
            info["latitude"] = getattr(geo, "lat", None)
            info["longitude"] = getattr(geo, "long", None)
            info["access_hash"] = getattr(geo, "access_hash", None)
        if isinstance(media, types.MessageMediaVenue):
            info["venue_title"] = media.title
            info["address"] = media.address

    elif isinstance(media, types.MessageMediaPoll):
        poll = getattr(media, "poll", None)
        question = getattr(poll, "question", None) if poll else None
        info["question"] = getattr(question, "text", None)

    if getattr(message, "grouped_id", None):
        info["grouped_id"] = message.grouped_id

    return info


# ---------------------------------------------------------------------------
# 消息元数据
# ---------------------------------------------------------------------------

def _forward_info(message) -> Optional[Dict[str, Any]]:
    try:
        forward = message.forward
    except Exception:
        forward = None
    if forward is None:
        return None

    fwd_chat = None
    fwd_sender = None
    try:
        fwd_chat = forward.chat
    except Exception:
        pass
    try:
        fwd_sender = forward.sender
    except Exception:
        pass

    from_chat_id = None
    from_sender_id = None
    from_name = None
    if fwd_chat is not None:
        try:
            from_chat_id = utils.get_peer_id(fwd_chat)
        except Exception:
            pass
        from_name = utils.get_display_name(fwd_chat) or None
    if fwd_sender is not None:
        try:
            from_sender_id = utils.get_peer_id(fwd_sender)
        except Exception:
            pass
        if not from_name:
            from_name = utils.get_display_name(fwd_sender) or None
    if not from_name:
        from_name = getattr(forward, "from_name", None) or getattr(
            forward, "post_author", None
        )

    return {
        "from_name": from_name,
        "from_chat_id": from_chat_id,
        "from_sender_id": from_sender_id,
        "from_msg_id": getattr(forward, "channel_post", None)
        or getattr(forward, "saved_from_msg_id", None),
        "date": to_local_iso(getattr(forward, "date", None)),
        "post_author": getattr(forward, "post_author", None),
    }


def _reply_to_id(message) -> Optional[int]:
    reply_id = getattr(message, "reply_to_msg_id", None)
    if reply_id is not None:
        return reply_id
    reply_obj = getattr(message, "reply_to", None)
    if reply_obj is not None:
        return getattr(reply_obj, "reply_to_msg_id", None)
    return None


def build_message_metadata(
    message,
    chat,
    downloaded_files: Optional[List[str]] = None,
    media_info: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """把 Telethon 消息转换为字典元数据。"""
    if media_info is None and getattr(message, "media", None) is not None:
        media_info = build_media_info(message)

    raw_text = (
        getattr(message, "raw_text", None)
        or getattr(message, "message", None)
        or ""
    )
    markdown_text = getattr(message, "text", None)
    if markdown_text is None:
        markdown_text = raw_text

    replies = getattr(message, "replies", None)
    replies_count = getattr(replies, "replies", None) if replies is not None else None
    discussion_channel_id = (
        getattr(replies, "channel_id", None) if replies is not None else None
    )
    comments_enabled = bool(getattr(replies, "comments", False)) if replies else False

    meta: Dict[str, Any] = {
        "id": message.id,
        "chat_id": getattr(chat, "id", None),
        "chat_marked_id": None,
        "chat_title": entity_title(chat),
        "chat_username": entity_username(chat),
        "chat_type": entity_type(chat),
        "link": message_link(chat, message.id),
        "date": to_local_iso(getattr(message, "date", None)),
        "edit_date": to_local_iso(getattr(message, "edit_date", None)),
        "sender": _sender_info(message),
        "text": raw_text,
        "text_markdown": markdown_text,
        "is_reply": bool(getattr(message, "is_reply", False) or _reply_to_id(message)),
        "reply_to_msg_id": _reply_to_id(message),
        "forward": _forward_info(message),
        "media": media_info,
        "grouped_id": getattr(message, "grouped_id", None),
        "views": getattr(message, "views", None),
        "forwards": getattr(message, "forwards", None),
        "replies_count": replies_count,
        "comments_enabled": comments_enabled,
        "discussion_channel_id": discussion_channel_id,
        "post_author": getattr(message, "post_author", None),
        "downloaded_files": list(downloaded_files or []),
        "downloaded_at": datetime.now(timezone.utc).astimezone().isoformat(
            timespec="seconds"
        ),
    }
    try:
        meta["chat_marked_id"] = utils.get_peer_id(chat)
    except Exception:
        pass

    action = getattr(message, "action", None)
    if action is not None:
        meta["service_action"] = type(action).__name__
    return meta


def build_comment_metadata(comment) -> Dict[str, Any]:
    raw_text = (
        getattr(comment, "raw_text", None)
        or getattr(comment, "message", None)
        or ""
    )
    meta: Dict[str, Any] = {
        "id": comment.id,
        "date": to_local_iso(getattr(comment, "date", None)),
        "sender": _sender_info(comment),
        "text": raw_text,
        "media_type": classify_media(comment),
        "reply_to_msg_id": _reply_to_id(comment),
        "views": getattr(comment, "views", None),
    }
    chat_id = getattr(comment, "chat_id", None)
    if chat_id is not None:
        meta["chat_id"] = chat_id
    return meta


# ---------------------------------------------------------------------------
# 可读文本导出
# ---------------------------------------------------------------------------

def format_message_text(meta: Dict[str, Any]) -> str:
    lines: List[str] = []
    lines.append(f"聊天: {meta.get('chat_title')} [{meta.get('chat_type')}]")
    lines.append(
        f"聊天 ID: {meta.get('chat_marked_id')} (内部 ID: {meta.get('chat_id')})"
    )
    if meta.get("link"):
        lines.append(f"链接: {meta['link']}")
    lines.append(f"消息 ID: {meta.get('id')}")
    lines.append(f"时间: {meta.get('date')}")
    if meta.get("edit_date"):
        lines.append(f"编辑时间: {meta['edit_date']}")

    sender = meta.get("sender") or {}
    sender_name = sender.get("name") or "(未知)"
    sender_extra = []
    if sender.get("username"):
        sender_extra.append(f"@{sender['username']}")
    if sender.get("id") is not None:
        sender_extra.append(f"ID: {sender['id']}")
    extra_str = f" ({', '.join(sender_extra)})" if sender_extra else ""
    lines.append(f"发送者: {sender_name}{extra_str}")

    stats = []
    if meta.get("views") is not None:
        stats.append(f"浏览: {meta['views']}")
    if meta.get("forwards") is not None:
        stats.append(f"转发: {meta['forwards']}")
    if meta.get("replies_count") is not None:
        stats.append(f"评论: {meta['replies_count']}")
    if stats:
        lines.append("统计: " + " | ".join(stats))

    if meta.get("is_reply"):
        lines.append(f"回复消息 ID: {meta.get('reply_to_msg_id')}")

    forward = meta.get("forward")
    if forward:
        fwd_parts = []
        if forward.get("from_name"):
            fwd_parts.append(str(forward["from_name"]))
        if forward.get("from_msg_id"):
            fwd_parts.append(f"消息 ID: {forward['from_msg_id']}")
        if forward.get("date"):
            fwd_parts.append(str(forward["date"]))
        lines.append("转发来源: " + (" | ".join(fwd_parts) if fwd_parts else "(未知)"))

    lines.extend(["", "=== 正文 ===", meta.get("text") or "(无文本)"])

    media = meta.get("media")
    if media:
        lines.extend(["", "=== 媒体 ==="])
        lines.append(f"类型: {media.get('type')}")
        if media.get("file_name"):
            lines.append(f"文件名: {media['file_name']}")
        if media.get("size") is not None:
            lines.append(f"大小: {format_size(media['size'])}")
        if media.get("mime_type"):
            lines.append(f"MIME: {media['mime_type']}")
        if media.get("width") or media.get("height"):
            lines.append(f"尺寸: {media.get('width')}x{media.get('height')}")
        if media.get("resolution"):
            lines.append(f"分辨率: {media['resolution']}")
        if media.get("codec"):
            lines.append(f"编码: {media['codec']}")
        if media.get("duration") is not None:
            lines.append(f"时长: {media['duration']} 秒")
        versions = media.get("available_versions") or []
        if len(versions) > 1:
            lines.append("可选视频版本:")
            for version in versions:
                source = "原始" if version.get("is_main") else (version.get("codec") or "?")
                lines.append(
                    f"  - {version.get('resolution')} "
                    f"({version.get('width')}x{version.get('height')}, "
                    f"{source}, {format_size(version.get('size'))})"
                )
        if media.get("performer") or media.get("title"):
            lines.append(
                f"音频信息: {media.get('performer') or ''} - {media.get('title') or ''}"
            )
        if media.get("webpage"):
            web = media["webpage"]
            lines.append(f"网页标题: {web.get('title') or '(无)'}")
            lines.append(f"网页链接: {web.get('url') or '(无)'}")
        files = meta.get("downloaded_files") or []
        if files:
            lines.append("本地文件:")
            for path in files:
                lines.append(f"  - {path}")

    return "\n".join(lines) + "\n"


def format_album_text(metas: List[Dict[str, Any]]) -> str:
    blocks = []
    for meta in metas:
        header = f"--- 消息 {meta.get('id')} | {meta.get('date')} ---"
        body = meta.get("text") or "(无文本)"
        files = meta.get("downloaded_files") or []
        block = [header, body]
        if files:
            block.extend([f"文件: {path}" for path in files])
        blocks.append("\n".join(block))
    return "\n\n".join(blocks) + "\n"


def format_comments_text(comments: List[Dict[str, Any]]) -> str:
    lines = [f"=== 评论 ({len(comments)} 条) ===", ""]
    for idx, comment in enumerate(comments, 1):
        sender = comment.get("sender") or {}
        name = sender.get("name") or "(未知)"
        username = f" (@{sender['username']})" if sender.get("username") else ""
        sender_id = f" ID:{sender['id']}" if sender.get("id") is not None else ""
        lines.append(f"[{idx}] {comment.get('id')} | {comment.get('date')} | {name}{username}{sender_id}")
        if comment.get("reply_to_msg_id"):
            lines.append(f"    回复评论 ID: {comment['reply_to_msg_id']}")
        if comment.get("media_type") and comment["media_type"] != "text":
            lines.append(f"    媒体类型: {comment['media_type']}")
        text = comment.get("text") or "(无文本)"
        for line in text.splitlines() or ["(无文本)"]:
            lines.append(f"    {line}")
        lines.append("")
    return "\n".join(lines) + "\n"
