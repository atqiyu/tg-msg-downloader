import asyncio
import json
import os
import sqlite3
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import yaml
from telethon import errors
from telethon.tl import types

from tgmsg.config import ConfigError, parse_proxy
from tgmsg.links import MessageTarget
from tgmsg.web.gateway import (
    GatewayError,
    NotConfiguredError,
    TelegramGateway,
    parse_jump_date,
)
from tgmsg.web.settings import WebSettings

DT = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
JPEG = b"\xff\xd8\xff\xe0" + b"0" * 64
THUMB_JPEG = b"\xff\xd8\xff\xe1" + b"1" * 64


class FakeAuthClient:
    def __init__(self, config, *, authorized=False, connect_error=None):
        self.config = config
        self.authorized = authorized
        self.connected = False
        self.connect_error = connect_error
        self.phone_code_hash = "hash-123"
        self.last_code = None
        self.folders = {}
        self.messages = []
        self.logged_out = False
        self.connect_calls = 0
        self.disconnect_calls = 0
        self.avatar_bytes = JPEG
        self.thumb_bytes = THUMB_JPEG
        self.profile_photo_calls = []
        self.download_file_calls = []
        self.download_file_failures = 0
        self.get_messages_calls = 0
        self.get_entity_calls = 0
        self.session_locked_methods = {}

    def _maybe_lock(self, method: str) -> None:
        remaining = self.session_locked_methods.get(method, 0)
        if remaining > 0:
            self.session_locked_methods[method] = remaining - 1
            raise sqlite3.OperationalError("database is locked")

    async def connect(self):
        self.connect_calls += 1
        self._maybe_lock("connect")
        if self.connect_error:
            raise self.connect_error
        self.connected = True

    def is_connected(self):
        return self.connected

    async def disconnect(self):
        self.disconnect_calls += 1
        self.connected = False

    async def is_user_authorized(self):
        self._maybe_lock("is_user_authorized")
        return self.authorized

    async def get_me(self):
        self._maybe_lock("get_me")
        return SimpleNamespace(
            id=777,
            first_name="Test",
            last_name="User",
            username="tester",
            phone="8613800138000",
        )

    async def send_code_request(self, phone):
        self._maybe_lock("send_code_request")
        self.last_phone = phone
        return SimpleNamespace(phone_code_hash=self.phone_code_hash, timeout=60)

    async def sign_in(self, phone=None, code=None, phone_code_hash=None, password=None):
        self._maybe_lock("sign_in")
        if code is not None:
            if code == "NEED2FA":
                raise errors.SessionPasswordNeededError(request=None)
            if code != "12345":
                raise errors.PhoneCodeInvalidError(request=None)
            self.authorized = True
            return SimpleNamespace()
        if password is not None:
            if password != "secret":
                raise errors.PasswordHashInvalidError(request=None)
            self.authorized = True
            return SimpleNamespace()
        raise AssertionError("sign_in called without code or password")

    async def log_out(self):
        self.logged_out = True
        self.authorized = False
        self.connected = False
        return True

    async def iter_dialogs(self, folder=0):
        for dialog in self.folders.get(folder, []):
            yield dialog

    async def get_entity(self, ref):
        self.get_entity_calls += 1
        return types.Channel(
            id=1234567890,
            title="Test Chat",
            photo=types.ChatPhotoEmpty(),
            date=DT,
            access_hash=99,
            username="technews",
            broadcast=True,
        )

    async def get_messages(
        self,
        entity,
        limit=None,
        offset_id=0,
        ids=None,
        offset_date=None,
        reverse=False,
    ):
        self.get_messages_calls += 1
        self._maybe_lock("get_messages")
        if ids is not None:
            by_id = {m.id: m for m in self.messages}
            if isinstance(ids, (list, tuple, range)):
                return [by_id.get(i) for i in ids]
            return by_id.get(ids)
        if offset_date is not None:
            candidates = sorted(
                (m for m in self.messages if m.date < offset_date),
                key=lambda m: m.id,
                reverse=True,
            )
            return candidates[:limit] if limit is not None else candidates
        ordered = sorted(self.messages, key=lambda m: m.id)
        if reverse:
            candidates = [
                m for m in ordered if m.id > offset_id
            ] if offset_id else list(ordered)
            return candidates[:limit] if limit is not None else candidates
        if offset_id:
            ordered = [m for m in ordered if m.id < offset_id]
        ordered.sort(key=lambda m: m.id, reverse=True)
        if limit is not None:
            ordered = ordered[:limit]
        return ordered

    async def download_profile_photo(self, entity, file=None, *, download_big=True):
        self.profile_photo_calls.append((entity, file, download_big))
        if self.avatar_bytes is None:
            return None
        if file is bytes:
            return self.avatar_bytes
        return file

    async def download_file(self, input_location, file=None, **kwargs):
        self.download_file_calls.append((input_location, file, kwargs))
        if self.download_file_failures > 0:
            self.download_file_failures -= 1
            raise errors.FileReferenceExpiredError(request=None)
        if self.thumb_bytes is None:
            return None
        if file is bytes:
            return self.thumb_bytes
        return file


def make_settings(tmp, config=None):
    settings = WebSettings(
        data_dir=Path(tmp),
        config_path=Path(tmp) / "config.yaml",
        open_browser=False,
    )
    if config is not None:
        settings.data_dir.mkdir(parents=True, exist_ok=True)
        settings.config_path.write_text(
            yaml.safe_dump(config, allow_unicode=True), encoding="utf-8"
        )
    return settings


def make_dialog(entity, archived=False, unread=0):
    return SimpleNamespace(
        entity=entity, id=entity.id, archived=archived, unread_count=unread, date=DT
    )


def make_message(message_id, text, media=None, grouped_id=None):
    return SimpleNamespace(
        id=message_id,
        date=DT,
        media=media,
        raw_text=text,
        message=text,
        text=text,
        sender=None,
        post_author="Channel Author",
        views=message_id * 10,
        forwards=None,
        replies=None,
        grouped_id=grouped_id,
        reply_to_msg_id=None,
    )


class GatewayConfigTests(unittest.IsolatedAsyncioTestCase):
    async def test_update_config_writes_yaml_and_masks_hash(self):
        with tempfile.TemporaryDirectory() as tmp:
            gateway = TelegramGateway(make_settings(tmp), client_factory=FakeAuthClient)
            self.assertFalse((await gateway.status())["configured"])

            public = await gateway.update_config(
                {
                    "api_id": 123456,
                    "api_hash": "abcdef1234567890abcdef1234567890",
                    "proxy": "socks5://127.0.0.1:7897",
                    "connections": 6,
                    "comments_limit": 50,
                    "output_dir": "downloads",
                }
            )
            self.assertTrue(public["api_hash_set"])
            self.assertEqual(public["api_hash_masked"], "••••••••7890")
            self.assertNotIn("abcdef1234567890abcdef1234567890", json.dumps(public))
            self.assertEqual(public["connections"], 6)
            self.assertEqual(public["output_dir_resolved"], str((Path(tmp) / "downloads").resolve()))
            self.assertEqual(
                public["session_path"], str((Path(tmp) / "tgmsg").resolve()) + ".session"
            )

            saved = yaml.safe_load((Path(tmp) / "config.yaml").read_text(encoding="utf-8"))
            self.assertEqual(saved["api_id"], 123456)
            self.assertEqual(saved["api_hash"], "abcdef1234567890abcdef1234567890")
            self.assertEqual(saved["proxy"], "socks5://127.0.0.1:7897")
            self.assertEqual(public["proxy_masked"], "socks5://127.0.0.1:7897")
            self.assertFalse(public["proxy_has_auth"])
            self.assertNotIn("proxy", public)

            # 留空 api_hash 时保留原来的值
            public = await gateway.update_config({"api_hash": "", "connections": 4})
            self.assertTrue(public["api_hash_set"])
            saved = yaml.safe_load((Path(tmp) / "config.yaml").read_text(encoding="utf-8"))
            self.assertEqual(saved["api_hash"], "abcdef1234567890abcdef1234567890")
            self.assertEqual(saved["connections"], 4)

            # 新 hash 覆盖旧值，且至少 4 个字符才显示掩码
            public = await gateway.update_config({"api_hash": "newhash9876"})
            self.assertEqual(public["api_hash_masked"], "••••••••9876")

    async def test_update_config_validation(self):
        with tempfile.TemporaryDirectory() as tmp:
            gateway = TelegramGateway(make_settings(tmp), client_factory=FakeAuthClient)
            bad_payloads = [
                {"api_id": 0},
                {"api_id": "abc"},
                {"api_hash": "your_api_hash_here"},
                {"proxy": "ftp://127.0.0.1:21"},
                {"proxy": "127.0.0.1:7897"},
                {"connections": 21},
                {"connections": -1},
                {"comments_limit": -5},
                {"output_dir": "   "},
                {"session": "../evil"},
                {"session": ""},
                {"session": "~"},
                {"session": "~/evil"},
                {"session": "D:evil"},
                {"session": "sub/tgmsg"},
                {"session": ".."},
            ]
            for payload in bad_payloads:
                with self.subTest(payload=payload):
                    with self.assertRaises((ValueError, ConfigError)):
                        await gateway.update_config(payload)
            # 配置失败时不应留下半成品文件
            self.assertFalse((Path(tmp) / "config.yaml").exists())

    async def test_proxy_credentials_are_masked_and_redacted(self):
        with tempfile.TemporaryDirectory() as tmp:
            gateway = TelegramGateway(make_settings(tmp), client_factory=FakeAuthClient)
            public = await gateway.update_config(
                {
                    "api_id": 1,
                    "api_hash": "hash-123456",
                    "proxy": "socks5://user:secretpass@127.0.0.1:7897",
                }
            )
            self.assertEqual(public["proxy_masked"], "socks5://***@127.0.0.1:7897")
            self.assertTrue(public["proxy_has_auth"])
            self.assertTrue(public["proxy_set"])
            self.assertNotIn("secretpass", json.dumps(public))
            self.assertNotIn("proxy", public)
            # 保存到文件里的仍是完整代理地址
            saved = yaml.safe_load((Path(tmp) / "config.yaml").read_text(encoding="utf-8"))
            self.assertEqual(saved["proxy"], "socks5://user:secretpass@127.0.0.1:7897")

            with self.assertRaises(ConfigError) as ctx:
                parse_proxy("socks5://user:secretpass@127.0.0.1:notaport")
            self.assertNotIn("secretpass", str(ctx.exception))

            # 清除代理
            public = await gateway.update_config({"proxy": ""})
            self.assertEqual(public["proxy_masked"], "")
            self.assertFalse(public["proxy_enabled"])
            saved = yaml.safe_load((Path(tmp) / "config.yaml").read_text(encoding="utf-8"))
            self.assertEqual(saved["proxy"], "")

    async def test_invalid_env_does_not_crash_gateway(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.dict(os.environ, {"TG_API_ID": "not-an-int"}, clear=False):
                gateway = TelegramGateway(make_settings(tmp), client_factory=FakeAuthClient)
                status = await gateway.status()
            self.assertFalse(status["configured"])
            self.assertIn("TG_API_ID", status["config_error"])
            self.assertIn("整数", status["config_error"])

    async def test_env_only_credentials_are_not_written_to_config_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = {
                "TG_API_ID": "123456",
                "TG_API_HASH": "envsecret1234567890",
            }
            with mock.patch.dict(os.environ, env, clear=False):
                gateway = TelegramGateway(make_settings(tmp), client_factory=FakeAuthClient)
                public = await gateway.update_config(
                    {"proxy": "socks5://127.0.0.1:7897"}
                )
                self.assertTrue(public["api_hash_set"])
                saved = yaml.safe_load(
                    (Path(tmp) / "config.yaml").read_text(encoding="utf-8")
                )
                self.assertNotIn("api_hash", saved)
                self.assertNotIn("api_id", saved)
                self.assertEqual(saved["proxy"], "socks5://127.0.0.1:7897")

    async def test_proxy_change_preserves_pending_login(self):
        with tempfile.TemporaryDirectory() as tmp:
            created = []

            def factory(cfg):
                client = FakeAuthClient(cfg)
                created.append(client)
                return client

            gateway = TelegramGateway(make_settings(tmp), client_factory=factory)
            await gateway.update_config({"api_id": 123, "api_hash": "hash-abcdef"})
            await gateway.send_code("+8613800138000")
            await gateway.update_config({"proxy": "socks5://127.0.0.1:7898"})

            status = await gateway.status()
            self.assertEqual(status["pending_phone"], "+8613800138000")
            self.assertGreaterEqual(len(created), 2)

            result = await gateway.verify_code("NEED2FA")
            self.assertTrue(result["password_required"])
            result = await gateway.verify_password("secret")
            self.assertTrue(result["authorized"])

    async def test_status_connection_error_is_friendly(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings = make_settings(
                tmp,
                {"api_id": 1, "api_hash": "hash1234567890", "proxy": ""},
            )
            gateway = TelegramGateway(
                settings,
                client_factory=lambda cfg: FakeAuthClient(
                    cfg, connect_error=TimeoutError("Connection timed out")
                ),
                connect_timeout=1,
            )
            status = await gateway.status()
            self.assertTrue(status["configured"])
            self.assertFalse(status["authorized"])
            self.assertIn("连接 Telegram 失败", status["connection_error"])
            self.assertIn("代理", status["connection_error"])

    async def test_auth_flow_with_two_factor_and_logout(self):
        with tempfile.TemporaryDirectory() as tmp:
            created = []

            def factory(cfg):
                client = FakeAuthClient(cfg)
                created.append(client)
                return client

            gateway = TelegramGateway(make_settings(tmp), client_factory=factory)
            await gateway.update_config({"api_id": 123, "api_hash": "hash-abcdef"})

            status = await gateway.status()
            self.assertTrue(status["configured"])
            self.assertFalse(status["authorized"])
            self.assertEqual(len(created), 1)
            self.assertTrue(created[0].connected)
            self.assertTrue(
                Path(created[0].config.session).is_relative_to(Path(tmp).resolve())
            )

            with self.assertRaises(ValueError):
                await gateway.send_code("13800138000")  # 缺少 +
            with self.assertRaises(ValueError):
                await gateway.send_code("+12")

            sent = await gateway.send_code("+86 138-0013-8000")
            self.assertTrue(sent["sent"])
            self.assertEqual(sent["phone"], "+8613800138000")

            with self.assertRaises(ValueError) as ctx:
                await gateway.verify_code("00000")
            self.assertIn("验证码不正确", str(ctx.exception))

            result = await gateway.verify_code("NEED2FA")
            self.assertTrue(result["password_required"])
            status = await gateway.status()
            self.assertTrue(status["password_required"])
            self.assertTrue(status["configured"])

            with self.assertRaises(ValueError) as ctx:
                await gateway.verify_password("wrong")
            self.assertIn("两步验证密码不正确", str(ctx.exception))

            result = await gateway.verify_password("secret")
            self.assertTrue(result["authorized"])
            self.assertEqual(result["user"]["name"], "Test User")
            self.assertEqual(result["user"]["username"], "tester")

            status = await gateway.status()
            self.assertTrue(status["authorized"])
            self.assertFalse(status["password_required"])
            self.assertEqual(status["user"]["id"], 777)

            session_file = Path(tmp) / "tgmsg.session"
            session_file.write_bytes(b"fake session")
            status = await gateway.logout()
            self.assertFalse(status["authorized"])
            self.assertTrue(status["remote_logout"])
            self.assertTrue(created[0].logged_out)
            self.assertFalse(session_file.exists())
            # 退出后查询状态不应立即重连或重新创建 session 文件
            status = await gateway.status()
            self.assertFalse(status["authorized"])
            self.assertFalse(session_file.exists())
            self.assertEqual(len(created), 1)

    async def test_send_code_when_already_authorized(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings = make_settings(
                tmp, {"api_id": 1, "api_hash": "hash-123456"}
            )
            gateway = TelegramGateway(
                settings,
                client_factory=lambda cfg: FakeAuthClient(cfg, authorized=True),
            )
            result = await gateway.send_code("+8613800138000")
            self.assertTrue(result["authorized"])
            self.assertEqual(result["user"]["username"], "tester")

    async def test_unconfigured_gateway_raises(self):
        with tempfile.TemporaryDirectory() as tmp:
            gateway = TelegramGateway(make_settings(tmp), client_factory=FakeAuthClient)
            with self.assertRaises(NotConfiguredError):
                await gateway.send_code("+8613800138000")
            with self.assertRaises(GatewayError):
                await gateway.list_chats()

    async def test_list_chats_and_messages(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings = make_settings(
                tmp, {"api_id": 1, "api_hash": "hash-123456"}
            )
            created = []

            def factory(cfg):
                client = FakeAuthClient(cfg, authorized=True)
                channel = types.Channel(
                    id=1234567890,
                    title="Tech News",
                    photo=types.ChatPhotoEmpty(),
                    date=DT,
                    access_hash=1,
                    username="technews",
                    broadcast=True,
                )
                supergroup = types.Channel(
                    id=2222222222,
                    title="Python 技术群",
                    photo=types.ChatPhotoEmpty(),
                    date=DT,
                    access_hash=2,
                    username="pytech",
                    broadcast=False,
                    megagroup=True,
                )
                archive_channel = types.Channel(
                    id=3333333333,
                    title="Archived Channel",
                    photo=types.ChatPhotoEmpty(),
                    date=DT,
                    access_hash=3,
                    broadcast=True,
                )
                client.folders[0] = [
                    make_dialog(channel),
                    make_dialog(supergroup, unread=3),
                ]
                client.folders[1] = [make_dialog(archive_channel, archived=True)]
                client.messages = [
                    make_message(105, "fifth"),
                    make_message(104, "fourth"),
                    make_message(103, "third"),
                ]
                created.append(client)
                return client

            gateway = TelegramGateway(settings, client_factory=factory)

            page = await gateway.list_chats(page=1, page_size=2)
            self.assertEqual(page["all_total"], 3)
            self.assertEqual(page["keyword_total"], 3)
            self.assertEqual(page["archived_count"], 1)
            self.assertEqual(page["pages"], 2)
            self.assertEqual(page["total"], 3)
            ids = [item["id"] for item in page["items"]]
            self.assertEqual(ids, [-1001234567890, -1002222222222])
            self.assertEqual(page["type_counts"]["channel"], 2)
            self.assertEqual(page["type_counts"]["supergroup"], 1)

            active_only = await gateway.list_chats(
                page=1, page_size=10, include_archived=False
            )
            self.assertEqual(active_only["total"], 2)
            self.assertEqual(active_only["keyword_total"], 2)
            self.assertEqual(active_only["type_counts"]["channel"], 1)

            filtered = await gateway.list_chats(keyword="python 技术", page=1)
            self.assertEqual([item["id"] for item in filtered["items"]], [-1002222222222])
            self.assertEqual(filtered["keyword_total"], 1)
            self.assertEqual(filtered["type_counts"], {"supergroup": 1})

            typed = await gateway.list_chats(chat_type="channel", page=1)
            self.assertEqual(typed["total"], 2)
            self.assertEqual(typed["keyword_total"], 3)
            self.assertEqual(typed["type_counts"], {"channel": 2, "supergroup": 1})

            with self.assertRaises(ValueError):
                await gateway.list_chats(chat_type="nope")
            with self.assertRaises(ValueError):
                await gateway.list_chats(page_size=0)

            chat_id = "-1001234567890"
            messages = await gateway.list_messages(chat_id, limit=2)
            self.assertEqual(messages["chat"]["title"], "Tech News")
            self.assertEqual([m["id"] for m in messages["items"]], [105, 104])
            self.assertTrue(messages["has_more"])
            self.assertEqual(messages["next_offset_id"], 104)
            self.assertEqual(messages["items"][0]["text"], "fifth")
            self.assertEqual(messages["items"][0]["sender"], "Channel Author")
            self.assertEqual(messages["items"][0]["media_type"], "text")

            older = await gateway.list_messages(
                chat_id, offset_id=messages["next_offset_id"], limit=2
            )
            self.assertEqual([m["id"] for m in older["items"]], [103])
            self.assertFalse(older["has_more"])
            self.assertIsNone(older["next_offset_id"])

            # 只拉取一次对话缓存，除非 refresh=True
            await gateway.list_chats(page=1)
            self.assertEqual(len(created), 1)
            await gateway.list_chats(page=1, refresh=True)
            self.assertEqual(len(created), 1)  # 复用同一个 client 对象

            with self.assertRaises(ValueError):
                await gateway.list_messages(chat_id, limit=0)
            with self.assertRaises(ValueError):
                await gateway.list_messages(chat_id, offset_id=-1)


class GatewayMediaTests(unittest.IsolatedAsyncioTestCase):
    def _make_photo_message(
        self, message_id, photo_id=501, file_reference=b"photo-ref"
    ):
        photo = types.Photo(
            id=photo_id,
            access_hash=11,
            file_reference=file_reference,
            date=DT,
            sizes=[
                types.PhotoSize("s", 90, 90, 100),
                types.PhotoSize("m", 320, 320, 900),
                types.PhotoSize("x", 800, 800, 4000),
            ],
            dc_id=2,
        )
        return make_message(
            message_id, "photo caption", media=types.MessageMediaPhoto(photo=photo)
        )

    def _make_video_message(self, message_id):
        document = types.Document(
            id=502,
            access_hash=22,
            file_reference=b"doc-ref",
            date=DT,
            mime_type="video/mp4",
            size=1024 * 1024,
            dc_id=2,
            attributes=[
                types.DocumentAttributeVideo(
                    duration=12, w=1280, h=720, supports_streaming=True
                )
            ],
            thumbs=[
                types.PhotoSize("s", 90, 50, 100),
                types.PhotoSize("m", 320, 180, 800),
            ],
        )
        return make_message(
            message_id,
            "video caption",
            media=types.MessageMediaDocument(document=document, video=True),
        )

    def _gateway(self, tmp):
        settings = make_settings(tmp, {"api_id": 1, "api_hash": "hash-123456"})
        created = []

        def factory(cfg):
            client = FakeAuthClient(cfg, authorized=True)
            channel = types.Channel(
                id=1234567890,
                title="Tech News",
                photo=types.ChatPhoto(555, 2),
                date=DT,
                access_hash=1,
                username="technews",
                broadcast=True,
            )
            plain = types.Channel(
                id=2222222222,
                title="No Avatar",
                photo=types.ChatPhotoEmpty(),
                date=DT,
                access_hash=2,
                broadcast=True,
            )
            client.folders[0] = [make_dialog(channel), make_dialog(plain)]
            client.messages = [
                self._make_photo_message(105),
                self._make_video_message(104),
                make_message(103, "just text"),
            ]
            created.append(client)
            return client

        gateway = TelegramGateway(settings, client_factory=factory)
        return gateway, created

    async def test_chat_avatar_is_lazy_and_cached(self):
        with tempfile.TemporaryDirectory() as tmp:
            gateway, created = self._gateway(tmp)
            page = await gateway.list_chats(page_size=10)
            with_photo, no_photo = page["items"]
            self.assertTrue(with_photo["has_photo"])
            self.assertEqual(with_photo["photo_id"], "555")
            self.assertFalse(no_photo["has_photo"])
            self.assertIsNone(no_photo["photo_id"])

            chat_id = str(with_photo["id"])
            avatar = await gateway.get_chat_avatar(chat_id)
            self.assertEqual(avatar, (JPEG, "image/jpeg"))
            self.assertEqual(len(created), 1)
            client = created[0]
            self.assertEqual(len(client.profile_photo_calls), 1)
            self.assertIs(client.profile_photo_calls[0][1], bytes)
            self.assertFalse(client.profile_photo_calls[0][2])

            # 同一头像再次请求命中内存缓存
            self.assertEqual(await gateway.get_chat_avatar(chat_id), (JPEG, "image/jpeg"))
            self.assertEqual(len(client.profile_photo_calls), 1)

            # 没有头像的聊天直接返回 None，不请求下载
            self.assertIsNone(await gateway.get_chat_avatar(str(no_photo["id"])))
            self.assertEqual(len(client.profile_photo_calls), 1)

    async def test_message_thumbnails_use_message_cache_and_photo_or_document(self):
        with tempfile.TemporaryDirectory() as tmp:
            gateway, created = self._gateway(tmp)
            await gateway.list_chats(page_size=10)
            chat_id = "-1001234567890"
            messages = await gateway.list_messages(chat_id, limit=10)
            self.assertEqual(messages["chat"]["has_photo"], True)
            self.assertEqual(messages["chat"]["photo_id"], "555")
            by_id = {item["id"]: item for item in messages["items"]}
            self.assertTrue(by_id[105]["has_thumbnail"])
            self.assertEqual(by_id[105]["thumbnail_version"], "501")
            self.assertTrue(by_id[104]["has_thumbnail"])
            self.assertEqual(by_id[104]["thumbnail_version"], "502")
            self.assertFalse(by_id[103]["has_thumbnail"])
            self.assertIsNone(by_id[103]["thumbnail_version"])

            client = created[0]
            fetch_calls = client.get_messages_calls
            thumb = await gateway.get_message_thumbnail(chat_id, 105)
            self.assertEqual(thumb, (THUMB_JPEG, "image/jpeg"))
            # 缩略图直接使用列表时缓存的 Message，无需再次 get_messages
            self.assertEqual(client.get_messages_calls, fetch_calls)
            self.assertEqual(len(client.download_file_calls), 1)
            location, file, kwargs = client.download_file_calls[0]
            self.assertIsInstance(location, types.InputPhotoFileLocation)
            self.assertEqual(location.id, 501)
            self.assertEqual(location.thumb_size, "m")
            self.assertIs(file, bytes)
            self.assertNotIn("file_size", kwargs)

            # 命中缩略图缓存
            self.assertEqual(
                await gateway.get_message_thumbnail(chat_id, 105),
                (THUMB_JPEG, "image/jpeg"),
            )
            self.assertEqual(len(client.download_file_calls), 1)

            # 视频消息走文档缩略图
            thumb = await gateway.get_message_thumbnail(chat_id, 104)
            self.assertEqual(thumb, (THUMB_JPEG, "image/jpeg"))
            location, _, _ = client.download_file_calls[1]
            self.assertIsInstance(location, types.InputDocumentFileLocation)
            self.assertEqual(location.id, 502)
            self.assertEqual(location.thumb_size, "m")

            # 无缩略图的消息与非法/不存在的消息
            self.assertIsNone(await gateway.get_message_thumbnail(chat_id, 103))
            self.assertIsNone(await gateway.get_message_thumbnail(chat_id, 999))
            self.assertIsNone(await gateway.get_message_thumbnail(chat_id, 0))
            self.assertEqual(len(client.download_file_calls), 2)

    async def test_message_thumbnail_fetches_message_without_list_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            gateway, created = self._gateway(tmp)
            chat_id = "-1001234567890"
            thumb = await gateway.get_message_thumbnail(chat_id, 104)
            self.assertEqual(thumb, (THUMB_JPEG, "image/jpeg"))
            # 再取同一聊天的另一条缩略图不应重复解析实体
            thumb = await gateway.get_message_thumbnail(chat_id, 105)
            self.assertEqual(thumb, (THUMB_JPEG, "image/jpeg"))
            client = created[0]
            self.assertEqual(client.get_entity_calls, 1)
            self.assertEqual(client.get_messages_calls, 2)
            self.assertEqual(len(client.download_file_calls), 2)

    async def test_avatar_and_thumbnails_share_entity_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            gateway, created = self._gateway(tmp)
            chat_id = "-1001234567890"
            await gateway.get_chat_avatar(chat_id)
            await gateway.get_message_thumbnail(chat_id, 105)
            client = created[0]
            self.assertEqual(client.get_entity_calls, 1)

    async def test_stale_file_reference_refreshes_message_and_retries(self):
        with tempfile.TemporaryDirectory() as tmp:
            gateway, created = self._gateway(tmp)
            chat_id = "-1001234567890"
            await gateway.list_chats(page_size=10)
            await gateway.list_messages(chat_id, limit=10)
            client = created[0]
            fetch_calls = client.get_messages_calls
            client.download_file_failures = 1
            updated = self._make_photo_message(
                105, photo_id=601, file_reference=b"fresh-photo-ref"
            )
            client.messages = [updated, *client.messages[1:]]
            thumb = await gateway.get_message_thumbnail(chat_id, 105)
            self.assertEqual(thumb, (THUMB_JPEG, "image/jpeg"))
            # 第一次下载用过期引用失败，刷新消息后第二次成功
            self.assertEqual(client.get_messages_calls, fetch_calls + 1)
            self.assertEqual(len(client.download_file_calls), 2)
            # 结果按新版本缓存，再次请求不再下载
            self.assertEqual(
                await gateway.get_message_thumbnail(chat_id, 105),
                (THUMB_JPEG, "image/jpeg"),
            )
            self.assertEqual(len(client.download_file_calls), 2)

    async def test_invalid_media_downloads_fall_back_to_none(self):
        with tempfile.TemporaryDirectory() as tmp:
            gateway, created = self._gateway(tmp)
            await gateway.list_chats(page_size=10)
            client = created[0]
            client.avatar_bytes = None
            client.thumb_bytes = b"not an image"
            chat_id = "-1001234567890"
            self.assertIsNone(await gateway.get_chat_avatar(chat_id))
            await gateway.list_messages(chat_id, limit=10)
            fetch_calls = client.get_messages_calls
            self.assertIsNone(await gateway.get_message_thumbnail(chat_id, 105))
            # 非图片结果不做无意义的消息重取，并进入负缓存
            self.assertEqual(client.get_messages_calls, fetch_calls)
            self.assertEqual(len(client.download_file_calls), 1)
            self.assertIsNone(await gateway.get_message_thumbnail(chat_id, 105))
            self.assertEqual(len(client.download_file_calls), 1)


class GatewayAlbumPaginationTests(unittest.IsolatedAsyncioTestCase):
    def _gateway(self, tmp, messages):
        settings = make_settings(tmp, {"api_id": 1, "api_hash": "hash-123456"})
        created = []

        def factory(cfg):
            client = FakeAuthClient(cfg, authorized=True)
            client.messages = messages
            created.append(client)
            return client

        gateway = TelegramGateway(settings, client_factory=factory)
        return gateway, created

    async def test_grouped_id_is_serialized_as_string(self):
        with tempfile.TemporaryDirectory() as tmp:
            grouped_id = 1234567890123456789
            gateway, _ = self._gateway(
                tmp,
                [
                    make_message(102, "album caption", grouped_id=grouped_id),
                    make_message(101, "solo"),
                ],
            )
            result = await gateway.list_messages("-1001234567890", limit=10)
            self.assertEqual(result["items"][0]["grouped_id"], str(grouped_id))
            self.assertIsNone(result["items"][1]["grouped_id"])

    async def test_pagination_does_not_split_album(self):
        with tempfile.TemporaryDirectory() as tmp:
            messages = [
                make_message(110, "top"),
                make_message(109, "solo"),
                make_message(108, "photo 1", grouped_id=700),
                make_message(107, "photo 2", grouped_id=700),
                make_message(106, "album caption", grouped_id=700),
                make_message(105, "after"),
                make_message(104, "after 2"),
                make_message(103, "after 3"),
            ]
            gateway, _ = self._gateway(tmp, messages)
            chat_id = "-1001234567890"

            page = await gateway.list_messages(chat_id, limit=2)
            self.assertEqual([m["id"] for m in page["items"]], [110, 109])
            self.assertTrue(page["has_more"])
            self.assertEqual(page["next_offset_id"], 109)

            page = await gateway.list_messages(
                chat_id, offset_id=page["next_offset_id"], limit=2
            )
            self.assertEqual([m["id"] for m in page["items"]], [108, 107, 106])
            self.assertTrue(
                all(m["grouped_id"] == "700" for m in page["items"])
            )
            self.assertTrue(page["has_more"])
            self.assertEqual(page["next_offset_id"], 106)

            page = await gateway.list_messages(
                chat_id, offset_id=page["next_offset_id"], limit=2
            )
            self.assertEqual([m["id"] for m in page["items"]], [105, 104])
            self.assertTrue(page["has_more"])
            self.assertEqual(page["next_offset_id"], 104)

            page = await gateway.list_messages(
                chat_id, offset_id=page["next_offset_id"], limit=2
            )
            self.assertEqual([m["id"] for m in page["items"]], [103])
            self.assertFalse(page["has_more"])
            self.assertIsNone(page["next_offset_id"])

    async def test_pagination_extends_large_album_beyond_first_batch(self):
        with tempfile.TemporaryDirectory() as tmp:
            grouped_id = 800
            messages = [
                make_message(mid, f"item {mid}", grouped_id=grouped_id)
                for mid in range(210, 205, -1)
            ] + [
                make_message(205, "older"),
                make_message(204, "older 2"),
            ]
            gateway, _ = self._gateway(tmp, messages)
            chat_id = "-1001234567890"

            page = await gateway.list_messages(chat_id, limit=2)
            self.assertEqual(
                [m["id"] for m in page["items"]],
                [210, 209, 208, 207, 206],
            )
            self.assertTrue(page["has_more"])
            self.assertEqual(page["next_offset_id"], 206)

            older = await gateway.list_messages(
                chat_id, offset_id=page["next_offset_id"], limit=2
            )
            self.assertEqual([m["id"] for m in older["items"]], [205, 204])
            self.assertFalse(older["has_more"])
            self.assertIsNone(older["next_offset_id"])

    async def test_album_at_history_end_has_no_more(self):
        with tempfile.TemporaryDirectory() as tmp:
            grouped_id = 900
            messages = [
                make_message(mid, f"item {mid}", grouped_id=grouped_id)
                for mid in range(309, 306, -1)
            ]
            gateway, _ = self._gateway(tmp, messages)
            page = await gateway.list_messages("-1001234567890", limit=2)
            self.assertEqual([m["id"] for m in page["items"]], [309, 308, 307])
            self.assertFalse(page["has_more"])
            self.assertIsNone(page["next_offset_id"])

    async def test_pagination_never_splits_groups_for_any_page_size(self):
        gids = {}
        for mid in range(120, 100, -1):
            if mid in (120, 119, 118):
                gids[mid] = 501
            elif mid in (115, 114):
                gids[mid] = 502
            elif mid in (110, 109, 108, 107, 106, 105):
                gids[mid] = 503
            else:
                gids[mid] = None
        messages = [
            make_message(mid, f"message {mid}", grouped_id=gids[mid])
            for mid in range(120, 100, -1)
        ]

        for limit in (1, 2, 3, 4, 5, 7, 20):
            with self.subTest(limit=limit):
                with tempfile.TemporaryDirectory() as tmp:
                    gateway, _ = self._gateway(tmp, messages)
                    chat_id = "-1001234567890"
                    offset_id = 0
                    seen = []
                    pages = 0
                    while True:
                        page = await gateway.list_messages(
                            chat_id, offset_id=offset_id, limit=limit
                        )
                        ids = [m["id"] for m in page["items"]]
                        self.assertTrue(ids)
                        # 出现在某页的相册必须是完整的一组
                        in_page = {}
                        for item in page["items"]:
                            if item["grouped_id"] is not None:
                                in_page.setdefault(item["grouped_id"], []).append(
                                    item["id"]
                                )
                        for grouped_id, member_ids in in_page.items():
                            expected = [
                                mid
                                for mid in range(120, 100, -1)
                                if str(gids[mid]) == grouped_id
                            ]
                            self.assertEqual(member_ids, expected)
                        seen.extend(ids)
                        pages += 1
                        self.assertLess(pages, 100)
                        if not page["has_more"]:
                            self.assertIsNone(page["next_offset_id"])
                            break
                        self.assertEqual(page["next_offset_id"], ids[-1])
                        offset_id = page["next_offset_id"]
                    self.assertEqual(seen, list(range(120, 100, -1)))


class ParseJumpDateTests(unittest.TestCase):
    def test_parse_iso_and_naive_formats(self):
        self.assertEqual(
            parse_jump_date("2026-01-02T03:04:05Z"),
            datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc),
        )
        self.assertEqual(
            parse_jump_date("2026-01-02T03:04:05+08:00"),
            datetime(2026, 1, 1, 19, 4, 5, tzinfo=timezone.utc),
        )
        self.assertEqual(
            parse_jump_date("2026-01-01T12:30:45.123Z"),
            datetime(2026, 1, 1, 12, 30, 45, 123000, tzinfo=timezone.utc),
        )
        self.assertEqual(
            parse_jump_date("2026-01-01T12:30:00.000+08:00"),
            datetime(2026, 1, 1, 4, 30, 0, tzinfo=timezone.utc),
        )
        naive = datetime(2026, 1, 2, 3, 4, 5).astimezone().astimezone(timezone.utc)
        self.assertEqual(parse_jump_date("2026/01/02 03:04:05"), naive)
        self.assertEqual(parse_jump_date("2026.01.02 03:04:05"), naive)
        fractional_naive = (
            datetime(2026, 1, 2, 3, 4, 5, 123000)
            .astimezone()
            .astimezone(timezone.utc)
        )
        self.assertEqual(
            parse_jump_date("2026.01.02 03:04:05.123"), fractional_naive
        )

    def test_invalid_date_raises(self):
        for value in (
            "",
            "hello",
            "2026-13-01",
            "2026-02-30 10:00",
            "20260102",
            "2026-01-01T12:30:45.1234567Z",
            "9999-12-31T23:59:59-23:59",
        ):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    parse_jump_date(value)


class GatewayMessageContextTests(unittest.IsolatedAsyncioTestCase):
    def _gateway(self, tmp, messages):
        settings = make_settings(tmp, {"api_id": 1, "api_hash": "hash-123456"})
        created = []

        def factory(cfg):
            client = FakeAuthClient(cfg, authorized=True)
            client.messages = messages
            created.append(client)
            return client

        gateway = TelegramGateway(settings, client_factory=factory)
        return gateway, created

    async def test_around_anchor_keeps_album_and_both_directions(self):
        gid = 700
        messages = [
            make_message(110, "new3"),
            make_message(109, "new2"),
            make_message(108, "new1"),
            make_message(107, "a1", grouped_id=gid),
            make_message(106, "a2", grouped_id=gid),
            make_message(105, "a3", grouped_id=gid),
            make_message(104, "old1"),
            make_message(103, "old2"),
            make_message(102, "old3"),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            gateway, _ = self._gateway(tmp, messages)
            result = await gateway.get_messages_around(
                "-1001234567890", message_id=106, limit=2
            )
            ids = [m["id"] for m in result["items"]]
            self.assertEqual(ids, [109, 108, 107, 106, 105, 104, 103])
            album_ids = [
                m["id"] for m in result["items"] if m["grouped_id"] == "700"
            ]
            self.assertEqual(album_ids, [107, 106, 105])
            self.assertEqual(result["anchor_id"], 106)
            self.assertEqual(result["anchor_source"], "message")
            self.assertTrue(result["anchor_found"])
            self.assertTrue(result["has_newer"])
            self.assertTrue(result["has_older"])
            self.assertEqual(result["newest_id"], 109)
            self.assertEqual(result["oldest_id"], 103)

    async def test_around_expands_albums_at_both_page_edges(self):
        messages = [
            make_message(129, "new album 2", grouped_id=801),
            make_message(128, "new album 1", grouped_id=801),
            make_message(127, "anchor"),
            make_message(126, "old album 3", grouped_id=802),
            make_message(125, "old album 2", grouped_id=802),
            make_message(124, "old album 1", grouped_id=802),
            make_message(123, "older solo"),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            gateway, _ = self._gateway(tmp, messages)
            result = await gateway.get_messages_around(
                "-1001234567890", message_id=127, limit=1
            )
            ids = [m["id"] for m in result["items"]]
            self.assertEqual(ids, [129, 128, 127, 126, 125, 124])
            self.assertFalse(result["has_newer"])
            self.assertTrue(result["has_older"])

    async def test_date_jump_uses_first_message_at_or_after_date(self):
        base = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
        messages = []
        for index, mid in enumerate(range(100, 106)):
            msg = make_message(mid, f"message {mid}")
            msg.date = base + timedelta(minutes=index)
            messages.append(msg)
        with tempfile.TemporaryDirectory() as tmp:
            gateway, _ = self._gateway(tmp, messages)
            target = base + timedelta(minutes=2, seconds=30)
            result = await gateway.get_messages_around(
                "-1001234567890", date=target.isoformat(), limit=2
            )
            self.assertEqual(result["anchor_id"], 103)
            self.assertEqual(result["anchor_source"], "date")
            self.assertTrue(result["anchor_found"])
            self.assertEqual(
                [m["id"] for m in result["items"]], [105, 104, 103, 102, 101]
            )
            self.assertFalse(result["has_newer"])
            self.assertTrue(result["has_older"])

            # 早于最早的日期 -> 定位到最早消息
            before_all = await gateway.get_messages_around(
                "-1001234567890",
                date=(base - timedelta(days=2)).isoformat(),
                limit=1,
            )
            self.assertEqual(before_all["anchor_id"], 100)
            self.assertEqual(before_all["anchor_source"], "date")
            self.assertTrue(before_all["has_newer"])
            self.assertFalse(before_all["has_older"])

            # 晚于最新的日期 -> 定位到最新消息
            after_all = await gateway.get_messages_around(
                "-1001234567890",
                date=(base + timedelta(days=2)).isoformat(),
                limit=1,
            )
            self.assertEqual(after_all["anchor_id"], 105)
            self.assertFalse(after_all["has_newer"])
            self.assertTrue(after_all["has_older"])

    async def test_missing_message_id_falls_back_to_nearest_position(self):
        messages = [make_message(mid, f"m{mid}") for mid in (103, 102, 101, 100)]
        with tempfile.TemporaryDirectory() as tmp:
            gateway, _ = self._gateway(tmp, messages)
            result = await gateway.get_messages_around(
                "-1001234567890", message_id=150, limit=1
            )
            self.assertEqual(result["anchor_id"], 103)
            self.assertEqual(result["anchor_source"], "nearby")
            self.assertFalse(result["anchor_found"])
            self.assertEqual(result["requested_message_id"], 150)
            self.assertEqual([m["id"] for m in result["items"]], [103, 102])

            below = await gateway.get_messages_around(
                "-1001234567890", message_id=50, limit=1
            )
            self.assertEqual(below["anchor_id"], 100)
            self.assertEqual(below["anchor_source"], "nearby")
            self.assertFalse(below["anchor_found"])

            # 超出 Telegram int32 范围的消息 ID 不抛 502，而是定位到最新附近
            huge = await gateway.get_messages_around(
                "-1001234567890", message_id=999_999_999_999, limit=1
            )
            self.assertEqual(huge["anchor_id"], 103)
            self.assertEqual(huge["anchor_source"], "nearby")
            self.assertFalse(huge["anchor_found"])
            self.assertEqual(huge["requested_message_id"], 999_999_999_999)

            # int32 上限的缺失 ID 回退不会在 message_id + 1 溢出
            max_id = await gateway.get_messages_around(
                "-1001234567890", message_id=2**31 - 1, limit=1
            )
            self.assertEqual(max_id["anchor_id"], 103)
            self.assertEqual(max_id["anchor_source"], "nearby")

            with self.assertRaises(ValueError):
                await gateway.list_messages(
                    "-1001234567890", offset_id=2**31, limit=1
                )
            with self.assertRaises(ValueError):
                await gateway.list_messages_newer(
                    "-1001234567890", after_id=2**31, limit=1
                )

            with self.assertRaises(ValueError):
                await gateway.get_messages_around("-1001234567890", limit=2)
            with self.assertRaises(ValueError):
                await gateway.get_messages_around(
                    "-1001234567890", message_id=100, date="2026-01-01"
                )
            with self.assertRaises(ValueError):
                await gateway.get_messages_around(
                    "-1001234567890", message_id=0
                )
            with self.assertRaises(ValueError):
                await gateway.get_messages_around(
                    "-1001234567890", date="not-a-date"
                )

    async def test_around_empty_chat(self):
        with tempfile.TemporaryDirectory() as tmp:
            gateway, _ = self._gateway(tmp, [])
            result = await gateway.get_messages_around(
                "-1001234567890", message_id=1, limit=5
            )
            self.assertEqual(result["items"], [])
            self.assertIsNone(result["anchor_id"])
            self.assertEqual(result["anchor_source"], "empty")
            self.assertFalse(result["has_newer"])
            self.assertFalse(result["has_older"])
            self.assertIsNone(result["newest_id"])
            self.assertIsNone(result["oldest_id"])

    async def test_list_messages_newer_preserves_album_boundary(self):
        gid = 900
        messages = [
            make_message(112, "112"),
            make_message(111, "111"),
            make_message(110, "album 3", grouped_id=gid),
            make_message(109, "album 2", grouped_id=gid),
            make_message(108, "album 1", grouped_id=gid),
            make_message(107, "107"),
            make_message(106, "106"),
            make_message(105, "105"),
            make_message(104, "104"),
            make_message(103, "103"),
            make_message(102, "102"),
            make_message(101, "101"),
            make_message(100, "100"),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            gateway, _ = self._gateway(tmp, messages)
            chat_id = "-1001234567890"

            page = await gateway.list_messages_newer(
                chat_id, after_id=100, limit=2
            )
            self.assertEqual([m["id"] for m in page["items"]], [102, 101])
            self.assertTrue(page["has_newer"])
            self.assertEqual(page["newest_id"], 102)

            album_page = await gateway.list_messages_newer(
                chat_id, after_id=107, limit=2
            )
            self.assertEqual(
                [m["id"] for m in album_page["items"]], [110, 109, 108]
            )
            self.assertTrue(
                all(m["grouped_id"] == str(gid) for m in album_page["items"])
            )
            self.assertTrue(album_page["has_newer"])
            self.assertEqual(album_page["newest_id"], 110)

            last = await gateway.list_messages_newer(
                chat_id, after_id=112, limit=2
            )
            self.assertEqual(last["items"], [])
            self.assertFalse(last["has_newer"])
            self.assertEqual(last["newest_id"], 112)

            with self.assertRaises(ValueError):
                await gateway.list_messages_newer(chat_id, after_id=100, limit=0)
            with self.assertRaises(ValueError):
                await gateway.list_messages_newer(chat_id, after_id=-1, limit=2)

    async def test_resolve_message_link(self):
        with tempfile.TemporaryDirectory() as tmp:
            gateway, _ = self._gateway(tmp, [])
            resolved = await gateway.resolve_message_link(
                "https://t.me/technews/42"
            )
            self.assertEqual(resolved["chat"]["id"], -1001234567890)
            self.assertEqual(resolved["chat"]["title"], "Test Chat")
            self.assertEqual(resolved["message_id"], 42)
            self.assertIsNone(resolved["topic_id"])

            resolved_topic = await gateway.resolve_message_link(
                "https://t.me/technews/7/43"
            )
            self.assertEqual(resolved_topic["message_id"], 43)
            self.assertEqual(resolved_topic["topic_id"], 7)

            with self.assertRaises(ValueError):
                await gateway.resolve_message_link("https://t.me/+invite")
            with self.assertRaises(ValueError):
                await gateway.resolve_message_link("not-a-target")


class GatewaySessionRecoveryTests(unittest.IsolatedAsyncioTestCase):
    def _gateway(self, tmp, factory):
        settings = make_settings(tmp, {"api_id": 1, "api_hash": "hash-123456"})
        return TelegramGateway(settings, client_factory=factory)

    async def test_disconnected_old_client_is_explicitly_disconnected(self):
        with tempfile.TemporaryDirectory() as tmp:
            created = []

            def factory(cfg):
                client = FakeAuthClient(cfg, authorized=True)
                created.append(client)
                return client

            gateway = self._gateway(tmp, factory)
            status = await gateway.status()
            self.assertTrue(status["authorized"])
            self.assertEqual(len(created), 1)
            first = created[0]

            first.connected = False
            status = await gateway.status()
            self.assertTrue(status["authorized"])
            self.assertEqual(len(created), 2)
            self.assertGreaterEqual(first.disconnect_calls, 1)
            self.assertIs(gateway.client, created[1])
            await gateway.close()

    async def test_status_self_heals_once_when_session_is_locked(self):
        with tempfile.TemporaryDirectory() as tmp:
            created = []

            def factory(cfg):
                client = FakeAuthClient(cfg, authorized=True)
                if not created:
                    client.session_locked_methods["is_user_authorized"] = 1
                created.append(client)
                return client

            gateway = self._gateway(tmp, factory)
            status = await gateway.status()
            self.assertTrue(status["authorized"])
            self.assertIsNone(status["connection_error"])
            self.assertEqual(len(created), 2)
            self.assertGreaterEqual(created[0].disconnect_calls, 1)
            self.assertIs(gateway.client, created[1])
            await gateway.close()

    async def test_locked_connect_and_factory_self_heal(self):
        with tempfile.TemporaryDirectory() as tmp:
            created = []

            def factory(cfg):
                client = FakeAuthClient(cfg, authorized=True)
                if not created:
                    client.session_locked_methods["connect"] = 1
                created.append(client)
                return client

            gateway = self._gateway(tmp, factory)
            status = await gateway.status()
            self.assertTrue(status["authorized"])
            self.assertEqual(len(created), 2)
            self.assertGreaterEqual(created[0].disconnect_calls, 1)
            await gateway.close()

        with tempfile.TemporaryDirectory() as tmp:
            calls = {"count": 0}

            def factory(cfg):
                calls["count"] += 1
                if calls["count"] == 1:
                    raise sqlite3.OperationalError("database is locked")
                return FakeAuthClient(cfg, authorized=True)

            gateway = self._gateway(tmp, factory)
            status = await gateway.status()
            self.assertTrue(status["authorized"])
            self.assertEqual(calls["count"], 2)
            await gateway.close()

    async def test_persistent_lock_returns_friendly_message(self):
        with tempfile.TemporaryDirectory() as tmp:
            calls = {"count": 0}

            def factory(cfg):
                calls["count"] += 1
                raise sqlite3.OperationalError("database is locked")

            gateway = self._gateway(tmp, factory)
            status = await gateway.status()
            self.assertFalse(status["authorized"])
            self.assertIn("本地会话数据库被占用", status["connection_error"])
            self.assertIn("tgmsg-web", status["connection_error"])
            self.assertEqual(calls["count"], 2)

            with self.assertRaises(GatewayError) as ctx:
                await gateway.send_code("+8613800138000")
            self.assertIn("本地会话数据库被占用", str(ctx.exception))
            self.assertEqual(calls["count"], 4)
            await gateway.close()

    async def test_disconnect_timeout_cancels_coro_before_closing_session(self):
        class FakeSession:
            def __init__(self):
                self.closed = 0

            def close(self):
                self.closed += 1

        class HangingClient:
            def __init__(self):
                self.session = FakeSession()
                self.cancelled = False
                self.disconnect_calls = 0

            async def _disconnect_coro(self):
                try:
                    await asyncio.sleep(10)
                except asyncio.CancelledError:
                    self.cancelled = True
                    raise

            async def disconnect(self):
                self.disconnect_calls += 1
                await self._disconnect_coro()

        client = HangingClient()
        await TelegramGateway._disconnect_client_safely(client, timeout=0.05)
        self.assertTrue(client.cancelled)
        self.assertEqual(client.disconnect_calls, 0)
        self.assertEqual(client.session.closed, 1)

    async def test_login_self_heals_when_sign_in_hits_locked_session(self):
        with tempfile.TemporaryDirectory() as tmp:
            created = []

            def factory(cfg):
                client = FakeAuthClient(cfg)
                created.append(client)
                return client

            gateway = self._gateway(tmp, factory)
            await gateway.update_config(
                {"api_id": 123, "api_hash": "hash-abcdef"}
            )
            sent = await gateway.send_code("+8613800138000")
            self.assertTrue(sent["sent"])
            self.assertEqual(len(created), 1)
            created[0].session_locked_methods["sign_in"] = 1

            result = await gateway.verify_code("12345")
            self.assertTrue(result["authorized"])
            self.assertEqual(len(created), 2)
            self.assertGreaterEqual(created[0].disconnect_calls, 1)
            self.assertTrue(created[1].authorized)
            self.assertEqual(gateway._auth, {})
            await gateway.close()


class GatewayDownloadTests(unittest.IsolatedAsyncioTestCase):
    async def test_download_message_uses_entity_cache_and_forwards_options(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings = make_settings(
                tmp, {"api_id": 1, "api_hash": "hash-123456"}
            )
            calls = []

            async def fake_download(client, target, output_dir, **kwargs):
                calls.append((client, target, output_dir, kwargs))
                return {"message_id": target.message_id, "files": [], "metadata": {}}

            gateway = TelegramGateway(settings, client_factory=FakeAuthClient)
            client = FakeAuthClient(gateway.runtime_config(), authorized=True)
            gateway = TelegramGateway(
                settings,
                client_factory=lambda cfg: client,
                download_fn=fake_download,
            )
            result = await gateway.download_message(
                MessageTarget(chat="technews", message_id=42),
                str(Path(tmp) / "out"),
                album=True,
                comments=True,
                comments_limit=10,
                quality="720p",
            )
            self.assertEqual(result["message_id"], 42)
            self.assertEqual(len(calls), 1)
            self.assertEqual(calls[0][1], MessageTarget(chat="technews", message_id=42))
            self.assertTrue(calls[0][3]["album"])
            self.assertTrue(calls[0][3]["comments"])
            self.assertEqual(calls[0][3]["comments_limit"], 10)
            self.assertEqual(calls[0][3]["quality"], "720p")
            self.assertTrue(calls[0][3]["quiet"])


if __name__ == "__main__":
    unittest.main()
