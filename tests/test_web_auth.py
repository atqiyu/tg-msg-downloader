import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

from tgmsg.web.app import create_app
from tgmsg.web.settings import WebSettings, build_settings
from tgmsg.web.tasks import DownloadTaskManager

try:
    from test_web_api import ApiFakeGateway
except ImportError:  # 以 tests.test_web_auth 模块方式运行时
    from tests.test_web_api import ApiFakeGateway


class TokenAuthTests(unittest.TestCase):
    TOKEN = "test-token_0123456789-ABCDEFG"

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name)
        settings = WebSettings(
            data_dir=base,
            config_path=base / "config.yaml",
            open_browser=False,
            auth_token=self.TOKEN,
        )
        self.gateway = ApiFakeGateway(self.tmp.name)
        self.manager = DownloadTaskManager(self.gateway, base / "history.json")
        app = create_app(settings, gateway=self.gateway, tasks=self.manager)
        self.client = TestClient(app, base_url="http://127.0.0.1:18765")
        self.client.__enter__()
        self.addCleanup(self._close)

    def _close(self):
        self.client.__exit__(None, None, None)

    def test_requests_without_token_are_rejected(self):
        for path in ("/", "/api/health", "/api/status", "/assets/app.js", "/chats/-1001"):
            response = self.client.get(path)
            self.assertEqual(response.status_code, 401, path)
            self.assertIn("未授权", response.json()["detail"])
        self.assertEqual(self.client.get("/api/status").headers["cache-control"], "no-store")
        post = self.client.post("/api/auth/logout")
        self.assertEqual(post.status_code, 401)

    def test_query_token_sets_httponly_cookie_and_redirects(self):
        response = self.client.get(f"/?token={self.TOKEN}", follow_redirects=False)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.headers["location"], "/")
        cookie = response.headers["set-cookie"]
        self.assertIn("tgmsg_auth=", cookie)
        self.assertIn("HttpOnly", cookie)
        self.assertIn("SameSite=strict", cookie)
        self.assertIn("Path=/", cookie)
        self.assertEqual(response.headers["cache-control"], "no-store")

        # Cookie 已被保存，后续 API/页面请求无需 URL 再带 token。
        self.assertEqual(self.client.get("/api/status").status_code, 200)
        page = self.client.get("/")
        self.assertIn(page.status_code, (200, 503))
        self.assertEqual(self.client.get("/api/health").json()["ok"], True)

    def test_query_token_redirect_keeps_other_query_parameters(self):
        response = self.client.get(
            f"/chats/-1001?token={self.TOKEN}&message_id=42",
            follow_redirects=False,
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.headers["location"], "/chats/-1001?message_id=42")

    def test_query_token_strips_url_even_with_existing_cookie(self):
        first = self.client.get(f"/?token={self.TOKEN}", follow_redirects=False)
        self.assertEqual(first.status_code, 302)
        again = self.client.get(
            f"/?token={self.TOKEN}&target=https%3A%2F%2Ft.me%2Fx%2F1",
            follow_redirects=False,
        )
        self.assertEqual(again.status_code, 302)
        self.assertEqual(
            again.headers["location"],
            "/?target=https%3A%2F%2Ft.me%2Fx%2F1",
        )
        self.assertIn("HttpOnly", again.headers["set-cookie"])

    def test_invalid_query_token_does_not_set_cookie(self):
        response = self.client.get("/?token=wrong", follow_redirects=False)
        self.assertEqual(response.status_code, 401)
        self.assertNotIn("set-cookie", response.headers)
        self.assertEqual(self.client.get("/api/status").status_code, 401)

    def test_header_token_works_without_cookie_or_csrf_header(self):
        headers = {"X-Tgmsg-Token": self.TOKEN}
        self.assertEqual(self.client.get("/api/status", headers=headers).status_code, 200)
        resolved = self.client.post(
            "/api/resolve-link",
            json={"target": "https://t.me/test/1"},
            headers=headers,
        )
        self.assertEqual(resolved.status_code, 200)
        self.assertEqual(resolved.json()["message_id"], 1)
        # 错误的 header token 仍被拒绝
        bad = self.client.get("/api/status", headers={"X-Tgmsg-Token": "bad"})
        self.assertEqual(bad.status_code, 401)

    def test_cookie_write_requests_require_csrf_header(self):
        login = self.client.get(f"/?token={self.TOKEN}", follow_redirects=False)
        self.assertEqual(login.status_code, 302)
        missing = self.client.post(
            "/api/resolve-link", json={"target": "https://t.me/test/1"}
        )
        self.assertEqual(missing.status_code, 403)
        self.assertIn("防跨站", missing.json()["detail"])
        wrong = self.client.post(
            "/api/resolve-link",
            json={"target": "https://t.me/test/1"},
            headers={"X-Requested-With": "something-else"},
        )
        self.assertEqual(wrong.status_code, 403)
        ok = self.client.post(
            "/api/resolve-link",
            json={"target": "https://t.me/test/1"},
            headers={"X-Requested-With": "tgmsg-web"},
        )
        self.assertEqual(ok.status_code, 200)
        self.assertEqual(ok.json()["message_id"], 1)
        # GET 请求不需要 CSRF header
        self.assertEqual(self.client.get("/api/tasks").status_code, 200)

    def test_cookie_token_does_not_bypass_local_host_guard(self):
        self.client.cookies.set("tgmsg_auth", self.TOKEN)
        evil = self.client.get("/api/status", headers={"host": "evil.example"})
        self.assertEqual(evil.status_code, 403)
        self.assertIn("Host", evil.json()["detail"])

    def test_token_missing_from_config_disables_auth(self):
        base = Path(self.tmp.name)
        settings = WebSettings(
            data_dir=base,
            config_path=base / "config.yaml",
            open_browser=False,
        )
        app = create_app(settings, gateway=self.gateway, tasks=self.manager)
        client = TestClient(app, base_url="http://127.0.0.1")
        with client:
            self.assertEqual(client.get("/api/health").status_code, 200)


class AuthSettingsTests(unittest.TestCase):
    def test_build_settings_reads_auth_token_from_environment(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.dict(os.environ, {"TGMSG_AUTH_TOKEN": "  tok-123  "}):
                settings = build_settings(data_dir=tmp, open_browser=False)
            self.assertEqual(settings.auth_token, "tok-123")

    def test_build_settings_explicit_token_wins_and_blank_means_disabled(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.dict(os.environ, {"TGMSG_AUTH_TOKEN": "env-token"}):
                explicit = build_settings(
                    data_dir=tmp, open_browser=False, auth_token="cli-token"
                )
                blank = build_settings(data_dir=tmp, open_browser=False, auth_token="   ")
            self.assertEqual(explicit.auth_token, "cli-token")
            self.assertIsNone(blank.auth_token)


if __name__ == "__main__":
    unittest.main()
