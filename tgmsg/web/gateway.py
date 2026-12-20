"""Web 后端与 Telegram 之间的网关：配置、登录、聊天/消息查询与下载。"""

from __future__ import annotations

import asyncio
import errno
import inspect
import logging
import re
import sqlite3
import tempfile
import time
from collections import OrderedDict
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import urlparse

import yaml
from telethon import errors, types

from ..chats import filter_chats, normalize_chat_type, paginate_chats, fetch_chats
from ..config import (
    Config,
    ConfigError,
    apply_env,
    load_config,
    parse_proxy,
    validate_config,
)
from ..downloader import download_target
from ..fast_download import set_connection_count
from ..links import (
    ChatRef,
    LinkParseError,
    MessageTarget,
    parse_chat_ref,
    parse_target,
)
from ..metadata import QualityNotFoundError
from ..telegram import create_client, fetch_album, resolve_chat
from .media import (
    BoundedByteCache,
    download_message_thumbnail,
    entity_cache_key,
    profile_photo_id,
    sniff_image_mime,
    thumbnail_meta,
)
from .serializers import (
    serialize_chat_entry,
    serialize_chat_info,
    serialize_message_summary,
    serialize_user,
)
from .settings import WebSettings

log = logging.getLogger("tgmsg.web.gateway")

_PHONE_RE = re.compile(r"^\+\d{6,15}$")
_PLACEHOLDER_HASH = "your_api_hash_here"


class GatewayError(RuntimeError):
    """调用 Telegram 或本地配置失败。"""


class NotConfiguredError(GatewayError):
    """尚未填写 API 凭证。"""


class NotAuthorizedError(GatewayError):
    """尚未登录 Telegram 账号。"""


_NETWORK_ERRNOS = {
    errno.ENETUNREACH,
    errno.EHOSTUNREACH,
    errno.ECONNREFUSED,
    errno.ECONNRESET,
    errno.ETIMEDOUT,
    errno.ENETDOWN,
    errno.ENETRESET,
    errno.ECONNABORTED,
    errno.EPIPE,
}

_STALE_FILE_REF_ERRORS = (
    errors.FileReferenceExpiredError,
    errors.FileReferenceEmptyError,
    errors.FileReferenceInvalidError,
    errors.FilerefUpgradeNeededError,
)

# 相册（媒体组）最多 10 条消息；页尾落在相册中间时按小批次向前补全。
_ALBUM_FETCH_BATCH = 10
# Telegram 消息 ID / offset_id 在 MTProto 中是 int32
_MAX_TELEGRAM_MESSAGE_ID = 2**31 - 1


def is_connection_error(exc: BaseException) -> bool:
    """仅把真正的网络/连接错误归类为连接失败，避免误伤本地文件错误。"""
    if isinstance(exc, (ConnectionError, TimeoutError, asyncio.TimeoutError)):
        return True
    if isinstance(exc, OSError) and getattr(exc, "errno", None) in _NETWORK_ERRNOS:
        return True
    text = str(exc)
    return (
        "Connection to Telegram failed" in text
        or "connecting failed" in text
        or "Cannot send requests while disconnected" in text
    )


def is_session_locked_error(exc: BaseException) -> bool:
    """判断异常链中是否包含 SQLite 数据库被锁定的错误。"""
    seen = set()
    current: Optional[BaseException] = exc
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        if isinstance(current, sqlite3.OperationalError):
            text = str(current).lower()
            if "locked" in text or "busy" in text:
                return True
        current = current.__cause__ or current.__context__
    return False


def session_locked_message() -> str:
    return (
        "本地会话数据库被占用（database is locked）。"
        "请确认没有其他 tg-msg-downloader / tgmsg-web 实例正在使用同一 session 文件，"
        "关闭其他实例后重试；如果仍然失败，请重启应用。"
    )


def friendly_connection_error(exc: BaseException) -> str:
    if is_session_locked_error(exc):
        return session_locked_message()
    if is_connection_error(exc):
        detail = str(exc).strip() or exc.__class__.__name__
        return (
            f"连接 Telegram 失败：{detail}。请检查网络连接，并在「设置」中配置可用的代理"
            "（例如 socks5://127.0.0.1:7897）。Telethon 不会自动使用系统代理。"
        )
    return str(exc) or exc.__class__.__name__


_DATE_INPUT_RE = re.compile(
    r"^(\d{4})-(\d{1,2})-(\d{1,2})"
    r"(?:[ T](\d{1,2}):(\d{2})(?::(\d{2})(?:\.(\d{1,6}))?)?)?"
    r"\s*(Z|[+-]\d{2}:?\d{2})?$",
    re.IGNORECASE,
)


def parse_jump_date(value: str) -> datetime:
    """解析用户输入的跳转日期/时间，返回带时区的 UTC datetime。"""
    raw = (value or "").strip()
    if not raw:
        raise ValueError("日期不能为空")
    # 只规范化日期前缀里的 / 和 . 分隔符，保留时间部分的小数秒
    date_prefix = re.match(r"^(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})(.*)$", raw)
    normalized = (
        f"{date_prefix.group(1)}-{date_prefix.group(2)}-{date_prefix.group(3)}"
        f"{date_prefix.group(4)}"
        if date_prefix
        else raw
    )
    match = _DATE_INPUT_RE.match(normalized)
    if not match:
        raise ValueError("日期格式无效，请使用如 2026-01-01 或 2026-01-01 12:30")
    try:
        year = int(match.group(1))
        month = int(match.group(2))
        day = int(match.group(3))
        hour = int(match.group(4) or 0)
        minute = int(match.group(5) or 0)
        second = int(match.group(6) or 0)
        fraction = match.group(7) or ""
        microsecond = int((fraction + "000000")[:6]) if fraction else 0
        tz_text = match.group(8)
        if tz_text:
            if tz_text.upper() == "Z":
                tzinfo = timezone.utc
            else:
                sign = 1 if tz_text[0] == "+" else -1
                digits = tz_text[1:].replace(":", "")
                tz_hours = int(digits[:2])
                tz_minutes = int(digits[2:4]) if len(digits) >= 4 else 0
                if tz_minutes > 59:
                    raise ValueError("时区分钟无效")
                tzinfo = timezone(
                    sign * timedelta(hours=tz_hours, minutes=tz_minutes)
                )
            parsed = datetime(
                year, month, day, hour, minute, second, microsecond, tzinfo=tzinfo
            )
        else:
            # 不带时区的输入按本机时区解释（WebUI 在同一台机器上运行）
            parsed = datetime(
                year, month, day, hour, minute, second, microsecond
            ).astimezone()
        return parsed.astimezone(timezone.utc)
    except (ValueError, OverflowError, OSError) as exc:
        raise ValueError(
            "日期格式无效，请使用如 2026-01-01 或 2026-01-01 12:30"
        ) from exc


def mask_proxy_url(proxy: str) -> str:
    """把代理 URL 里的认证信息替换为 ***，用于返回给前端展示。"""
    raw = (proxy or "").strip()
    if not raw:
        return ""
    try:
        parsed = urlparse(raw)
        if parsed.username is None and parsed.password is None:
            return raw
        host = parsed.hostname or ""
        if ":" in host and not host.startswith("["):
            host = f"[{host}]"
        port = f":{parsed.port}" if parsed.port else ""
        return f"{parsed.scheme}://***@{host}{port}"
    except ValueError:
        return "***"


def _auth_error_message(exc: BaseException) -> str:
    if isinstance(exc, errors.FloodWaitError):
        seconds = getattr(exc, "seconds", None)
        return (
            f"请求过于频繁，请在 {seconds} 秒后重试"
            if seconds
            else "请求过于频繁，请稍后重试"
        )
    if isinstance(exc, errors.PhoneNumberInvalidError):
        return "手机号格式无效，请使用国际格式，例如 +8613800138000"
    if isinstance(exc, errors.PhoneNumberBannedError):
        return "该手机号已被 Telegram 封禁"
    if isinstance(exc, errors.PhoneCodeInvalidError):
        return "验证码不正确，请检查后重试"
    if isinstance(exc, errors.PhoneCodeExpiredError):
        return "验证码已过期，请重新发送"
    if isinstance(exc, errors.PhoneCodeEmptyError):
        return "请输入验证码"
    if isinstance(exc, errors.PasswordHashInvalidError):
        return "两步验证密码不正确"
    if isinstance(exc, errors.SessionPasswordNeededError):
        return "该账号开启了两步验证，请输入密码"
    if is_session_locked_error(exc):
        return session_locked_message()
    if is_connection_error(exc):
        return friendly_connection_error(exc)
    return str(exc) or exc.__class__.__name__


class TelegramGateway:
    """封装 Web 版所需的 Telegram 会话与业务操作。"""

    def __init__(
        self,
        settings: WebSettings,
        *,
        client_factory: Callable[[Config], Any] = create_client,
        download_fn: Callable[..., Any] = download_target,
        connect_timeout: float = 25.0,
    ):
        self.settings = settings
        self._client_factory = client_factory
        self._download_fn = download_fn
        self.connect_timeout = connect_timeout

        self.client = None
        self._client_lock = asyncio.Lock()
        self._config_lock = asyncio.Lock()
        self._auth: Dict[str, Any] = {}
        self._user: Optional[Dict[str, Any]] = None
        self._connection_error: Optional[str] = None
        self._config_error: Optional[str] = None
        self._logged_out = False
        self._chats = None
        self._chat_map = {}

        # 头像与缩略图是惰性拉取的：仅在页面真正显示图片时才请求 Telegram。
        self._media_semaphore = asyncio.Semaphore(6)
        self._avatar_cache = BoundedByteCache(
            max_entries=256, max_bytes=12 * 1024 * 1024
        )
        self._thumb_cache = BoundedByteCache(
            max_entries=512, max_bytes=32 * 1024 * 1024
        )
        self._message_cache: "OrderedDict[Tuple[str, int], Any]" = OrderedDict()
        self._message_cache_limit = 600
        self._entity_cache: "OrderedDict[str, Any]" = OrderedDict()
        self._entity_cache_limit = 256
        self._thumb_misses: "OrderedDict[Tuple[str, int, Optional[int]], float]" = (
            OrderedDict()
        )
        self._thumb_miss_limit = 512
        self._thumb_miss_ttl = 300.0

        self._config = self._load_effective_config()

    # ------------------------------------------------------------------ 配置

    def _load_effective_config(self) -> Config:
        self._config_error = None
        try:
            if self.settings.config_path.is_file():
                return load_config(str(self.settings.config_path))
            return apply_env(Config())
        except (ConfigError, ValueError, TypeError) as exc:
            self._config_error = str(exc)
            log.warning("读取配置失败，将使用默认配置: %s", exc)
            return Config()

    def runtime_config(self) -> Config:
        """返回把 session / output_dir 解析为绝对路径后的配置副本。"""
        config = replace(self._config)
        session = Path(config.session).expanduser()
        if not session.is_absolute():
            session = self.settings.data_dir / session
        config.session = str(session)

        output = Path(config.output_dir).expanduser()
        if not output.is_absolute():
            output = self.settings.data_dir / output
        config.output_dir = str(output)
        return config

    def _session_file(self) -> Path:
        session = Path(self.runtime_config().session)
        if not str(session).endswith(".session"):
            session = Path(str(session) + ".session")
        return session

    def _connection_signature(self, config: Config) -> tuple:
        session = Path(config.session).expanduser()
        if not session.is_absolute():
            session = self.settings.data_dir / session
        return (
            config.api_id,
            config.api_hash,
            str(session),
            config.proxy.strip(),
            config.connections,
        )

    def _config_ready(self) -> tuple[bool, Optional[str]]:
        if self._config_error:
            return False, self._config_error
        try:
            validate_config(self._config)
        except ConfigError as exc:
            return False, str(exc)
        return True, None

    def public_config(self) -> Dict[str, Any]:
        config = self._config
        runtime = self.runtime_config()
        api_hash = config.api_hash or ""
        masked = ""
        if api_hash:
            masked = "••••••••" + (api_hash[-4:] if len(api_hash) > 4 else "")
        proxy = (config.proxy or "").strip()
        try:
            parsed_proxy = urlparse(proxy) if proxy else None
            proxy_has_auth = bool(
                parsed_proxy
                and (parsed_proxy.username is not None or parsed_proxy.password is not None)
            )
        except ValueError:
            proxy_has_auth = False
        return {
            "api_id": config.api_id,
            "api_hash_set": bool(api_hash and api_hash != _PLACEHOLDER_HASH),
            "api_hash_masked": masked,
            "session": config.session,
            "session_path": str(self._session_file()),
            "output_dir": config.output_dir,
            "output_dir_resolved": str(Path(runtime.output_dir).resolve()),
            "comments_limit": config.comments_limit,
            "proxy_masked": mask_proxy_url(proxy),
            "proxy_set": bool(proxy),
            "proxy_has_auth": proxy_has_auth,
            "proxy_enabled": bool(proxy),
            "connections": config.connections,
            "data_dir": str(self.settings.data_dir),
            "config_path": str(self.settings.config_path),
            "config_file_exists": self.settings.config_path.is_file(),
        }

    def _read_raw_yaml(self) -> Dict[str, Any]:
        if not self.settings.config_path.is_file():
            return {}
        try:
            data = yaml.safe_load(
                self.settings.config_path.read_text(encoding="utf-8")
            )
        except (OSError, yaml.YAMLError):
            return {}
        return dict(data) if isinstance(data, dict) else {}

    async def update_config(self, changes: Dict[str, Any]) -> Dict[str, Any]:
        async with self._config_lock:
            return await self._update_config_locked(changes)

    async def _update_config_locked(self, changes: Dict[str, Any]) -> Dict[str, Any]:
        old_config = self._config
        config = replace(old_config)
        old_signature = self._connection_signature(old_config)
        old_auth_signature = (
            old_config.api_id,
            old_config.api_hash,
            old_signature[2],
        )
        file_updates: Dict[str, Any] = {}

        if changes.get("api_id") is not None:
            try:
                api_id = int(changes["api_id"])
            except (TypeError, ValueError) as exc:
                raise ValueError("API ID 必须是正整数") from exc
            if api_id <= 0:
                raise ValueError("API ID 必须是正整数")
            config.api_id = api_id
            file_updates["api_id"] = api_id

        api_hash = changes.get("api_hash")
        if api_hash is not None:
            cleaned_hash = str(api_hash).strip()
            if cleaned_hash:
                if cleaned_hash == _PLACEHOLDER_HASH:
                    raise ValueError("请输入真实的 API Hash，而不是模板占位符")
                config.api_hash = cleaned_hash
                file_updates["api_hash"] = cleaned_hash

        if changes.get("proxy") is not None:
            proxy = str(changes["proxy"]).strip()
            parse_proxy(proxy)  # 校验格式，错误信息由 ConfigError 提供（已脱敏）
            config.proxy = proxy
            file_updates["proxy"] = proxy

        if changes.get("output_dir") is not None:
            output_dir = str(changes["output_dir"]).strip()
            if not output_dir:
                raise ValueError("输出目录不能为空")
            config.output_dir = output_dir
            file_updates["output_dir"] = output_dir

        if changes.get("session") is not None:
            session = str(changes["session"]).strip()
            if not session:
                raise ValueError("session 名称不能为空")
            if (
                session in (".", "..")
                or session.startswith("~")
                or any(ch in session for ch in ("/", "\\", ":", "\x00"))
                or any(ord(ch) < 32 for ch in session)
                or ".." in Path(session).parts
            ):
                raise ValueError(
                    "session 请填写数据目录内的简单名称（如 tgmsg），不能包含路径分隔符、~ 或盘符"
                )
            data_root = self.settings.data_dir.resolve()
            candidate = (data_root / session).resolve()
            if candidate.parent != data_root or candidate == data_root:
                raise ValueError("session 必须位于数据目录内，请使用简单名称（如 tgmsg）")
            config.session = session
            file_updates["session"] = session

        if changes.get("connections") is not None:
            try:
                connections = int(changes["connections"])
            except (TypeError, ValueError) as exc:
                raise ValueError("并行连接数必须是整数") from exc
            if not (0 <= connections <= 20):
                raise ValueError("并行连接数取值范围为 0-20（0 表示单连接）")
            config.connections = connections
            file_updates["connections"] = connections

        if changes.get("comments_limit") is not None:
            try:
                comments_limit = int(changes["comments_limit"])
            except (TypeError, ValueError) as exc:
                raise ValueError("评论上限必须是整数") from exc
            if comments_limit < 0:
                raise ValueError("评论上限不能为负数（0 表示不限制）")
            config.comments_limit = comments_limit
            file_updates["comments_limit"] = comments_limit

        # 只把用户显式修改的字段写回文件，避免把环境变量中的凭证落盘
        raw = self._read_raw_yaml()
        raw.update(file_updates)
        try:
            text = yaml.safe_dump(raw, allow_unicode=True, sort_keys=False)
        except yaml.YAMLError as exc:
            raise ConfigError(f"无法写入配置文件: {exc}") from exc

        temp_path: Optional[Path] = None
        try:
            self.settings.config_path.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(
                "w",
                encoding="utf-8",
                dir=str(self.settings.config_path.parent),
                prefix=self.settings.config_path.name + ".",
                suffix=".tmp",
                delete=False,
            ) as handle:
                temp_path = Path(handle.name)
                handle.write(text)
            temp_path.replace(self.settings.config_path)
        except OSError as exc:
            if temp_path is not None:
                try:
                    temp_path.unlink(missing_ok=True)
                except OSError:
                    pass
            raise ConfigError(f"写入配置文件失败: {exc}") from exc

        self._config_error = None
        self._config = self._load_effective_config()
        self._logged_out = False
        new_signature = self._connection_signature(self._config)
        new_auth_signature = (
            self._config.api_id,
            self._config.api_hash,
            new_signature[2],
        )
        preserve_auth = old_auth_signature == new_auth_signature
        if new_signature != old_signature:
            await self._reset_client(
                delete_session=False, clear_auth=not preserve_auth
            )
            if not preserve_auth:
                self._chats = None
                self._chat_map = {}
        return self.public_config()

    # ------------------------------------------------------------------ 连接

    @staticmethod
    async def _disconnect_client_safely(client, timeout: float = 5.0) -> None:
        """断开旧客户端，确保 Telethon 会 close SQLiteSession 释放文件锁。"""
        if client is None:
            return
        try:
            disconnect_coro = getattr(client, "_disconnect_coro", None)
            if callable(disconnect_coro):
                # Telethon 的 disconnect() 会返回 asyncio.shield(task)，wait_for 超时
                # 无法取消内部任务；直接对可取消的内部协程做超时，避免它在我们
                # 兜底关闭 session 之后继续运行并重新惰性打开 SQLite 连接。
                await asyncio.wait_for(disconnect_coro(), timeout=timeout)
            else:
                result = client.disconnect()
                if inspect.isawaitable(result):
                    await asyncio.wait_for(result, timeout=timeout)
        except Exception as exc:  # noqa: BLE001
            log.warning("断开 Telegram 客户端失败: %s", exc)
            # 兜底：确认 disconnect 协程已结束/取消后，直接关闭底层 SQLite 连接
            session = getattr(client, "session", None)
            close = getattr(session, "close", None)
            if callable(close):
                try:
                    close()
                except Exception:  # noqa: BLE001
                    conn = getattr(session, "_conn", None)
                    if conn is not None:
                        try:
                            conn.close()
                        except Exception:  # noqa: BLE001
                            pass

    async def _run_with_session_retry(self, operation: Callable[[], Any]):
        """SQLite 会话被锁定时清理旧连接并自动重试一次。"""
        try:
            return await operation()
        except Exception as exc:  # noqa: BLE001
            if not is_session_locked_error(exc):
                raise
            log.warning(
                "检测到本地会话数据库被占用（database is locked），"
                "释放旧连接后重试一次"
            )
            # 保留登录流程中的 pending 状态（phone_code_hash / needs_password）
            await self._reset_client(clear_auth=False)
            try:
                return await operation()
            except Exception as retry_exc:  # noqa: BLE001
                if is_session_locked_error(retry_exc):
                    raise GatewayError(session_locked_message()) from retry_exc
                raise

    async def _ensure_client(self):
        async with self._client_lock:
            ready, error = self._config_ready()
            if not ready:
                raise NotConfiguredError(
                    error
                    or "尚未配置 Telegram API 凭证，请先在「设置」中填写 API ID 和 API Hash。"
                )

            existing = self.client
            if existing is not None:
                try:
                    connected = existing.is_connected()
                except Exception as exc:  # noqa: BLE001
                    log.warning("检查 Telegram 连接状态失败，将重建连接: %s", exc)
                    connected = False
                if connected:
                    return existing
                # Telethon 自动重连失败时只断开网络层，不会 close SQLiteSession；
                # 直接丢弃旧 client 会让 SQLite 文件锁残留在进程内，导致新 client
                # 打开同一个 session 文件时报 database is locked。
                self.client = None
                self._user = None
                self._clear_media_caches()
                await self._disconnect_client_safely(existing)

            config = self.runtime_config()
            set_connection_count(config.connections)
            try:
                Path(config.session).parent.mkdir(parents=True, exist_ok=True)
                client = self._client_factory(config)
            except Exception as exc:  # noqa: BLE001
                if is_session_locked_error(exc):
                    self._connection_error = session_locked_message()
                    raise GatewayError(session_locked_message()) from exc
                raise GatewayError(f"创建 Telegram 客户端失败: {exc}") from exc

            try:
                await asyncio.wait_for(client.connect(), timeout=self.connect_timeout)
            except Exception as exc:  # noqa: BLE001
                await self._disconnect_client_safely(client)
                message = friendly_connection_error(exc)
                self._connection_error = message
                raise GatewayError(message) from exc

            self.client = client
            self._user = None
            self._connection_error = None
            log.info("已连接 Telegram")
            return client

    async def _connected(self, require_auth: bool = True):
        async def attempt():
            client = await self._ensure_client()
            if not require_auth:
                return client
            try:
                authorized = await client.is_user_authorized()
            except Exception as exc:  # noqa: BLE001
                if is_session_locked_error(exc):
                    raise
                await self._reset_client()
                raise GatewayError(friendly_connection_error(exc)) from exc
            if not authorized:
                self._user = None
                raise NotAuthorizedError("尚未登录 Telegram，请先完成手机号登录。")
            if self._user is None:
                try:
                    me = await client.get_me()
                except Exception as exc:  # noqa: BLE001
                    if is_session_locked_error(exc):
                        raise
                    raise GatewayError(friendly_connection_error(exc)) from exc
                self._user = serialize_user(me)
            return client

        return await self._run_with_session_retry(attempt)

    async def _reset_client(
        self, delete_session: bool = False, *, clear_auth: bool = True
    ) -> None:
        async with self._client_lock:
            client = self.client
            self.client = None
            self._user = None
            if clear_auth:
                self._auth = {}
            # 缓存的 Message 持有旧 client 引用，且 file_reference 可能过期，重置连接时一律清空
            self._clear_media_caches()
            if client is not None:
                await self._disconnect_client_safely(client)
        if delete_session:
            base = str(self._session_file())
            for suffix in ("", "-journal", "-wal", "-shm"):
                path = Path(base + suffix)
                try:
                    if path.exists():
                        path.unlink()
                except OSError as exc:
                    log.warning("删除 session 文件失败 %s: %s", path, exc)

    async def close(self) -> None:
        client = self.client
        self.client = None
        if client is not None:
            await self._disconnect_client_safely(client)

    # ------------------------------------------------------------------ 状态

    def _local_status(self) -> Dict[str, Any]:
        ready, error = self._config_ready()
        result: Dict[str, Any] = {
            "configured": ready,
            "config_error": error,
            "authorized": False,
            "password_required": False,
            "pending_phone": None,
            "user": None,
            "connection_error": None,
            "config": self.public_config(),
        }
        if self._auth.get("phone"):
            result["pending_phone"] = self._auth.get("phone")
        if self._auth.get("needs_password"):
            result["password_required"] = True
        return result

    async def status(self) -> Dict[str, Any]:
        result = self._local_status()
        ready = result["configured"]
        if not ready:
            return result
        # 刚退出登录时不立即重连/重建 session 文件，等待用户发起登录
        if self.client is None and self._logged_out:
            return result

        async def attempt() -> bool:
            client = await self._ensure_client()
            if await client.is_user_authorized():
                if self._user is None:
                    me = await client.get_me()
                    self._user = serialize_user(me)
                return True
            self._user = None
            return False

        try:
            authorized = await self._run_with_session_retry(attempt)
            result["authorized"] = authorized
            if authorized:
                result["user"] = self._user
        except GatewayError as exc:
            result["connection_error"] = str(exc)
        except Exception as exc:  # noqa: BLE001
            result["connection_error"] = friendly_connection_error(exc)
        return result

    # ------------------------------------------------------------------ 登录

    @staticmethod
    def _normalize_phone(phone: str) -> str:
        cleaned = re.sub(r"[\s\-()]", "", str(phone or ""))
        if not _PHONE_RE.match(cleaned):
            raise ValueError("手机号格式无效，请使用国际格式，例如 +8613800138000")
        return cleaned

    async def _authorized_payload(self, client) -> Dict[str, Any]:
        me = await client.get_me()
        self._user = serialize_user(me)
        self._auth = {}
        self._connection_error = None
        self._logged_out = False
        self._clear_media_caches()
        self._chats = None
        self._chat_map = {}
        return {"authorized": True, "password_required": False, "user": self._user}

    async def send_code(self, phone: str) -> Dict[str, Any]:
        cleaned = self._normalize_phone(phone)
        self._logged_out = False

        async def attempt():
            client = await self._ensure_client()
            try:
                if await client.is_user_authorized():
                    return await self._authorized_payload(client)
                return await client.send_code_request(cleaned)
            except GatewayError:
                raise
            except Exception as exc:  # noqa: BLE001
                if is_session_locked_error(exc):
                    raise
                raise ValueError(_auth_error_message(exc)) from exc

        sent = await self._run_with_session_retry(attempt)
        if isinstance(sent, dict):
            # 已登录时直接返回授权结果
            return sent

        phone_code_hash = getattr(sent, "phone_code_hash", None)
        if not phone_code_hash:
            raise GatewayError("Telegram 未返回验证码请求标识，请重试")
        self._auth = {
            "phone": cleaned,
            "phone_code_hash": phone_code_hash,
            "needs_password": False,
        }
        return {
            "sent": True,
            "authorized": False,
            "phone": cleaned,
            "timeout": getattr(sent, "timeout", None),
        }

    async def verify_code(self, code: str) -> Dict[str, Any]:
        pending = self._auth
        if not pending.get("phone_code_hash") or not pending.get("phone"):
            raise ValueError("请先发送验证码")
        code = str(code or "").strip()
        if not code:
            raise ValueError("请输入验证码")

        async def attempt():
            client = await self._ensure_client()
            try:
                if await client.is_user_authorized():
                    return await self._authorized_payload(client)
                await client.sign_in(
                    phone=pending["phone"],
                    code=code,
                    phone_code_hash=pending["phone_code_hash"],
                )
            except errors.SessionPasswordNeededError:
                pending["needs_password"] = True
                pending["phone_code_hash"] = None
                return {"authorized": False, "password_required": True, "user": None}
            except Exception as exc:  # noqa: BLE001
                if is_session_locked_error(exc):
                    raise
                raise ValueError(_auth_error_message(exc)) from exc

            return await self._authorized_payload(client)

        return await self._run_with_session_retry(attempt)

    async def verify_password(self, password: str) -> Dict[str, Any]:
        if not self._auth.get("needs_password"):
            raise ValueError("当前无需输入两步验证密码")
        if not password:
            raise ValueError("请输入两步验证密码")

        async def attempt():
            client = await self._ensure_client()
            try:
                if await client.is_user_authorized():
                    return await self._authorized_payload(client)
                await client.sign_in(password=password)
            except Exception as exc:  # noqa: BLE001
                if is_session_locked_error(exc):
                    raise
                raise ValueError(_auth_error_message(exc)) from exc
            return await self._authorized_payload(client)

        return await self._run_with_session_retry(attempt)

    async def logout(self) -> Dict[str, Any]:
        remote_logout = True
        async with self._client_lock:
            client = self.client
            self.client = None
            self._user = None
            self._auth = {}
            self._chats = None
            self._chat_map = {}
            self._clear_media_caches()
            if client is not None:
                try:
                    await asyncio.wait_for(client.log_out(), timeout=8)
                except Exception as exc:  # noqa: BLE001
                    remote_logout = False
                    log.warning("Telegram 远端注销失败，仅清理本地会话: %s", exc)
                await self._disconnect_client_safely(client)
        base = str(self._session_file())
        for suffix in ("", "-journal", "-wal", "-shm"):
            path = Path(base + suffix)
            try:
                if path.exists():
                    path.unlink()
            except OSError as exc:
                log.warning("删除 session 文件失败 %s: %s", path, exc)
        self._logged_out = True
        self._connection_error = None
        result = self._local_status()
        result["remote_logout"] = remote_logout
        return result

    # ------------------------------------------------------------------ 聊天与消息

    def _clear_media_caches(self) -> None:
        self._avatar_cache.clear()
        self._thumb_cache.clear()
        self._message_cache.clear()
        self._entity_cache.clear()
        self._thumb_misses.clear()

    def _remember_entity(self, entity, fallback: str = "") -> None:
        key = entity_cache_key(entity, fallback)
        if not key:
            return
        self._entity_cache[key] = entity
        self._entity_cache.move_to_end(key)
        while len(self._entity_cache) > self._entity_cache_limit:
            self._entity_cache.popitem(last=False)

    def _cached_entity(self, key: str):
        entity = self._entity_cache.get(key)
        if entity is not None:
            self._entity_cache.move_to_end(key)
        return entity

    def _is_thumb_miss(self, key: Tuple[str, int, Optional[int]]) -> bool:
        timestamp = self._thumb_misses.get(key)
        if timestamp is None:
            return False
        if time.monotonic() - timestamp >= self._thumb_miss_ttl:
            self._thumb_misses.pop(key, None)
            return False
        self._thumb_misses.move_to_end(key)
        return True

    def _remember_thumb_miss(self, key: Tuple[str, int, Optional[int]]) -> None:
        self._thumb_misses[key] = time.monotonic()
        self._thumb_misses.move_to_end(key)
        while len(self._thumb_misses) > self._thumb_miss_limit:
            self._thumb_misses.popitem(last=False)

    def _remember_message(self, chat_key: str, message) -> None:
        message_id = getattr(message, "id", None)
        if not isinstance(message_id, int):
            return
        key = (chat_key, message_id)
        self._message_cache[key] = message
        self._message_cache.move_to_end(key)
        while len(self._message_cache) > self._message_cache_limit:
            self._message_cache.popitem(last=False)

    def _cached_message(self, chat_key: str, message_id: int):
        key = (chat_key, message_id)
        message = self._message_cache.get(key)
        if message is not None:
            self._message_cache.move_to_end(key)
        return message

    async def _resolve_media_entity(self, client, chat_id: str):
        chat_ref = parse_chat_ref(str(chat_id))
        is_int_ref = isinstance(chat_ref, int)
        if is_int_ref:
            cached = self._cached_entity(str(chat_ref))
            if cached is not None:
                return cached
            entry = self._chat_map.get(chat_ref)
            if entry is not None:
                self._remember_entity(entry.entity, chat_id)
                return entry.entity

        # 解析实体同样受并发上限约束，避免直接打开聊天页时并发发起大量 get_entity 请求
        async with self._media_semaphore:
            if is_int_ref:
                cached = self._cached_entity(str(chat_ref))
                if cached is not None:
                    return cached
                entry = self._chat_map.get(chat_ref)
                if entry is not None:
                    self._remember_entity(entry.entity, chat_id)
                    return entry.entity
            try:
                entity = await resolve_chat(client, chat_ref)
            except ValueError:
                raise
            except Exception as exc:  # noqa: BLE001
                if is_session_locked_error(exc):
                    await self._reset_client()
                    raise GatewayError(session_locked_message()) from exc
                if is_connection_error(exc):
                    await self._reset_client()
                    raise GatewayError(friendly_connection_error(exc)) from exc
                raise GatewayError(f"获取聊天失败: {exc}") from exc
            self._remember_entity(entity, chat_id)
            return entity

    async def list_chats(
        self,
        *,
        keyword: str = "",
        chat_type: Optional[str] = None,
        page: int = 1,
        page_size: int = 20,
        include_archived: bool = True,
        refresh: bool = False,
    ) -> Dict[str, Any]:
        normalized_type = normalize_chat_type(chat_type) if chat_type else None
        if page_size <= 0:
            raise ValueError("page_size 必须大于 0")
        if page < 1:
            raise ValueError("page 必须大于等于 1")

        client = await self._connected()
        if self._chats is None or refresh:
            try:
                entries = await fetch_chats(client, include_archived=True)
            except Exception as exc:  # noqa: BLE001
                if is_session_locked_error(exc):
                    await self._reset_client()
                    raise GatewayError(session_locked_message()) from exc
                if is_connection_error(exc):
                    await self._reset_client()
                    raise GatewayError(friendly_connection_error(exc)) from exc
                raise GatewayError(f"读取聊天列表失败: {exc}") from exc
            self._chats = entries
            self._chat_map = {entry.id: entry for entry in entries}

        all_entries = self._chats
        entries = (
            all_entries
            if include_archived
            else [entry for entry in all_entries if not entry.archived]
        )
        keyword_filtered = filter_chats(entries, keyword=keyword or "", chat_type=None)
        type_counts: Dict[str, int] = {}
        for entry in keyword_filtered:
            type_counts[entry.chat_type] = type_counts.get(entry.chat_type, 0) + 1
        filtered = (
            [entry for entry in keyword_filtered if entry.chat_type == normalized_type]
            if normalized_type
            else keyword_filtered
        )
        chat_page = paginate_chats(filtered, page, page_size)
        return {
            "items": [serialize_chat_entry(entry) for entry in chat_page.items],
            "page": chat_page.page,
            "pages": chat_page.pages,
            "total": chat_page.total,
            "page_size": chat_page.page_size,
            "all_total": len(all_entries),
            "keyword_total": len(keyword_filtered),
            "archived_count": sum(1 for entry in all_entries if entry.archived),
            "type_counts": type_counts,
            "keyword": keyword or "",
            "chat_type": normalized_type,
            "include_archived": include_archived,
        }

    async def _resolve_chat_entity(self, client, chat_id: str):
        chat_ref: ChatRef = parse_chat_ref(str(chat_id))
        entity = self._cached_entity(str(chat_ref)) if isinstance(chat_ref, int) else None
        if entity is None:
            entry = self._chat_map.get(chat_ref) if isinstance(chat_ref, int) else None
            if entry is not None:
                entity = entry.entity
            else:
                try:
                    entity = await resolve_chat(client, chat_ref)
                except ValueError as exc:
                    raise ValueError(str(exc)) from exc
                except Exception as exc:  # noqa: BLE001
                    if is_session_locked_error(exc):
                        await self._reset_client()
                        raise GatewayError(session_locked_message()) from exc
                    if is_connection_error(exc):
                        await self._reset_client()
                        raise GatewayError(friendly_connection_error(exc)) from exc
                    raise GatewayError(f"获取聊天失败: {exc}") from exc
        self._remember_entity(entity, chat_id)
        return entity, chat_ref

    async def _fetch_history(
        self, client, entity, *, limit: int, offset_id: int = 0
    ) -> List[Any]:
        """向更早方向抓取消息（返回 ID 降序，即最新在前）。"""
        try:
            fetched = await client.get_messages(
                entity, limit=limit, offset_id=offset_id
            )
        except Exception as exc:  # noqa: BLE001
            if is_session_locked_error(exc):
                await self._reset_client()
                raise GatewayError(session_locked_message()) from exc
            if is_connection_error(exc):
                await self._reset_client()
                raise GatewayError(friendly_connection_error(exc)) from exc
            raise GatewayError(f"读取消息失败: {exc}") from exc
        messages = [
            msg
            for msg in (fetched or [])
            if msg is not None and not isinstance(msg, types.MessageEmpty)
        ]
        messages.sort(key=lambda msg: msg.id, reverse=True)
        return messages

    async def _fetch_history_forward(
        self, client, entity, *, after_id: int = 0, limit: int
    ) -> List[Any]:
        """抓取比 after_id 更新、距离最近的 limit 条消息（返回 ID 升序）。

        Telethon 的 reverse=True + offset_id 语义为：只返回 ID 严格大于
        after_id 的消息，从旧到新排列；after_id=0 时返回最早的消息。
        """
        try:
            fetched = await client.get_messages(
                entity, limit=limit, offset_id=after_id, reverse=True
            )
        except TypeError:
            # 兼容只支持简单 offset_id 的旧测试替身/自定义 client
            all_messages = []
            cursor = 0
            while True:
                chunk = await client.get_messages(entity, limit=100, offset_id=cursor)
                chunk = [
                    msg
                    for msg in (chunk or [])
                    if msg is not None and not isinstance(msg, types.MessageEmpty)
                ]
                if not chunk:
                    break
                all_messages.extend(chunk)
                if len(chunk) < 100:
                    break
                cursor = all_messages[-1].id
            candidates = sorted(
                (m for m in all_messages if m.id > after_id),
                key=lambda m: m.id,
            )
            return candidates[:limit]
        except Exception as exc:  # noqa: BLE001
            if is_session_locked_error(exc):
                await self._reset_client()
                raise GatewayError(session_locked_message()) from exc
            if is_connection_error(exc):
                await self._reset_client()
                raise GatewayError(friendly_connection_error(exc)) from exc
            raise GatewayError(f"读取消息失败: {exc}") from exc
        messages = [
            msg
            for msg in (fetched or [])
            if msg is not None and not isinstance(msg, types.MessageEmpty)
        ]
        messages.sort(key=lambda msg: msg.id)
        return messages

    async def _fetch_before_date(self, client, entity, target_date) -> Optional[Any]:
        """返回严格早于 target_date 的最新一条消息（没有则返回 None）。"""
        try:
            fetched = await client.get_messages(
                entity, limit=1, offset_date=target_date
            )
        except Exception as exc:  # noqa: BLE001
            if is_session_locked_error(exc):
                await self._reset_client()
                raise GatewayError(session_locked_message()) from exc
            if is_connection_error(exc):
                await self._reset_client()
                raise GatewayError(friendly_connection_error(exc)) from exc
            raise GatewayError(f"读取消息失败: {exc}") from exc
        if isinstance(fetched, (list, tuple)):
            messages = [
                msg
                for msg in fetched
                if msg is not None and not isinstance(msg, types.MessageEmpty)
            ]
            return messages[0] if messages else None
        if fetched is None or isinstance(fetched, types.MessageEmpty):
            return None
        return fetched

    async def _fetch_older_window(
        self, client, entity, *, offset_id: int, limit: int
    ) -> Tuple[List[Any], bool]:
        """向更早方向抓取一页，保持相册完整，返回 (messages, has_older)。"""
        batch = await self._fetch_history(
            client, entity, limit=limit + 1, offset_id=offset_id
        )
        items = batch[:limit]
        pending = batch[limit:]
        no_more = len(batch) < limit + 1

        # Telegram 相册（媒体组）的消息共享 grouped_id，且消息 ID 连续。
        # 如果页尾落在相册中间，继续向更早的消息补全同一组，避免把相册拆开。
        if items:
            boundary_group = getattr(items[-1], "grouped_id", None)
            if boundary_group is not None:
                while True:
                    while (
                        pending
                        and getattr(pending[0], "grouped_id", None)
                        == boundary_group
                    ):
                        items.append(pending.pop(0))
                    if pending or no_more:
                        break
                    cursor = items[-1].id
                    extra = await self._fetch_history(
                        client,
                        entity,
                        limit=_ALBUM_FETCH_BATCH,
                        offset_id=cursor,
                    )
                    if not extra:
                        no_more = True
                        break
                    pending = extra
                    if len(extra) < _ALBUM_FETCH_BATCH:
                        no_more = True

        has_more = bool(pending) or not no_more
        return items, has_more

    async def _fetch_newer_window(
        self, client, entity, *, after_id: int, limit: int
    ) -> Tuple[List[Any], bool]:
        """向更新方向抓取距离 after_id 最近的一页，保持相册完整。

        返回 (messages, has_newer)，messages 按 ID 降序（最新在前）。
        """
        raw = await self._fetch_history_forward(
            client, entity, after_id=after_id, limit=limit + 1
        )
        if not raw:
            return [], False
        included = raw[:limit]
        pending = raw[limit:]
        no_more = len(raw) < limit + 1

        # 若本页更新一侧的边缘落在相册中间，继续向更新方向补全整组
        if included:
            boundary_group = getattr(included[-1], "grouped_id", None)
            if boundary_group is not None:
                while True:
                    while (
                        pending
                        and getattr(pending[0], "grouped_id", None)
                        == boundary_group
                    ):
                        included.append(pending.pop(0))
                    if pending or no_more:
                        break
                    extra = await self._fetch_history_forward(
                        client,
                        entity,
                        after_id=included[-1].id,
                        limit=_ALBUM_FETCH_BATCH,
                    )
                    if not extra:
                        no_more = True
                        break
                    pending = extra
                    if len(extra) < _ALBUM_FETCH_BATCH:
                        no_more = True

        has_more = bool(pending) or not no_more
        return list(reversed(included)), has_more

    async def list_messages(
        self, chat_id: str, *, offset_id: int = 0, limit: int = 20
    ) -> Dict[str, Any]:
        if limit <= 0 or limit > 100:
            raise ValueError("limit 取值范围为 1-100")
        if offset_id < 0:
            raise ValueError("offset_id 不能为负数")
        if offset_id > _MAX_TELEGRAM_MESSAGE_ID:
            raise ValueError("offset_id 超出 Telegram 消息 ID 范围")

        client = await self._connected()
        entity, _ = await self._resolve_chat_entity(client, chat_id)
        items, has_more = await self._fetch_older_window(
            client, entity, offset_id=offset_id, limit=limit
        )
        next_offset_id = items[-1].id if (items and has_more) else None
        chat_key = entity_cache_key(entity, chat_id)
        for msg in items:
            self._remember_message(chat_key, msg)
        return {
            "chat": serialize_chat_info(entity),
            "items": [serialize_message_summary(msg, entity) for msg in items],
            "has_more": has_more,
            "next_offset_id": next_offset_id,
            "offset_id": offset_id,
            "limit": limit,
        }

    async def list_messages_newer(
        self, chat_id: str, *, after_id: int, limit: int = 20
    ) -> Dict[str, Any]:
        if limit <= 0 or limit > 100:
            raise ValueError("limit 取值范围为 1-100")
        if after_id < 0:
            raise ValueError("after_id 不能为负数")
        if after_id > _MAX_TELEGRAM_MESSAGE_ID:
            raise ValueError("after_id 超出 Telegram 消息 ID 范围")

        client = await self._connected()
        entity, _ = await self._resolve_chat_entity(client, chat_id)
        items, has_newer = await self._fetch_newer_window(
            client, entity, after_id=after_id, limit=limit
        )
        chat_key = entity_cache_key(entity, chat_id)
        for msg in items:
            self._remember_message(chat_key, msg)
        return {
            "chat": serialize_chat_info(entity),
            "items": [serialize_message_summary(msg, entity) for msg in items],
            "has_newer": has_newer,
            "newest_id": items[0].id if items else after_id,
            "after_id": after_id,
            "limit": limit,
        }

    async def resolve_message_link(self, target: str) -> Dict[str, Any]:
        """解析消息链接或 chat:id，返回聊天信息与目标消息 ID。"""
        parsed = parse_target(str(target or "").strip())
        client = await self._connected()
        entity, _ = await self._resolve_chat_entity(client, str(parsed.chat))
        return {
            "chat": serialize_chat_info(entity),
            "message_id": parsed.message_id,
            "topic_id": parsed.topic_id,
        }

    async def get_messages_around(
        self,
        chat_id: str,
        *,
        message_id: Optional[int] = None,
        date: Optional[str] = None,
        limit: int = 20,
    ) -> Dict[str, Any]:
        """抓取指定消息 ID 或日期附近的消息窗口（含更早与更新两侧）。"""
        if limit <= 0 or limit > 100:
            raise ValueError("limit 取值范围为 1-100")
        if message_id is None and not (date or "").strip():
            raise ValueError("请提供 message_id 或 date 之一")
        if message_id is not None and (date or "").strip():
            raise ValueError("message_id 与 date 只能提供一个")
        if message_id is not None and message_id <= 0:
            raise ValueError("消息 ID 必须是正整数")

        target_date = None
        if date is not None and str(date).strip():
            target_date = parse_jump_date(str(date))

        client = await self._connected()
        entity, _ = await self._resolve_chat_entity(client, chat_id)
        chat_key = entity_cache_key(entity, chat_id)

        anchor = None
        anchor_found = False
        anchor_source = "empty"
        if message_id is not None:
            if message_id <= _MAX_TELEGRAM_MESSAGE_ID:
                anchor = await self._fetch_message(
                    client, entity, chat_key, message_id
                )
            if anchor is not None:
                anchor_found = True
                anchor_source = "message"
            elif message_id > _MAX_TELEGRAM_MESSAGE_ID:
                # 超出 Telegram int32 消息 ID 范围的输入不可能存在，直接定位到最新消息
                latest, _ = await self._fetch_older_window(
                    client, entity, offset_id=0, limit=1
                )
                if latest:
                    anchor = latest[0]
                    anchor_source = "nearby"
            else:
                # 目标 ID 可能已删除：定位到 ID 之前最近的一条；如果比最早消息还早则取最早一条
                nearby_offset = min(message_id + 1, _MAX_TELEGRAM_MESSAGE_ID)
                nearby, _ = await self._fetch_older_window(
                    client, entity, offset_id=nearby_offset, limit=1
                )
                if nearby:
                    anchor = nearby[0]
                    anchor_source = "nearby"
                else:
                    earliest = await self._fetch_history_forward(
                        client, entity, after_id=0, limit=1
                    )
                    if earliest:
                        anchor = earliest[0]
                        anchor_source = "nearby"
        else:
            # 日期跳转：找到该日期之后的第一条消息；若日期晚于全部消息则取最新一条
            before = await self._fetch_before_date(client, entity, target_date)
            if before is not None:
                after_list = await self._fetch_history_forward(
                    client, entity, after_id=before.id, limit=1
                )
                anchor = after_list[0] if after_list else before
            else:
                earliest = await self._fetch_history_forward(
                    client, entity, after_id=0, limit=1
                )
                anchor = earliest[0] if earliest else None
            if anchor is not None:
                anchor_found = True
                anchor_source = "date"

        if anchor is None:
            return {
                "chat": serialize_chat_info(entity),
                "items": [],
                "anchor_id": None,
                "anchor_found": False,
                "anchor_source": "empty",
                "requested_message_id": message_id,
                "requested_date": date,
                "has_newer": False,
                "has_older": False,
                "newest_id": None,
                "oldest_id": None,
                "limit": limit,
            }

        anchor_messages = [anchor]
        if getattr(anchor, "grouped_id", None):
            anchor_messages = await fetch_album(client, entity, anchor)
            valid = [
                msg
                for msg in anchor_messages
                if msg is not None and not isinstance(msg, types.MessageEmpty)
            ]
            if valid:
                anchor_messages = valid
        anchor_block = sorted(anchor_messages, key=lambda msg: msg.id, reverse=True)
        anchor_min_id = anchor_block[-1].id
        anchor_max_id = anchor_block[0].id

        newer_desc, has_newer = await self._fetch_newer_window(
            client, entity, after_id=anchor_max_id, limit=limit
        )
        older_desc, has_older = await self._fetch_older_window(
            client, entity, offset_id=anchor_min_id, limit=limit
        )

        combined = newer_desc + anchor_block + older_desc
        seen = set()
        items = []
        for msg in combined:
            if msg.id in seen:
                continue
            seen.add(msg.id)
            items.append(msg)

        for msg in items:
            self._remember_message(chat_key, msg)
        return {
            "chat": serialize_chat_info(entity),
            "items": [serialize_message_summary(msg, entity) for msg in items],
            "anchor_id": anchor.id,
            "anchor_found": anchor_found,
            "anchor_source": anchor_source,
            "requested_message_id": message_id,
            "requested_date": date,
            "has_newer": has_newer,
            "has_older": has_older,
            "newest_id": items[0].id if items else anchor.id,
            "oldest_id": items[-1].id if items else anchor.id,
            "limit": limit,
        }

    async def _fetch_message(
        self, client, entity, chat_key: str, message_id: int
    ):
        try:
            fetched = await client.get_messages(entity, ids=message_id)
        except Exception as exc:  # noqa: BLE001
            if is_session_locked_error(exc):
                await self._reset_client()
                raise GatewayError(session_locked_message()) from exc
            if is_connection_error(exc):
                await self._reset_client()
                raise GatewayError(friendly_connection_error(exc)) from exc
            raise GatewayError(f"读取消息失败: {exc}") from exc
        if isinstance(fetched, (list, tuple)):
            message = fetched[0] if fetched else None
        else:
            message = fetched
        if message is None or isinstance(message, types.MessageEmpty):
            return None
        self._remember_message(chat_key, message)
        return message

    async def get_chat_avatar(
        self, chat_id: str
    ) -> Optional[Tuple[bytes, str]]:
        """返回聊天的头像图片字节与 MIME；没有头像或无法识别时返回 None。"""
        client = await self._connected()
        entity = await self._resolve_media_entity(client, chat_id)
        photo_id = profile_photo_id(entity)
        if photo_id is None:
            return None
        key = (entity_cache_key(entity, chat_id), photo_id)
        cached = self._avatar_cache.get(key)
        if cached is not None:
            return cached
        async with self._media_semaphore:
            cached = self._avatar_cache.get(key)
            if cached is not None:
                return cached
            try:
                data = await client.download_profile_photo(
                    entity, file=bytes, download_big=False
                )
            except Exception as exc:  # noqa: BLE001
                if is_session_locked_error(exc):
                    await self._reset_client()
                    raise self._media_exception(exc) from exc
                if is_connection_error(exc):
                    await self._reset_client()
                    raise self._media_exception(exc) from exc
                if isinstance(exc, errors.FloodWaitError):
                    raise self._media_exception(exc) from exc
                log.warning("下载聊天头像失败 %s: %s", chat_id, exc)
                return None
            if not data:
                return None
            payload = bytes(data)
            mime = sniff_image_mime(payload)
            if not mime:
                return None
            self._avatar_cache.put(key, payload, mime)
            return payload, mime

    @staticmethod
    def _media_exception(exc: Exception) -> GatewayError:
        if is_session_locked_error(exc):
            return GatewayError(session_locked_message())
        if is_connection_error(exc):
            return GatewayError(friendly_connection_error(exc))
        if isinstance(exc, errors.FloodWaitError):
            seconds = getattr(exc, "seconds", None)
            detail = (
                f"请求过于频繁，请在 {seconds} 秒后重试"
                if seconds
                else "请求过于频繁，请稍后重试"
            )
            return GatewayError(detail)
        return GatewayError(str(exc) or exc.__class__.__name__)

    async def get_message_thumbnail(
        self, chat_id: str, message_id: int
    ) -> Optional[Tuple[bytes, str]]:
        """返回消息的缩略图图片字节与 MIME；没有缩略图时返回 None。"""
        if message_id <= 0:
            return None
        client = await self._connected()
        entity = await self._resolve_media_entity(client, chat_id)
        chat_key = entity_cache_key(entity, chat_id)

        message = self._cached_message(chat_key, message_id)
        from_cache = message is not None
        if message is None:
            async with self._media_semaphore:
                message = self._cached_message(chat_key, message_id)
                from_cache = message is not None
                if message is None:
                    message = await self._fetch_message(
                        client, entity, chat_key, message_id
                    )
                    if message is None:
                        return None

        has_thumbnail, version = thumbnail_meta(message)
        if not has_thumbnail:
            return None
        key = (chat_key, message_id, version)
        cached = self._thumb_cache.get(key)
        if cached is not None:
            return cached
        if self._is_thumb_miss(key):
            return None

        async with self._media_semaphore:
            cached = self._thumb_cache.get(key)
            if cached is not None:
                return cached
            if self._is_thumb_miss(key):
                return None
            try:
                data = await download_message_thumbnail(client, message)
            except Exception as exc:  # noqa: BLE001
                if is_session_locked_error(exc):
                    await self._reset_client()
                    raise self._media_exception(exc) from exc
                if is_connection_error(exc):
                    await self._reset_client()
                    raise self._media_exception(exc) from exc
                if isinstance(exc, errors.FloodWaitError):
                    raise self._media_exception(exc) from exc
                if not (
                    from_cache and isinstance(exc, _STALE_FILE_REF_ERRORS)
                ):
                    log.warning(
                        "下载消息缩略图失败 %s/%s: %s",
                        chat_id,
                        message_id,
                        exc,
                    )
                    self._remember_thumb_miss(key)
                    return None
                # 仅当缓存 Message 的 file_reference 过期时，重新拉取消息再试一次
                fresh = await self._fetch_message(
                    client, entity, chat_key, message_id
                )
                if fresh is None:
                    return None
                message = fresh
                has_thumbnail, version = thumbnail_meta(message)
                if not has_thumbnail:
                    self._remember_thumb_miss(
                        (chat_key, message_id, version)
                    )
                    return None
                key = (chat_key, message_id, version)
                cached = self._thumb_cache.get(key)
                if cached is not None:
                    return cached
                if self._is_thumb_miss(key):
                    return None
                try:
                    data = await download_message_thumbnail(client, message)
                except Exception as exc2:  # noqa: BLE001
                    if is_session_locked_error(exc2):
                        await self._reset_client()
                        raise self._media_exception(exc2) from exc2
                    if is_connection_error(exc2):
                        await self._reset_client()
                        raise self._media_exception(exc2) from exc2
                    if isinstance(exc2, errors.FloodWaitError):
                        raise self._media_exception(exc2) from exc2
                    log.warning(
                        "下载消息缩略图失败 %s/%s: %s",
                        chat_id,
                        message_id,
                        exc2,
                    )
                    self._remember_thumb_miss(key)
                    return None

            if not data:
                self._remember_thumb_miss(key)
                return None
            mime = sniff_image_mime(data)
            if not mime:
                self._remember_thumb_miss(key)
                return None
            self._thumb_cache.put(key, data, mime)
            return data, mime

    async def download_message(
        self,
        target: MessageTarget,
        output_dir: Any,
        *,
        album: bool = True,
        comments: bool = False,
        comments_limit: Optional[int] = 100,
        no_media: bool = False,
        quality: Optional[str] = None,
        progress_callback: Optional[Callable[[Dict[str, Any]], None]] = None,
    ) -> Dict[str, Any]:
        client = await self._connected()
        entity = None
        if isinstance(target.chat, int):
            entry = self._chat_map.get(target.chat)
            if entry is not None:
                entity = entry.entity
        if entity is None:
            try:
                entity = await resolve_chat(client, target.chat)
            except Exception as exc:  # noqa: BLE001
                if is_session_locked_error(exc):
                    await self._reset_client()
                    raise GatewayError(session_locked_message()) from exc
                if is_connection_error(exc):
                    await self._reset_client()
                    raise GatewayError(friendly_connection_error(exc)) from exc
                raise GatewayError(str(exc)) from exc
        self._remember_entity(entity, str(target.chat))

        try:
            return await self._download_fn(
                client,
                target,
                output_dir,
                entity=entity,
                album=album,
                comments=comments,
                comments_limit=comments_limit,
                no_media=no_media,
                quiet=True,
                quality=quality,
                progress_callback=progress_callback,
            )
        except QualityNotFoundError:
            raise
        except Exception as exc:  # noqa: BLE001
            if is_session_locked_error(exc):
                await self._reset_client()
                raise GatewayError(session_locked_message()) from exc
            if is_connection_error(exc):
                raise GatewayError(friendly_connection_error(exc)) from exc
            raise
