import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tgmsg.config import Config, ConfigError, load_config, parse_proxy, validate_config


class ConfigTests(unittest.TestCase):
    def test_load_from_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.yaml"
            path.write_text(
                "api_id: 123\napi_hash: abc\nsession: s\noutput_dir: out\ncomments_limit: 50\nconnections: 12\n",
                encoding="utf-8",
            )
            with mock.patch.dict(os.environ, {}, clear=True):
                config = load_config(str(path))
            self.assertEqual(config.api_id, 123)
            self.assertEqual(config.api_hash, "abc")
            self.assertEqual(config.session, "s")
            self.assertEqual(config.output_dir, "out")
            self.assertEqual(config.comments_limit, 50)
            self.assertEqual(config.connections, 12)
            validate_config(config)

    def test_env_overrides_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.yaml"
            path.write_text("api_id: 1\napi_hash: file_hash\n", encoding="utf-8")
            env = {
                "TG_API_ID": "2",
                "TG_API_HASH": "env_hash",
                "TG_COMMENTS_LIMIT": "7",
                "TG_PROXY": "socks5://127.0.0.1:9999",
                "TG_CONNECTIONS": "16",
            }
            with mock.patch.dict(os.environ, env, clear=True):
                config = load_config(str(path))
            self.assertEqual(config.api_id, 2)
            self.assertEqual(config.api_hash, "env_hash")
            self.assertEqual(config.comments_limit, 7)
            self.assertEqual(config.proxy, "socks5://127.0.0.1:9999")
            self.assertEqual(config.connections, 16)

    def test_null_config_uses_defaults(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.yaml"
            path.write_text("null\n", encoding="utf-8")
            with mock.patch.dict(os.environ, {}, clear=True):
                config = load_config(str(path))
            self.assertEqual(config, Config())
            with self.assertRaises(ConfigError):
                validate_config(config)

    def test_missing_explicit_file(self):
        with self.assertRaises(ConfigError):
            load_config("definitely_missing_config.yaml")

    def test_invalid_types(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.yaml"
            path.write_text("- a\n- b\n", encoding="utf-8")
            with self.assertRaises(ConfigError):
                load_config(str(path))

            path.write_text("api_id: not-a-number\n", encoding="utf-8")
            with mock.patch.dict(os.environ, {}, clear=True):
                with self.assertRaises(ConfigError):
                    load_config(str(path))

    def test_validate_config(self):
        with self.assertRaises(ConfigError):
            validate_config(Config())
        with self.assertRaises(ConfigError):
            validate_config(Config(api_id=1, api_hash="your_api_hash_here"))
        with self.assertRaises(ConfigError):
            validate_config(Config(api_id=1, api_hash="real_hash", connections=21))
        validate_config(Config(api_id=1, api_hash="real_hash"))
        validate_config(Config(api_id=1, api_hash="real_hash", connections=0))

    def test_parse_proxy(self):
        self.assertIsNone(parse_proxy(""))
        self.assertIsNone(parse_proxy("   "))
        self.assertIsNone(parse_proxy(None))
        self.assertEqual(
            parse_proxy("socks5://127.0.0.1:7897"),
            {
                "proxy_type": "socks5",
                "addr": "127.0.0.1",
                "port": 7897,
                "rdns": True,
            },
        )
        self.assertEqual(
            parse_proxy("socks5h://user:p%40ss@127.0.0.1:1080"),
            {
                "proxy_type": "socks5",
                "addr": "127.0.0.1",
                "port": 1080,
                "rdns": True,
                "username": "user",
                "password": "p@ss",
            },
        )
        self.assertEqual(
            parse_proxy("http://127.0.0.1:7890"),
            {
                "proxy_type": "http",
                "addr": "127.0.0.1",
                "port": 7890,
                "rdns": True,
            },
        )
        # 默认端口
        self.assertEqual(parse_proxy("socks5://127.0.0.1")["port"], 1080)
        self.assertEqual(parse_proxy("http://127.0.0.1")["port"], 8080)

    def test_parse_proxy_invalid(self):
        for value in (
            "127.0.0.1:7897",
            "ftp://127.0.0.1:7897",
            "socks5://",
            "socks5://127.0.0.1:not-a-port",
        ):
            with self.subTest(value=value):
                with self.assertRaises(ConfigError):
                    parse_proxy(value)
        with self.assertRaises(ConfigError):
            parse_proxy(12345)


if __name__ == "__main__":
    unittest.main()
