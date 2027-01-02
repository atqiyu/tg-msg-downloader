import asyncio
import json
import tempfile
import threading
import time
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from tgmsg import __version__
from tgmsg.web.app import create_app
from tgmsg.web.settings import WebSettings
from tgmsg.web.tasks import DownloadTaskManager


class ApiFakeGateway:
    def __init__(self, base_dir):
        self.output_dir = Path(base_dir) / "output"
        self.calls = []
        self.fail = False
        self.block = None
        self.configured = True
        self.authorized = True
        self.password_required = False
        self.pending_phone = None
        self.connection_error = None
        self.avatar_bytes = b"\xff\xd8\xff\xe0avatar-jpeg"
        self.thumbnail_bytes = b"\xff\xd8\xff\xe1thumbnail-jpeg"
        self.user = {
            "id": 777,
            "name": "Test User",
            "username": "tester",
        }
        self.cfg = {
            "api_id": 123456,
            "api_hash_set": True,
            "api_hash_masked": "••••••••7890",
            "session": "tgmsg",
            "session_path": str(Path(base_dir) / "tgmsg.session"),
            "output_dir": "output",
            "output_dir_resolved": str(self.output_dir),
            "comments_limit": 100,
            "proxy_masked": "socks5://127.0.0.1:7897",
            "proxy_set": True,
            "proxy_has_auth": False,
            "proxy_enabled": True,
            "connections": 8,
            "data_dir": str(base_dir),
            "config_path": str(Path(base_dir) / "config.yaml"),
            "config_file_exists": True,
        }
        self.chats = [
            {
                "id": -100111,
                "raw_id": 111,
                "title": "Tech News",
                "chat_type": "channel",
                "chat_type_label": "频道",
                "username": "technews",
                "archived": False,
                "unread": 0,
                "date": "2026-01-01T12:00:00+08:00",
                "has_photo": True,
                "photo_id": "555",
            },
            {
                "id": -100222,
                "raw_id": 222,
                "title": "Python 技术群",
                "chat_type": "supergroup",
                "chat_type_label": "超级群",
                "username": "pytech",
                "archived": False,
                "unread": 3,
                "date": "2026-01-01T11:00:00+08:00",
                "has_photo": False,
                "photo_id": None,
            },
            {
                "id": -100333,
                "raw_id": 333,
                "title": "Archived Channel",
                "chat_type": "channel",
                "chat_type_label": "频道",
                "username": None,
                "archived": True,
                "unread": 0,
                "date": "2025-12-01T10:00:00+08:00",
                "has_photo": False,
                "photo_id": None,
            },
        ]
        self.messages = [
            {
                "id": mid,
                "date": "2026-01-01T12:00:00+08:00",
                "media_type": "text",
                "media_label": "文本",
                "has_media": False,
                "has_thumbnail": False,
                "thumbnail_version": None,
                "text": f"message {mid}",
                "sender": "Author",
                "grouped_id": None,
                "views": 10,
                "forwards": None,
                "reply_to_msg_id": None,
                "comments_enabled": False,
                "link": f"https://t.me/technews/{mid}",
            }
            for mid in (105, 104, 103)
        ]

    def public_config(self):
        return dict(self.cfg)

    async def status(self):
        return {
            "configured": self.configured,
            "config_error": None,
            "authorized": self.authorized,
            "password_required": self.password_required,
            "pending_phone": self.pending_phone,
            "user": self.user if self.authorized else None,
            "connection_error": self.connection_error,
            "config": self.public_config(),
        }

    async def update_config(self, changes):
        self.calls.append(("update_config", dict(changes)))
        if changes.get("api_hash"):
            self.cfg["api_hash_set"] = True
            self.cfg["api_hash_masked"] = "••••••••" + changes["api_hash"][-4:]
        for key in ("api_id", "output_dir", "session", "connections", "comments_limit"):
            if key in changes:
                self.cfg[key] = changes[key]
        if "proxy" in changes:
            proxy = str(changes["proxy"]).strip()
            self.cfg["proxy_set"] = bool(proxy)
            self.cfg["proxy_enabled"] = bool(proxy)
            self.cfg["proxy_masked"] = proxy
        return self.public_config()

    async def send_code(self, phone):
        self.calls.append(("send_code", phone))
        if phone.replace(" ", "") == "+8613800138000":
            self.pending_phone = phone
            return {"sent": True, "authorized": False, "phone": phone, "timeout": 60}
        raise ValueError("手机号格式无效")

    async def verify_code(self, code):
        self.calls.append(("verify_code", code))
        if code == "NEED2FA":
            self.password_required = True
            self.pending_phone = None
            return {"authorized": False, "password_required": True, "user": None}
        if code == "12345":
            self.authorized = True
            return {"authorized": True, "password_required": False, "user": self.user}
        raise ValueError("验证码不正确，请检查后重试")

    async def verify_password(self, password):
        self.calls.append(("verify_password", password))
        if password != "secret":
            raise ValueError("两步验证密码不正确")
        self.password_required = False
        self.authorized = True
        return {"authorized": True, "password_required": False, "user": self.user}

    async def logout(self):
        self.calls.append(("logout",))
        self.authorized = False
        self.user = None
        return await self.status()

    async def list_chats(
        self,
        *,
        keyword="",
        chat_type=None,
        page=1,
        page_size=20,
        include_archived=True,
        refresh=False,
    ):
        self.calls.append(
            (
                "list_chats",
                {
                    "keyword": keyword,
                    "chat_type": chat_type,
                    "page": page,
                    "page_size": page_size,
                    "include_archived": include_archived,
                    "refresh": refresh,
                },
            )
        )
        items = list(self.chats)
        if not include_archived:
            items = [c for c in items if not c["archived"]]
        if chat_type:
            items = [c for c in items if c["chat_type"] == chat_type]
        if keyword:
            tokens = [t.lower() for t in keyword.split() if t]
            items = [
                c
                for c in items
                if all(
                    token in f"{c['title']} {c['username'] or ''} {c['id']}".lower()
                    for token in tokens
                )
            ]
        total = len(items)
        pages = (total + page_size - 1) // page_size if total else 0
        start = (page - 1) * page_size
        return {
            "items": items[start : start + page_size],
            "page": page,
            "pages": pages,
            "total": total,
            "page_size": page_size,
            "all_total": len(self.chats),
            "keyword_total": len(items),
            "archived_count": sum(1 for c in self.chats if c["archived"]),
            "type_counts": {
                "channel": 2,
                "supergroup": 1,
            },
            "keyword": keyword,
            "chat_type": chat_type,
            "include_archived": include_archived,
        }

    async def list_messages(self, chat_id, *, offset_id=0, limit=20):
        self.calls.append(
            ("list_messages", {"chat_id": chat_id, "offset_id": offset_id, "limit": limit})
        )
        items = sorted(self.messages, key=lambda m: m["id"], reverse=True)
        if offset_id:
            items = [m for m in items if m["id"] < offset_id]
        has_more = len(items) > limit
        items = items[:limit]
        return {
            "chat": {
                "id": int(chat_id) if str(chat_id).lstrip("-").isdigit() else 0,
                "title": "Tech News",
                "chat_type": "channel",
                "chat_type_label": "频道",
                "username": "technews",
                "has_photo": True,
                "photo_id": "555",
            },
            "items": items,
            "has_more": has_more,
            "next_offset_id": items[-1]["id"] if (items and has_more) else None,
            "offset_id": offset_id,
            "limit": limit,
        }

    async def get_messages_around(
        self, chat_id, *, message_id=None, date=None, limit=20
    ):
        self.calls.append(
            (
                "get_messages_around",
                {
                    "chat_id": chat_id,
                    "message_id": message_id,
                    "date": date,
                    "limit": limit,
                },
            )
        )
        if message_id is None and not date:
            raise ValueError("请提供 message_id 或 date 之一")
        if message_id is not None and date:
            raise ValueError("message_id 与 date 只能提供一个")
        items = sorted(self.messages, key=lambda m: m["id"], reverse=True)
        anchor = items[0]["id"] if items else None
        return {
            "chat": {
                "id": int(chat_id) if str(chat_id).lstrip("-").isdigit() else 0,
                "title": "Tech News",
                "chat_type": "channel",
                "chat_type_label": "频道",
                "username": "technews",
                "has_photo": True,
                "photo_id": "555",
            },
            "items": items,
            "anchor_id": anchor,
            "anchor_found": True,
            "anchor_source": "message" if message_id is not None else "date",
            "requested_message_id": message_id,
            "requested_date": date,
            "has_newer": True,
            "has_older": True,
            "newest_id": items[0]["id"] if items else None,
            "oldest_id": items[-1]["id"] if items else None,
            "limit": limit,
        }

    async def list_messages_newer(self, chat_id, *, after_id, limit=20):
        self.calls.append(
            (
                "list_messages_newer",
                {"chat_id": chat_id, "after_id": after_id, "limit": limit},
            )
        )
        items = sorted(
            (m for m in self.messages if m["id"] > after_id),
            key=lambda m: m["id"],
            reverse=True,
        )
        has_newer = len(items) > limit
        items = items[:limit]
        return {
            "chat": {
                "id": int(chat_id) if str(chat_id).lstrip("-").isdigit() else 0,
                "title": "Tech News",
                "chat_type": "channel",
                "chat_type_label": "频道",
                "username": "technews",
                "has_photo": True,
                "photo_id": "555",
            },
            "items": items,
            "has_newer": has_newer,
            "newest_id": items[0]["id"] if items else after_id,
            "after_id": after_id,
            "limit": limit,
        }

    async def resolve_message_link(self, target):
        self.calls.append(("resolve_message_link", target))
        from tgmsg.links import parse_target

        parsed = parse_target(target)
        chat_id = parsed.chat if isinstance(parsed.chat, int) else -100111
        return {
            "chat": {
                "id": chat_id,
                "title": "Tech News",
                "chat_type": "channel",
                "chat_type_label": "频道",
                "username": "technews",
                "has_photo": True,
                "photo_id": "555",
            },
            "message_id": parsed.message_id,
            "topic_id": parsed.topic_id,
        }

    async def get_chat_avatar(self, chat_id):
        self.calls.append(("get_chat_avatar", chat_id))
        if self.avatar_bytes is None:
            return None
        return self.avatar_bytes, "image/jpeg"

    async def get_message_thumbnail(self, chat_id, message_id):
        self.calls.append(("get_message_thumbnail", chat_id, message_id))
        if self.thumbnail_bytes is None:
            return None
        return self.thumbnail_bytes, "image/jpeg"

    async def download_message(self, target, output_dir, **kwargs):
        progress_callback = kwargs.get("progress_callback")
        self.calls.append(
            (
                "download",
                {
                    "target": target,
                    "output_dir": output_dir,
                    **{k: v for k, v in kwargs.items() if k != "progress_callback"},
                },
            )
        )
        base = Path(output_dir) / "testchat" / str(target.message_id)
        base.mkdir(parents=True, exist_ok=True)
        if progress_callback:
            progress_callback(
                {
                    "file_name": "clip_720p.mp4",
                    "message_id": target.message_id,
                    "current": 0,
                    "total": 100,
                }
            )
        if self.block is not None:
            await asyncio.to_thread(self.block.wait, 5)
        if self.fail:
            raise RuntimeError("download exploded")
        if progress_callback:
            progress_callback(
                {
                    "file_name": "clip_720p.mp4",
                    "message_id": target.message_id,
                    "current": 50,
                    "total": 100,
                }
            )
        await asyncio.sleep(0)
        files = []
        if not kwargs.get("no_media"):
            media_dir = base / "media" / str(target.message_id)
            media_dir.mkdir(parents=True, exist_ok=True)
            (media_dir / "clip_720p.mp4").write_bytes(b"video-bytes")
            files.append(f"media/{target.message_id}/clip_720p.mp4")
        meta = {
            "id": target.message_id,
            "chat_title": "Test Chat",
            "text": "hello world",
            "media": {"file_name": "clip_720p.mp4"},
            "downloaded_files": files,
        }
        (base / "message.json").write_text(
            json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        (base / "message.txt").write_text("hello world\n", encoding="utf-8")
        if kwargs.get("comments"):
            (base / "comments.json").write_text("[]\n", encoding="utf-8")
            (base / "comments.txt").write_text("comments\n", encoding="utf-8")
        if progress_callback:
            progress_callback(
                {
                    "file_name": "clip_720p.mp4",
                    "message_id": target.message_id,
                    "current": 100,
                    "total": 100,
                }
            )
        return {
            "chat_title": "Test Chat",
            "chat_id": -1001,
            "message_id": target.message_id,
            "message_ids": [target.message_id],
            "output_dir": str(base),
            "files": files,
            "comments_count": 0,
            "metadata": meta,
        }

    async def close(self):
        self.calls.append(("close",))


class WebApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name)
        settings = WebSettings(
            data_dir=base,
            config_path=base / "config.yaml",
            open_browser=False,
        )
        self.gateway = ApiFakeGateway(self.tmp.name)
        self.manager = DownloadTaskManager(self.gateway, base / "history.json")
        app = create_app(settings, gateway=self.gateway, tasks=self.manager)
        self.client = TestClient(app, base_url="http://127.0.0.1")
        self.client.__enter__()
        self.addCleanup(self._close_client)

    def _close_client(self):
        self.client.__exit__(None, None, None)

    def _wait_terminal(self, task_id, timeout=5.0):
        deadline = time.time() + timeout
        last = None
        while time.time() < deadline:
            response = self.client.get(f"/api/tasks/{task_id}")
            self.assertEqual(response.status_code, 200)
            last = response.json()
            if last["status"] in ("completed", "failed", "cancelled"):
                return last
            time.sleep(0.02)
        self.fail(f"task did not finish: {last}")

    def test_health_status_and_spa_fallback(self):
        health = self.client.get("/api/health")
        self.assertEqual(health.status_code, 200)
        self.assertEqual(health.json(), {"ok": True, "version": __version__})

        status = self.client.get("/api/status").json()
        self.assertTrue(status["configured"])
        self.assertTrue(status["authorized"])
        self.assertEqual(status["user"]["username"], "tester")
        self.assertEqual(status["version"], __version__)
        self.assertEqual(status["active_tasks"], 0)

        missing = self.client.get("/api/does-not-exist")
        self.assertEqual(missing.status_code, 404)
        self.assertEqual(missing.json()["detail"], "API 路由不存在")

        root = self.client.get("/")
        self.assertIn(root.status_code, (200, 503))
        self.assertIn("text/html", root.headers["content-type"])
        deep = self.client.get("/chats/-100111")
        self.assertIn(deep.status_code, (200, 503))
        self.assertIn("text/html", deep.headers["content-type"])

    def test_config_get_and_put(self):
        response = self.client.get("/api/config")
        self.assertEqual(response.status_code, 200)
        config = response.json()["config"]
        self.assertTrue(config["api_hash_set"])
        self.assertNotIn("api_hash", config)
        self.assertEqual(config["proxy_masked"], "socks5://127.0.0.1:7897")
        self.assertTrue(config["proxy_enabled"])

        response = self.client.put(
            "/api/config",
            json={
                "api_id": 654321,
                "api_hash": "newhash1234",
                "proxy": "http://127.0.0.1:8080",
                "connections": 4,
            },
        )
        self.assertEqual(response.status_code, 200)
        config = response.json()["config"]
        self.assertEqual(config["api_id"], 654321)
        self.assertEqual(config["proxy_masked"], "http://127.0.0.1:8080")
        self.assertEqual(config["connections"], 4)
        self.assertEqual(config["api_hash_masked"], "••••••••1234")
        call = [c for c in self.gateway.calls if c[0] == "update_config"][-1]
        self.assertEqual(call[1]["api_hash"], "newhash1234")
        self.assertEqual(call[1]["proxy"], "http://127.0.0.1:8080")

    def test_auth_endpoints(self):
        self.gateway.authorized = False
        self.gateway.user = None

        sent = self.client.post("/api/auth/send-code", json={"phone": "+8613800138000"})
        self.assertEqual(sent.status_code, 200)
        self.assertTrue(sent.json()["sent"])
        self.assertEqual(sent.json()["phone"], "+8613800138000")

        bad_phone = self.client.post("/api/auth/send-code", json={"phone": "123"})
        self.assertEqual(bad_phone.status_code, 400)
        self.assertIn("手机号格式无效", bad_phone.json()["detail"])

        bad_code = self.client.post("/api/auth/verify-code", json={"code": "00000"})
        self.assertEqual(bad_code.status_code, 400)

        twofa = self.client.post("/api/auth/verify-code", json={"code": "NEED2FA"})
        self.assertEqual(twofa.status_code, 200)
        self.assertTrue(twofa.json()["password_required"])
        self.assertTrue(self.client.get("/api/status").json()["password_required"])

        wrong_pw = self.client.post("/api/auth/verify-password", json={"password": "nope"})
        self.assertEqual(wrong_pw.status_code, 400)

        ok_pw = self.client.post("/api/auth/verify-password", json={"password": "secret"})
        self.assertEqual(ok_pw.status_code, 200)
        self.assertTrue(ok_pw.json()["authorized"])
        self.assertTrue(self.client.get("/api/status").json()["authorized"])

        logged_out = self.client.post("/api/auth/logout")
        self.assertEqual(logged_out.status_code, 200)
        self.assertFalse(logged_out.json()["authorized"])

    def test_chats_and_messages_endpoints(self):
        response = self.client.get(
            "/api/chats?keyword=python&type=supergroup&page=1&page_size=10&include_archived=false&refresh=true"
        )
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["total"], 1)
        self.assertEqual(data["items"][0]["id"], -100222)
        call = [c for c in self.gateway.calls if c[0] == "list_chats"][-1]
        self.assertEqual(
            call[1],
            {
                "keyword": "python",
                "chat_type": "supergroup",
                "page": 1,
                "page_size": 10,
                "include_archived": False,
                "refresh": True,
            },
        )

        bad = self.client.get("/api/chats?page=0")
        self.assertEqual(bad.status_code, 422)

        messages = self.client.get("/api/chats/-100111/messages?offset_id=0&limit=2")
        self.assertEqual(messages.status_code, 200)
        payload = messages.json()
        self.assertEqual([m["id"] for m in payload["items"]], [105, 104])
        self.assertTrue(payload["has_more"])
        self.assertEqual(payload["next_offset_id"], 104)
        call = [c for c in self.gateway.calls if c[0] == "list_messages"][-1]
        self.assertEqual(call[1], {"chat_id": "-100111", "offset_id": 0, "limit": 2})

        bad_limit = self.client.get("/api/chats/-100111/messages?limit=0")
        self.assertEqual(bad_limit.status_code, 422)

        around = self.client.get(
            "/api/chats/-100111/messages/around?message_id=104&limit=2"
        )
        self.assertEqual(around.status_code, 200)
        around_payload = around.json()
        self.assertEqual(around_payload["anchor_id"], 105)
        call = [c for c in self.gateway.calls if c[0] == "get_messages_around"][-1]
        self.assertEqual(
            call[1],
            {"chat_id": "-100111", "message_id": 104, "date": None, "limit": 2},
        )

        around_date = self.client.get(
            "/api/chats/-100111/messages/around?date=2026-01-01%2008:00&limit=3"
        )
        self.assertEqual(around_date.status_code, 200)
        call = [c for c in self.gateway.calls if c[0] == "get_messages_around"][-1]
        self.assertEqual(call[1]["date"], "2026-01-01 08:00")

        missing_anchor = self.client.get("/api/chats/-100111/messages/around")
        self.assertEqual(missing_anchor.status_code, 400)
        both_anchor = self.client.get(
            "/api/chats/-100111/messages/around?message_id=104&date=2026-01-01"
        )
        self.assertEqual(both_anchor.status_code, 400)
        bad_anchor_limit = self.client.get(
            "/api/chats/-100111/messages/around?message_id=104&limit=0"
        )
        self.assertEqual(bad_anchor_limit.status_code, 422)

        newer = self.client.get(
            "/api/chats/-100111/messages/newer?after_id=104&limit=2"
        )
        self.assertEqual(newer.status_code, 200)
        self.assertEqual([m["id"] for m in newer.json()["items"]], [105])
        call = [c for c in self.gateway.calls if c[0] == "list_messages_newer"][-1]
        self.assertEqual(
            call[1], {"chat_id": "-100111", "after_id": 104, "limit": 2}
        )
        self.assertEqual(
            self.client.get("/api/chats/-100111/messages/newer").status_code, 422
        )
        self.assertEqual(
            self.client.get(
                "/api/chats/-100111/messages/newer?after_id=0"
            ).status_code,
            422,
        )

        resolved = self.client.post(
            "/api/resolve-link",
            json={"target": "https://t.me/technews/104"},
        )
        self.assertEqual(resolved.status_code, 200)
        resolved_payload = resolved.json()
        self.assertEqual(resolved_payload["chat"]["id"], -100111)
        self.assertEqual(resolved_payload["message_id"], 104)
        empty_link = self.client.post("/api/resolve-link", json={"target": "  "})
        self.assertEqual(empty_link.status_code, 400)
        bad_link = self.client.post("/api/resolve-link", json={"target": "hello"})
        self.assertEqual(bad_link.status_code, 400)

    def test_chat_avatar_and_message_thumbnail_endpoints(self):
        chat_list = self.client.get("/api/chats").json()
        self.assertTrue(chat_list["items"][0]["has_photo"])
        self.assertEqual(chat_list["items"][0]["photo_id"], "555")

        avatar = self.client.get("/api/chats/-100111/avatar?v=555")
        self.assertEqual(avatar.status_code, 200)
        self.assertEqual(avatar.content, self.gateway.avatar_bytes)
        self.assertEqual(avatar.headers["content-type"], "image/jpeg")
        self.assertEqual(avatar.headers["cache-control"], "private, max-age=3600")
        self.assertEqual(avatar.headers["x-content-type-options"], "nosniff")
        self.assertIn("sandbox", avatar.headers["content-security-policy"])
        self.assertIn(("get_chat_avatar", "-100111"), self.gateway.calls)

        thumb = self.client.get("/api/chats/-100111/messages/105/thumbnail?v=501")
        self.assertEqual(thumb.status_code, 200)
        self.assertEqual(thumb.content, self.gateway.thumbnail_bytes)
        self.assertEqual(thumb.headers["content-type"], "image/jpeg")
        self.assertEqual(thumb.headers["cache-control"], "private, max-age=3600")
        self.assertIn(
            ("get_message_thumbnail", "-100111", 105), self.gateway.calls
        )

        self.assertEqual(
            self.client.get("/api/chats/-100111/messages/0/thumbnail").status_code, 404
        )

        self.gateway.avatar_bytes = None
        self.gateway.thumbnail_bytes = None
        missing_avatar = self.client.get("/api/chats/-100111/avatar")
        self.assertEqual(missing_avatar.status_code, 404)
        self.assertEqual(missing_avatar.headers["cache-control"], "no-store")
        self.assertIn("头像", missing_avatar.json()["detail"])
        missing_thumb = self.client.get("/api/chats/-100111/messages/105/thumbnail")
        self.assertEqual(missing_thumb.status_code, 404)
        self.assertEqual(missing_thumb.headers["cache-control"], "no-store")
        self.assertIn("缩略图", missing_thumb.json()["detail"])

        evil = self.client.get(
            "/api/chats/-100111/avatar", headers={"host": "evil.example"}
        )
        self.assertEqual(evil.status_code, 403)
        cross_site = self.client.get(
            "/api/chats/-100111/messages/105/thumbnail",
            headers={"sec-fetch-site": "cross-site"},
        )
        self.assertEqual(cross_site.status_code, 403)

    def test_download_by_link_artifacts_files_and_sse(self):
        response = self.client.post(
            "/api/downloads",
            json={
                "target": "https://t.me/testchat/100",
                "quality": "720p",
                "comments": True,
                "comments_limit": 7,
            },
        )
        self.assertEqual(response.status_code, 202)
        created = response.json()
        self.assertEqual(created["request"]["message_id"], 100)
        self.assertEqual(created["request"]["quality"], "720p")

        task = self._wait_terminal(created["id"])
        self.assertEqual(task["status"], "completed")
        self.assertEqual(task["result"]["chat_title"], "Test Chat")
        self.assertEqual(task["result"]["metadata"]["text"], "hello world")
        artifacts = {a["path"]: a for a in task["result"]["artifacts"]}
        self.assertIn("media/100/clip_720p.mp4", artifacts)
        self.assertIn("message.json", artifacts)
        self.assertIn("comments.json", artifacts)

        download_call = [c for c in self.gateway.calls if c[0] == "download"][-1][1]
        self.assertEqual(download_call["target"].chat, "testchat")
        self.assertEqual(download_call["target"].message_id, 100)
        self.assertTrue(download_call["comments"])
        self.assertEqual(download_call["comments_limit"], 7)
        # 未显式指定 album 时默认自动下载同组相册
        self.assertTrue(download_call["album"])
        self.assertEqual(download_call["quality"], "720p")

        media_url = artifacts["media/100/clip_720p.mp4"]["url"]
        media = self.client.get(media_url)
        self.assertEqual(media.status_code, 200)
        self.assertEqual(media.content, b"video-bytes")
        self.assertIn("attachment", media.headers["content-disposition"])
        inline = self.client.get(media_url + "?inline=1")
        self.assertEqual(inline.status_code, 200)
        self.assertIn("inline", inline.headers["content-disposition"])
        self.assertTrue(inline.headers["content-type"].startswith("video/"))
        self.assertIn("sandbox", inline.headers["content-security-policy"])
        self.assertEqual(inline.headers["x-content-type-options"], "nosniff")

        meta_file = self.client.get(artifacts["message.json"]["url"])
        self.assertEqual(meta_file.status_code, 200)
        self.assertEqual(json.loads(meta_file.text)["text"], "hello world")
        self.assertTrue(meta_file.headers["content-type"].startswith("application/json"))
        # 非白名单 MIME 即使带 inline=1 也只能下载
        meta_inline = self.client.get(artifacts["message.json"]["url"] + "?inline=1")
        self.assertEqual(meta_inline.status_code, 200)
        self.assertIn("attachment", meta_inline.headers["content-disposition"])
        self.assertNotIn("inline", meta_inline.headers["content-disposition"])

        sse = self.client.get(f"/api/tasks/{created['id']}/events")
        self.assertEqual(sse.status_code, 200)
        self.assertTrue(sse.headers["content-type"].startswith("text/event-stream"))
        lines = [line for line in sse.text.splitlines() if line.startswith("data: ")]
        self.assertGreaterEqual(len(lines), 1)
        streamed = json.loads(lines[-1][len("data: ") :])
        self.assertEqual(streamed["id"], created["id"])
        self.assertEqual(streamed["status"], "completed")

        listed = self.client.get("/api/tasks").json()["tasks"]
        self.assertEqual(listed[0]["id"], created["id"])

    def test_mark_export_deletes_media_and_persists_flags(self):
        response = self.client.post(
            "/api/downloads", json={"target": "https://t.me/testchat/100"}
        )
        task_id = response.json()["id"]
        task = self._wait_terminal(task_id)
        artifacts = {a["path"]: a for a in task["result"]["artifacts"]}
        media = artifacts["media/100/clip_720p.mp4"]
        self.assertFalse(media["exported"])
        self.assertTrue(media["previewable"])
        output_dir = Path(task["result"]["output_dir"])

        payload = {
            "items": [
                {
                    "path": "media/100/clip_720p.mp4",
                    "location": "Movies/tgmsgdown/Test Chat/100/clip_720p.mp4",
                },
                {"path": "../secret.txt", "location": "escape"},
                {
                    "path": "message.json",
                    "location": "Download/tgmsgdown/Test Chat/100/message.json",
                },
            ]
        }
        marked = self.client.post(f"/api/tasks/{task_id}/exports", json=payload)
        self.assertEqual(marked.status_code, 200)
        updated = {a["path"]: a for a in marked.json()["result"]["artifacts"]}
        self.assertTrue(updated["media/100/clip_720p.mp4"]["exported"])
        self.assertFalse(updated["media/100/clip_720p.mp4"]["previewable"])
        self.assertEqual(
            updated["media/100/clip_720p.mp4"]["exported_to"],
            "Movies/tgmsgdown/Test Chat/100/clip_720p.mp4",
        )
        # Metadata export locations are recorded, but private metadata files are kept.
        self.assertTrue(updated["message.json"].get("exported", False))
        self.assertEqual(
            updated["message.json"].get("exported_to"),
            "Download/tgmsgdown/Test Chat/100/message.json",
        )
        self.assertFalse((output_dir / "media/100/clip_720p.mp4").exists())
        self.assertTrue((output_dir / "message.json").is_file())
        self.assertEqual(
            self.client.get(f"/api/tasks/{task_id}/files/media/100/clip_720p.mp4").status_code,
            404,
        )
        self.assertEqual(
            self.client.get(f"/api/tasks/{task_id}/files/message.json").status_code, 200
        )

        again = self.client.post(f"/api/tasks/{task_id}/exports", json=payload)
        self.assertEqual(again.status_code, 200)
        self.assertEqual(self.client.post("/api/tasks/nope/exports", json=payload).status_code, 404)

        history = json.loads((Path(self.tmp.name) / "history.json").read_text(encoding="utf-8"))
        saved = next(t for t in history["tasks"] if t["id"] == task_id)
        saved_artifacts = {a["path"]: a for a in saved["result"]["artifacts"]}
        self.assertTrue(saved_artifacts["media/100/clip_720p.mp4"]["exported"])

    def test_history_export_and_import(self):
        response = self.client.post(
            "/api/downloads", json={"target": "https://t.me/testchat/100"}
        )
        task_id = response.json()["id"]
        task = self._wait_terminal(task_id)

        exported = self.client.get("/api/history/export")
        self.assertEqual(exported.status_code, 200)
        self.assertIn("attachment", exported.headers["content-disposition"])
        self.assertIn("tgmsg-history-", exported.headers["content-disposition"])
        payload = exported.json()
        self.assertEqual(payload["format"], "tgmsg-download-history")
        self.assertEqual(payload["version"], 1)
        self.assertEqual(payload["task_count"], 1)
        self.assertEqual(payload["tasks"][0]["id"], task_id)
        self.assertEqual(payload["tasks"][0]["result"]["message_id"], 100)
        self.assertEqual(self.client.get("/api/tasks?limit=0").json()["tasks"][0]["id"], task_id)

        duplicate = self.client.post("/api/history/import", json=payload)
        self.assertEqual(duplicate.status_code, 200)
        self.assertEqual(duplicate.json()["imported"], 0)
        self.assertEqual(duplicate.json()["duplicates"], 1)

        extra = {
            "id": "history0001",
            "status": "failed",
            "created_at": "2026-01-01T00:00:00+00:00",
            "finished_at": "2026-01-01T00:00:01+00:00",
            "request": {"target": "chat/1", "message_id": 1},
            "logs": [],
            "error": "demo failure",
        }
        imported = self.client.post(
            "/api/history/import",
            json={"format": "tgmsg-download-history", "version": 1, "tasks": [extra]},
        )
        self.assertEqual(imported.status_code, 200)
        self.assertEqual(imported.json()["imported"], 1)
        self.assertEqual(imported.json()["total"], 2)
        self.assertEqual(
            self.client.get("/api/tasks/history0001").json()["error"], "demo failure"
        )
        listed = self.client.get("/api/tasks?limit=0").json()["tasks"]
        self.assertEqual(len(listed), 2)

        replaced = self.client.post(
            "/api/history/import?mode=replace",
            json={"tasks": [extra]},
        )
        self.assertEqual(replaced.status_code, 200)
        self.assertEqual(replaced.json()["total"], 1)
        self.assertEqual(
            self.client.get("/api/tasks?limit=0").json()["tasks"][0]["id"],
            "history0001",
        )
        # 被替换的任务不再存在
        self.assertEqual(self.client.get(f"/api/tasks/{task_id}").status_code, 404)

        bad_json = self.client.post(
            "/api/history/import",
            content=b"{not json",
            headers={"Content-Type": "application/json"},
        )
        self.assertEqual(bad_json.status_code, 400)
        bad_format = self.client.post(
            "/api/history/import", json={"format": "other", "tasks": []}
        )
        self.assertEqual(bad_format.status_code, 400)
        bad_mode = self.client.post("/api/history/import?mode=other", json={"tasks": []})
        self.assertEqual(bad_mode.status_code, 400)

    def test_history_delete_records_and_optional_files(self):
        first_id = self.client.post(
            "/api/downloads", json={"target": "https://t.me/testchat/100"}
        ).json()["id"]
        second_id = self.client.post(
            "/api/downloads", json={"target": "https://t.me/testchat/101"}
        ).json()["id"]
        first = self._wait_terminal(first_id)
        second = self._wait_terminal(second_id)
        dir1 = Path(first["result"]["output_dir"])
        dir2 = Path(second["result"]["output_dir"])
        location = "Movies/tgmsgdown/Test Chat/101/clip_720p.mp4"
        marked = self.client.post(
            f"/api/tasks/{second_id}/exports",
            json={"items": [{"path": "media/101/clip_720p.mp4", "location": location}]},
        )
        self.assertEqual(marked.status_code, 200)

        # 仅删除记录，保留私有文件
        response = self.client.post(
            "/api/history/delete",
            json={"task_ids": [first_id], "delete_files": False},
        )
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["deleted"], [first_id])
        self.assertEqual(payload["missing"], [])
        self.assertEqual(payload["exported_locations"], [])
        self.assertFalse(payload["delete_files"])
        self.assertTrue(dir1.is_dir())
        self.assertEqual(self.client.get(f"/api/tasks/{first_id}").status_code, 404)

        # 删除记录并删除内容与收集已导出位置
        response = self.client.post(
            "/api/history/delete",
            json={"task_ids": [second_id], "delete_files": True},
        )
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["deleted"], [second_id])
        self.assertEqual(payload["exported_locations"], [location])
        self.assertFalse(dir2.exists())
        self.assertEqual(payload["total"], 0)
        self.assertEqual(self.client.get("/api/tasks?limit=0").json()["tasks"], [])

        missing = self.client.post(
            "/api/history/delete", json={"task_ids": ["nope", second_id]}
        )
        self.assertEqual(missing.status_code, 200)
        self.assertEqual(missing.json()["deleted"], [])
        self.assertEqual(missing.json()["missing"], ["nope", second_id])
        self.assertEqual(
            self.client.post("/api/history/delete", json={"task_ids": []}).status_code,
            400,
        )

    def test_download_by_chat_and_validation(self):
        response = self.client.post(
            "/api/downloads",
            json={"chat": "-100123", "message_id": 55, "no_media": True, "album": True},
        )
        self.assertEqual(response.status_code, 202)
        task = self._wait_terminal(response.json()["id"])
        self.assertEqual(task["status"], "completed")
        download_call = [c for c in self.gateway.calls if c[0] == "download"][-1][1]
        self.assertEqual(download_call["target"].chat, -100123)
        self.assertEqual(download_call["target"].message_id, 55)
        self.assertTrue(download_call["no_media"])
        self.assertTrue(download_call["album"])
        artifacts = {a["path"] for a in task["result"]["artifacts"]}
        self.assertIn("message.json", artifacts)
        self.assertNotIn("media/55/clip_720p.mp4", artifacts)

        missing = self.client.post("/api/downloads", json={})
        self.assertEqual(missing.status_code, 422)
        missing_id = self.client.post("/api/downloads", json={"chat": "-100123"})
        self.assertEqual(missing_id.status_code, 400)
        bad_target = self.client.post("/api/downloads", json={"target": "nonsense"})
        self.assertEqual(bad_target.status_code, 400)
        bad_limit = self.client.post(
            "/api/downloads",
            json={"target": "https://t.me/testchat/1", "comments_limit": -1},
        )
        self.assertEqual(bad_limit.status_code, 400)
        link_with_id = self.client.post(
            "/api/downloads",
            json={"target": "https://t.me/testchat/1", "message_id": 2},
        )
        self.assertEqual(link_with_id.status_code, 400)

    def test_download_album_can_be_explicitly_disabled(self):
        response = self.client.post(
            "/api/downloads",
            json={"target": "https://t.me/testchat/100", "album": False},
        )
        self.assertEqual(response.status_code, 202)
        task = self._wait_terminal(response.json()["id"])
        self.assertEqual(task["status"], "completed")
        download_call = [c for c in self.gateway.calls if c[0] == "download"][-1][1]
        self.assertFalse(download_call["album"])

    def test_failed_task_and_error_responses(self):
        self.gateway.fail = True
        response = self.client.post(
            "/api/downloads", json={"target": "https://t.me/testchat/7"}
        )
        task_id = response.json()["id"]
        task = self._wait_terminal(task_id)
        self.assertEqual(task["status"], "failed")
        self.assertIn("download exploded", task["error"])
        self.assertTrue(any("下载失败" in log["message"] for log in task["logs"]))

        cancel = self.client.delete(f"/api/tasks/{task_id}")
        self.assertEqual(cancel.status_code, 409)
        files = self.client.get(f"/api/tasks/{task_id}/files/message.json")
        self.assertEqual(files.status_code, 404)
        self.assertEqual(self.client.delete("/api/tasks/nope").status_code, 404)
        self.assertEqual(self.client.get("/api/tasks/nope").status_code, 404)
        self.assertEqual(self.client.get("/api/tasks/nope/events").status_code, 404)
        self.assertEqual(self.client.delete("/api/tasks").status_code, 405)

    def test_file_path_traversal_is_rejected(self):
        response = self.client.post(
            "/api/downloads", json={"target": "https://t.me/testchat/100"}
        )
        task_id = response.json()["id"]
        self._wait_terminal(task_id)
        secret = Path(self.tmp.name) / "secret.txt"
        secret.write_text("top secret", encoding="utf-8")

        for path in (
            f"/api/tasks/{task_id}/files/%2e%2e/%2e%2e/%2e%2e/secret.txt",
            f"/api/tasks/{task_id}/files/..%2F..%2F..%2Fsecret.txt",
            f"/api/tasks/{task_id}/files/%2e%2e/%2e%2e/%2e%2e/%2e%2e/secret.txt",
        ):
            response = self.client.get(path)
            self.assertEqual(response.status_code, 404, path)
            self.assertNotIn("top secret", response.text)

        missing = self.client.get(f"/api/tasks/{task_id}/files/nope.txt")
        self.assertEqual(missing.status_code, 404)

    def test_active_task_blocks_config_changes(self):
        self.gateway.block = threading.Event()
        response = self.client.post(
            "/api/downloads", json={"target": "https://t.me/testchat/88"}
        )
        self.assertEqual(response.status_code, 202)
        task_id = response.json()["id"]

        deadline = time.time() + 3
        while time.time() < deadline:
            task = self.client.get(f"/api/tasks/{task_id}").json()
            if task["status"] == "running":
                break
            time.sleep(0.02)
        self.assertEqual(task["status"], "running")
        self.assertGreaterEqual(self.client.get("/api/status").json()["active_tasks"], 1)

        blocked = self.client.put("/api/config", json={"proxy": ""})
        self.assertEqual(blocked.status_code, 409)
        self.assertIn("正在进行的下载任务", blocked.json()["detail"])

        self.gateway.block.set()
        done = self._wait_terminal(task_id)
        self.assertEqual(done["status"], "completed")

        allowed = self.client.put("/api/config", json={"proxy": ""})
        self.assertEqual(allowed.status_code, 200)
        self.assertFalse(allowed.json()["config"]["proxy_enabled"])
        self.assertEqual(allowed.json()["config"]["proxy_masked"], "")

    def test_local_host_and_origin_guard(self):
        evil_host = self.client.get("/api/health", headers={"host": "evil.example"})
        self.assertEqual(evil_host.status_code, 403)
        self.assertIn("Host", evil_host.json()["detail"])

        evil_origin = self.client.put(
            "/api/config",
            json={"proxy": ""},
            headers={"origin": "http://evil.example"},
        )
        self.assertEqual(evil_origin.status_code, 403)
        self.assertIn("Origin", evil_origin.json()["detail"])

        cross_site = self.client.post(
            "/api/auth/logout", headers={"sec-fetch-site": "cross-site"}
        )
        self.assertEqual(cross_site.status_code, 403)

        null_origin = self.client.post(
            "/api/auth/logout", headers={"origin": "null"}
        )
        self.assertEqual(null_origin.status_code, 403)

        evil_referer = self.client.put(
            "/api/config",
            json={"proxy": ""},
            headers={"referer": "http://evil.example/page"},
        )
        self.assertEqual(evil_referer.status_code, 403)

        same_origin = self.client.put(
            "/api/config",
            json={"proxy": ""},
            headers={
                "origin": "http://127.0.0.1:8899",
                "sec-fetch-site": "same-origin",
                "referer": "http://127.0.0.1:8899/settings",
            },
        )
        self.assertEqual(same_origin.status_code, 200)

        # 没有 Origin/Referer 的本地命令行客户端仍可调用
        response = self.client.get("/api/health")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["x-content-type-options"], "nosniff")
        self.assertEqual(response.headers["x-frame-options"], "DENY")

    def test_html_response_has_csp(self):
        response = self.client.get("/")
        self.assertIn(response.status_code, (200, 503))
        self.assertIn("Content-Security-Policy", response.headers)
        self.assertIn("default-src 'self'", response.headers["Content-Security-Policy"])


if __name__ == "__main__":
    unittest.main()
