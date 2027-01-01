"""并行媒体下载加速。

Telethon 默认使用单条 MTProto 连接、按较小分块顺序请求文件；在代理/高延迟
网络下，每个分块都要等待一次往返（RTT），速度会非常慢。这里通过 monkey-patch
``TelegramClient._download_file``，在下载媒体时为同一文件开启多条并行 MTProto
连接（512KB 分块），原理来自 FastTelethon / mautrix-telegram（MIT License）。
"""

from __future__ import annotations

import asyncio
import contextvars
import inspect
import io
import logging
import math
import pathlib
from typing import Dict, List, Optional

from telethon import TelegramClient, helpers, types, utils
from telethon.errors import FileMigrateError
from telethon.network import MTProtoSender
from telethon.tl.alltlobjects import LAYER
from telethon.tl.functions import InvokeWithLayerRequest
from telethon.tl.functions.auth import (
    ExportAuthorizationRequest,
    ImportAuthorizationRequest,
)
from telethon.tl.functions.upload import GetFileRequest

log = logging.getLogger("tgmsg.fast_download")

DEFAULT_PART_SIZE_KB = 512
MAX_CONNECTIONS = 20
DEFAULT_CONNECTIONS = 8

_default_connection_count = DEFAULT_CONNECTIONS
_original_download_file = None

_download_dc_hint: contextvars.ContextVar[Optional[int]] = contextvars.ContextVar(
    "tgmsg_download_dc_hint", default=None
)
_current_pool: contextvars.ContextVar[Optional["DownloadPool"]] = contextvars.ContextVar(
    "tgmsg_download_pool", default=None
)


def set_download_dc_hint(dc_id: Optional[int]):
    """Hint the Telegram DC for the next download_media call in this context."""
    return _download_dc_hint.set(dc_id)


def reset_download_dc_hint(token) -> None:
    _download_dc_hint.reset(token)


class DownloadPool:
    """Reusable per-task pool of MTProto connections for parallel downloads.

    Reusing the same connections across the files of an album avoids
    reconnecting (and re-exporting authorization) for every file, which is a
    major cause of long pauses between album items.
    """

    def __init__(self, client: TelegramClient):
        self.client = client
        self._idle: Dict[int, List[MTProtoSender]] = {}
        self._auth_keys: Dict[int, bytes] = {}

    def auth_key(self, dc_id: int) -> Optional[bytes]:
        if dc_id == self.client.session.dc_id:
            return self.client.session.auth_key
        return self._auth_keys.get(dc_id)

    def remember_auth_key(self, dc_id: int, auth_key: Optional[bytes]) -> None:
        if auth_key and dc_id != self.client.session.dc_id:
            self._auth_keys[dc_id] = auth_key

    async def _connection_for(self, dc_id: int):
        dc = await self.client._get_dc(dc_id)
        return self.client._connection(
            dc.ip_address,
            dc.port,
            dc.id,
            loggers=self.client._log,
            proxy=self.client._proxy,
            local_addr=self.client._local_addr,
        )

    async def borrow(self, dc_id: int) -> Optional[MTProtoSender]:
        bucket = self._idle.get(dc_id)
        while bucket:
            sender = bucket.pop()
            if sender.is_connected():
                return sender
            try:
                await sender.connect(await self._connection_for(dc_id))
                return sender
            except Exception:  # noqa: BLE001 - discard broken pooled senders
                try:
                    await sender.disconnect()
                except Exception:  # noqa: BLE001
                    pass
        return None

    async def release(self, dc_id: int, sender: MTProtoSender) -> None:
        if not sender.is_connected():
            try:
                await sender.disconnect()
            except Exception:  # noqa: BLE001
                pass
            return
        bucket = self._idle.setdefault(dc_id, [])
        if len(bucket) >= MAX_CONNECTIONS:
            try:
                await sender.disconnect()
            except Exception:  # noqa: BLE001
                pass
            return
        bucket.append(sender)

    async def close(self) -> None:
        idle, self._idle = self._idle, {}
        senders = [sender for bucket in idle.values() for sender in bucket]
        if senders:
            await asyncio.gather(
                *(sender.disconnect() for sender in senders),
                return_exceptions=True,
            )


class DownloadSession:
    """Binds a DownloadPool to the current asyncio task (one download target)."""

    def __init__(self, client: TelegramClient):
        self.client = client
        self.pool = DownloadPool(client)
        self._token = None

    async def __aenter__(self) -> DownloadPool:
        self._token = _current_pool.set(self.pool)
        return self.pool

    async def __aexit__(self, exc_type, exc, tb) -> None:
        if self._token is not None:
            _current_pool.reset(self._token)
            self._token = None
        await self.pool.close()


class _CdnRedirectError(Exception):
    """文件在 CDN 上，需要回退到 Telethon 原生下载流程。"""

    def __init__(self, redirect):
        super().__init__("file requires CDN redirect")
        self.redirect = redirect


class DownloadSender:
    """一条独立的 MTProto 连接，负责文件的一部分分块。"""

    def __init__(self, client, sender, file, offset, limit, stride, count):
        self.client = client
        self.sender = sender
        self.request = GetFileRequest(file, offset=offset, limit=limit)
        self.stride = stride
        self.remaining = count

    async def next(self) -> Optional[bytes]:
        if not self.remaining:
            return None
        result = await self.client._call(self.sender, self.request)
        self.remaining -= 1
        self.request.offset += self.stride
        if isinstance(result, types.upload.FileCdnRedirect):
            raise _CdnRedirectError(result)
        return result.bytes

    async def disconnect(self):
        try:
            return await self.sender.disconnect()
        except Exception:  # noqa: BLE001
            return None


class ParallelDownloader:
    """为单个文件建立多条连接并行拉取分块。"""

    def __init__(self, client: TelegramClient, dc_id: Optional[int] = None):
        self.client = client
        self.dc_id = dc_id or client.session.dc_id
        self.pool: Optional[DownloadPool] = None
        candidate = _current_pool.get()
        if candidate is not None and candidate.client is client:
            self.pool = candidate
        if dc_id and client.session.dc_id != dc_id:
            self.auth_key = self.pool.auth_key(self.dc_id) if self.pool else None
        else:
            self.auth_key = client.session.auth_key
        self.senders: Optional[List[DownloadSender]] = None

    async def _cleanup(self, reusable: bool = False) -> None:
        senders, self.senders = self.senders, None
        if not senders:
            return
        if reusable and self.pool is not None:
            await asyncio.gather(
                *(self.pool.release(self.dc_id, sender.sender) for sender in senders),
                return_exceptions=True,
            )
            return
        await asyncio.gather(
            *(sender.disconnect() for sender in senders),
            return_exceptions=True,
        )

    async def _create_sender(self) -> MTProtoSender:
        dc = await self.client._get_dc(self.dc_id)
        sender = MTProtoSender(self.auth_key, loggers=self.client._log)
        try:
            await sender.connect(
                self.client._connection(
                    dc.ip_address,
                    dc.port,
                    dc.id,
                    loggers=self.client._log,
                    proxy=self.client._proxy,
                    local_addr=self.client._local_addr,
                )
            )
            if not self.auth_key:
                # 文件位于其他 DC：导出当前登录授权并导入到目标 DC
                auth = await self.client(ExportAuthorizationRequest(self.dc_id))
                self.client._init_request.query = ImportAuthorizationRequest(
                    id=auth.id, bytes=auth.bytes
                )
                request = InvokeWithLayerRequest(LAYER, self.client._init_request)
                await sender.send(request)
                self.auth_key = sender.auth_key
                if self.pool is not None:
                    self.pool.remember_auth_key(self.dc_id, self.auth_key)
            return sender
        except BaseException:
            try:
                await sender.disconnect()
            except Exception:  # noqa: BLE001
                pass
            raise

    async def _create_download_sender(
        self, file, index: int, part_size: int, stride: int, count: int
    ) -> DownloadSender:
        sender = None
        if self.pool is not None:
            sender = await self.pool.borrow(self.dc_id)
        if sender is None:
            sender = await self._create_sender()
        return DownloadSender(
            self.client,
            sender,
            file,
            index * part_size,
            part_size,
            stride,
            count,
        )

    async def _init_download(
        self, connections: int, file, part_count: int, part_size: int
    ) -> None:
        minimum, remainder = divmod(part_count, connections)
        counts: List[int] = []
        for _ in range(connections):
            if remainder > 0:
                remainder -= 1
                counts.append(minimum + 1)
            else:
                counts.append(minimum)

        stride = connections * part_size
        senders: List[DownloadSender] = []
        self.senders = senders
        reused = 0
        if self.pool is not None:
            for index in range(connections):
                sender = await self.pool.borrow(self.dc_id)
                if sender is None:
                    break
                senders.append(
                    DownloadSender(
                        self.client,
                        sender,
                        file,
                        index * part_size,
                        part_size,
                        stride,
                        counts[index],
                    )
                )
            reused = len(senders)
            if senders and not self.auth_key:
                self.auth_key = getattr(senders[0].sender, "auth_key", None) or self.auth_key
                self.pool.remember_auth_key(self.dc_id, self.auth_key)

        missing = list(range(reused, connections))
        if not missing:
            log.info(
                "并行下载连接: DC %s，%s 条（复用 %s，新建 0）",
                self.dc_id,
                connections,
                reused,
            )
            return

        # 第一条新建连接串行建立（跨 DC 时由它导出授权），其余连接并发建立
        first_index = missing[0]
        try:
            first = await self._create_download_sender(
                file, first_index, part_size, stride, counts[first_index]
            )
        except BaseException:
            await self._cleanup(reusable=False)
            raise
        senders.append(first)

        rest = missing[1:]
        if rest:
            results = await asyncio.gather(
                *[
                    self._create_download_sender(
                        file, i, part_size, stride, counts[i]
                    )
                    for i in rest
                ],
                return_exceptions=True,
            )
            errors = [r for r in results if isinstance(r, BaseException)]
            senders.extend(r for r in results if isinstance(r, DownloadSender))
            if errors:
                await self._cleanup(reusable=False)
                raise errors[0]
        log.info(
            "并行下载连接: DC %s，%s 条（复用 %s，新建 %s）",
            self.dc_id,
            connections,
            reused,
            connections - reused,
        )

    async def download(
        self,
        file,
        file_size: int,
        part_size_kb: float = DEFAULT_PART_SIZE_KB,
        connection_count: int = DEFAULT_CONNECTIONS,
    ):
        """按顺序产出文件分块，同时保持多条连接并发请求。"""
        part_size = int(part_size_kb * 1024)
        if part_size <= 0:
            raise ValueError("part_size_kb must be positive")
        part_count = math.ceil(file_size / part_size)
        if part_count <= 0:
            return

        connections = max(1, min(int(connection_count), part_count, MAX_CONNECTIONS))
        await self._init_download(connections, file, part_count, part_size)
        reusable = False
        try:
            part = 0
            while part < part_count:
                remaining_parts = part_count - part
                active = min(len(self.senders), remaining_parts)
                tasks = [
                    asyncio.ensure_future(self.senders[i].next())
                    for i in range(active)
                ]
                try:
                    for i, task in enumerate(tasks):
                        data = await task
                        if not data:
                            for other in tasks[i + 1 :]:
                                if not other.done():
                                    other.cancel()
                            if tasks[i + 1 :]:
                                await asyncio.gather(
                                    *tasks[i + 1 :], return_exceptions=True
                                )
                            reusable = True
                            return
                        yield data
                        part += 1
                except BaseException:
                    for other in tasks:
                        if not other.done():
                            other.cancel()
                    await asyncio.gather(*tasks, return_exceptions=True)
                    raise
            reusable = True
        finally:
            await self._cleanup(reusable=reusable)


async def parallel_download_file(
    client: TelegramClient,
    location,
    out,
    *,
    file_size: Optional[int] = None,
    progress_callback=None,
    dc_id: Optional[int] = None,
    part_size_kb: float = DEFAULT_PART_SIZE_KB,
    connection_count: int = DEFAULT_CONNECTIONS,
    max_migrate_retries: int = 3,
):
    """把 location 指向的文件并行下载写入 out。"""
    if file_size is None:
        if hasattr(location, "size"):
            file_size = location.size
        else:
            raise TypeError("file_size must be specified for this location type")

    retries = 0
    while True:
        downloader = ParallelDownloader(client, dc_id)
        try:
            async for chunk in downloader.download(
                location,
                file_size,
                part_size_kb=part_size_kb,
                connection_count=connection_count,
            ):
                out.write(chunk)
                if progress_callback:
                    result = progress_callback(out.tell(), file_size)
                    if inspect.isawaitable(result):
                        await result
            return out
        except FileMigrateError as exc:
            await downloader._cleanup()
            log.info(
                "文件实际位于 DC %s，切换数据中心重试 (%s/%s)...",
                exc.new_dc,
                retries + 1,
                max_migrate_retries,
            )
            if retries >= max_migrate_retries:
                raise
            retries += 1
            dc_id = exc.new_dc
            if callable(getattr(out, "seek", None)):
                out.seek(0)
                if callable(getattr(out, "truncate", None)):
                    out.truncate()
        except BaseException:
            await downloader._cleanup()
            raise


async def _patched_download_file(
    self: TelegramClient,
    input_location,
    file=None,
    *,
    part_size_kb=None,
    file_size=None,
    progress_callback=None,
    dc_id=None,
    key=None,
    iv=None,
    msg_data=None,
    cdn_redirect=None,
):
    original = _original_download_file
    fallback_kwargs = dict(
        part_size_kb=part_size_kb,
        file_size=file_size,
        progress_callback=progress_callback,
        dc_id=dc_id,
        key=key,
        iv=iv,
        msg_data=msg_data,
        cdn_redirect=cdn_redirect,
    )

    # 未启用并行 / 加密文件 / CDN / 大小未知时，回退到 Telethon 原生下载
    if (
        _default_connection_count < 2
        or key
        or iv
        or cdn_redirect
        or file_size is None
    ):
        return await original(self, input_location, file, **fallback_kwargs)

    try:
        resolved_dc, location = utils.get_input_location(input_location)
    except Exception:  # noqa: BLE001
        return await original(self, input_location, file, **fallback_kwargs)
    if dc_id is None:
        dc_id = resolved_dc or _download_dc_hint.get()

    if isinstance(file, pathlib.Path):
        file = str(file.absolute())

    in_memory = file is None or file is bytes
    if in_memory:
        stream = io.BytesIO()
    elif isinstance(file, str):
        helpers.ensure_parent_dir_exists(file)
        stream = open(file, "wb")
    else:
        stream = file

    part_size = min(float(part_size_kb or DEFAULT_PART_SIZE_KB), DEFAULT_PART_SIZE_KB)
    if part_size <= 0:
        part_size = DEFAULT_PART_SIZE_KB

    try:
        try:
            await parallel_download_file(
                self,
                location,
                stream,
                file_size=file_size,
                progress_callback=progress_callback,
                dc_id=dc_id,
                part_size_kb=part_size,
                connection_count=_default_connection_count,
            )
        except _CdnRedirectError:
            log.info("文件需要 CDN 重定向，回退到 Telethon 原生下载")
            if callable(getattr(stream, "seek", None)):
                stream.seek(0)
                if callable(getattr(stream, "truncate", None)):
                    stream.truncate()
            await original(
                self,
                location,
                stream,
                part_size_kb=part_size_kb,
                file_size=file_size,
                progress_callback=progress_callback,
                dc_id=dc_id,
                key=key,
                iv=iv,
                msg_data=msg_data,
                cdn_redirect=cdn_redirect,
            )

        if callable(getattr(stream, "flush", None)):
            stream.flush()
        if in_memory:
            return stream.getvalue()
    finally:
        if isinstance(file, str) or in_memory:
            stream.close()


def set_connection_count(count) -> None:
    """设置每个文件的并行连接数；0/1 表示禁用并行，使用 Telethon 原生下载。"""
    global _default_connection_count
    try:
        value = int(count)
    except (TypeError, ValueError):
        return
    if value < 2:
        _default_connection_count = 0
    else:
        _default_connection_count = min(value, MAX_CONNECTIONS)


def install_fast_download() -> None:
    """安装 monkey-patch（幂等）。"""
    global _original_download_file
    if getattr(TelegramClient, "_tgmsg_fast_download_installed", False):
        return
    _original_download_file = TelegramClient._download_file
    TelegramClient._download_file = _patched_download_file
    TelegramClient._tgmsg_fast_download_installed = True


install_fast_download()
