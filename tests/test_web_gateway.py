import asyncio
import json
import os
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import yaml
from telethon import errors
from telethon.tl import types

from tgmsg.config import ConfigError, parse_proxy
from tgmsg.links import MessageTarget
from tgmsg.web.gateway import GatewayError, NotConfiguredError, TelegramGateway
from tgmsg.web.settings import WebSettings

DT = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)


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

    async def connect(self):
        self.connect_calls += 1
        if self.connect_error:
            raise self.connect_error
        self.connected = True

    def is_connected(self):
        return self.connected

    async def disconnect(self):
        self.connected = False

    async def is_user_authorized(self):
        return self.authorized

    async def get_me(self):
        return SimpleNamespace(
            id=777,
            first_name="Test",
            last_name="User",
            username="tester",
            phone="8613800138000",
        )

    async def send_code_request(self, phone):
        self.last_phone = phone
        return SimpleNamespace(phone_code_hash=self.phone_code_hash, timeout=60)

    async def sign_in(self, phone=None, code=None, phone_code_hash=None, password=None):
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
        return SimpleNamespace(id=1, title="Test Chat", username="technews")

    async def get_messages(self, entity, limit=None, offset_id=0, ids=None):
        if ids is not None:
            return [m for m in self.messages if m.id == ids]
        ordered = sorted(self.messages, key=lambda m: m.id, reverse=True)
        if offset_id:
            ordered = [m for m in ordered if m.id < offset_id]
        if limit is not None:
            ordered = ordered[:limit]
        return ordered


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


def make_message(message_id, text, media=None):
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
        grouped_id=None,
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
