"""聊天头像与消息缩略图：提取、下载辅助、MIME 识别与内存缓存。"""

from __future__ import annotations

from collections import OrderedDict
from typing import Any, Hashable, List, Optional, Tuple

from telethon import types, utils

TARGET_THUMB_EDGE = 320
_MAX_CACHE_BYTES = 32 * 1024 * 1024

SizeEntry = Tuple[bytes, str]


def profile_photo_id(entity) -> Optional[int]:
    """返回用户/群组/频道的头像 photo_id；没有头像时返回 None。"""
    photo = getattr(entity, "photo", None)
    if isinstance(photo, (types.UserProfilePhoto, types.ChatPhoto)):
        photo_id = getattr(photo, "photo_id", None)
        if isinstance(photo_id, int) and photo_id > 0:
            return photo_id
    return None


def entity_cache_key(entity, fallback: str = "") -> str:
    """用带标记的 peer ID 作为聊天缓存键，无法获取时回退到实体 ID。"""
    try:
        return str(utils.get_peer_id(entity))
    except Exception:  # noqa: BLE001
        value = getattr(entity, "id", None)
        return str(value) if value is not None else str(fallback)


def _thumbnail_source(message) -> Optional[Tuple[str, Any]]:
    """返回消息中可用于提取缩略图的 (类型, Photo/Document) 对象。"""
    media = getattr(message, "media", None)
    if media is None:
        return None
    if isinstance(media, types.MessageMediaPhoto):
        photo = getattr(media, "photo", None)
        if isinstance(photo, types.Photo):
            return "photo", photo
        return None
    if isinstance(media, types.MessageMediaDocument):
        document = getattr(media, "document", None)
        if isinstance(document, types.Document):
            return "document", document
        return None
    if isinstance(media, types.MessageMediaWebPage):
        webpage = getattr(media, "webpage", None)
        if isinstance(webpage, types.WebPage):
            if isinstance(getattr(webpage, "document", None), types.Document):
                return "document", webpage.document
            if isinstance(getattr(webpage, "photo", None), types.Photo):
                return "photo", webpage.photo
    return None


def _image_sizes(thumbs) -> List[Any]:
    """过滤出可用的图片缩略图尺寸（忽略视频、路径占位和空尺寸）。"""
    result: List[Any] = []
    for size in list(thumbs or ()):
        if isinstance(
            size,
            (
                types.PhotoSize,
                types.PhotoSizeProgressive,
                types.PhotoCachedSize,
                types.PhotoStrippedSize,
            ),
        ):
            result.append(size)
    return result


def choose_thumbnail_size(thumbs, target_edge: int = TARGET_THUMB_EDGE):
    """挑选适合网页展示的缩略图尺寸。

    优先选择达到目标边长的最小尺寸，避免一页消息拉取过大的图片；
    若都小于目标尺寸则取最大的一张。没有尺寸信息的尺寸类型（如
    PhotoStrippedSize）仅作为兜底。
    """
    candidates = _image_sizes(thumbs)
    if not candidates:
        return None

    measured: List[Tuple[Any, int]] = []
    for size in candidates:
        width = int(getattr(size, "w", 0) or 0)
        height = int(getattr(size, "h", 0) or 0)
        if width > 0 and height > 0:
            measured.append((size, max(width, height)))
    if measured:
        measured.sort(key=lambda item: item[1])
        for size, edge in measured:
            if edge >= target_edge:
                return size
        return measured[-1][0]

    for size in candidates:
        if isinstance(size, types.PhotoCachedSize):
            return size
    for size in candidates:
        if isinstance(size, types.PhotoStrippedSize):
            return size
    return candidates[-1]


def thumbnail_meta(message) -> Tuple[bool, Optional[int]]:
    """返回 (是否有缩略图, 版本号)。版本号用于前端 URL 缓存失效。"""
    source = _thumbnail_source(message)
    if source is None:
        return False, None
    kind, obj = source
    thumbs = obj.sizes if kind == "photo" else getattr(obj, "thumbs", None)
    size = choose_thumbnail_size(thumbs)
    if size is None:
        return False, None
    version = getattr(obj, "id", None)
    return True, version if isinstance(version, int) else None


def sniff_image_mime(data: Optional[bytes]) -> Optional[str]:
    """根据文件头识别常见位图格式，仅返回可安全用于 <img> 的图片 MIME。"""
    if not data:
        return None
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data.startswith(b"BM"):
        return "image/bmp"
    if len(data) >= 12 and data[4:8] == b"ftyp" and data[8:12] in (b"avif", b"avis"):
        return "image/avif"
    return None


async def download_message_thumbnail(client, message) -> Optional[bytes]:
    """下载消息的缩略图字节。

    直接调用 ``client.download_file(location, bytes)`` 且不传 ``file_size``：
    这样会走 Telethon 原生单连接下载，避免项目里的并行下载补丁为每张
    小缩略图额外建立多条 MTProto 连接。
    """
    source = _thumbnail_source(message)
    if source is None:
        return None
    kind, obj = source
    thumbs = obj.sizes if kind == "photo" else getattr(obj, "thumbs", None)
    size = choose_thumbnail_size(thumbs)
    if size is None:
        return None

    if isinstance(size, types.PhotoStrippedSize):
        try:
            data = utils.stripped_photo_to_jpg(size.bytes)
        except Exception:  # noqa: BLE001
            return None
        return bytes(data) if sniff_image_mime(data) else None

    if isinstance(size, types.PhotoCachedSize):
        inline = bytes(getattr(size, "bytes", b"") or b"")
        if sniff_image_mime(inline):
            return inline

    if kind == "photo":
        location = types.InputPhotoFileLocation(
            id=obj.id,
            access_hash=obj.access_hash,
            file_reference=obj.file_reference,
            thumb_size=size.type,
        )
    else:
        location = types.InputDocumentFileLocation(
            id=obj.id,
            access_hash=obj.access_hash,
            file_reference=obj.file_reference,
            thumb_size=size.type,
        )

    data = await client.download_file(location, bytes)
    if not isinstance(data, (bytes, bytearray)):
        return None
    result = bytes(data)
    return result if sniff_image_mime(result) else None


class BoundedByteCache:
    """按条目数与总字节数双重限制的 LRU 图片缓存。"""

    def __init__(
        self,
        max_entries: int = 512,
        max_bytes: int = _MAX_CACHE_BYTES,
    ):
        self.max_entries = max(1, int(max_entries))
        self.max_bytes = max(1, int(max_bytes))
        self._items: "OrderedDict[Hashable, SizeEntry]" = OrderedDict()
        self._total_bytes = 0

    def get(self, key: Hashable) -> Optional[SizeEntry]:
        try:
            value = self._items.pop(key)
        except KeyError:
            return None
        self._items[key] = value
        return value

    def put(self, key: Hashable, data: bytes, mime: str) -> None:
        payload = bytes(data)
        size = len(payload)
        if size > self.max_bytes:
            return
        old = self._items.pop(key, None)
        if old is not None:
            self._total_bytes -= len(old[0])
        self._items[key] = (payload, mime)
        self._total_bytes += size
        while (
            len(self._items) > self.max_entries
            or self._total_bytes > self.max_bytes
        ):
            _, (old_data, _) = self._items.popitem(last=False)
            self._total_bytes -= len(old_data)

    def clear(self) -> None:
        self._items.clear()
        self._total_bytes = 0

    def __len__(self) -> int:
        return len(self._items)

    @property
    def total_bytes(self) -> int:
        return self._total_bytes
