"""配置加载：支持 config.yaml 与环境变量。"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, fields
from pathlib import Path
from typing import Any, Dict, Optional
from urllib.parse import unquote, urlparse

import yaml


class ConfigError(ValueError):
    """配置缺失或格式错误。"""


@dataclass
class Config:
    api_id: int = 0
    api_hash: str = ""
    session: str = "tgmsg"
    output_dir: str = "output"
    comments_limit: int = 100
    proxy: str = ""
    connections: int = 8


_ENV_MAP = {
    "api_id": "TG_API_ID",
    "api_hash": "TG_API_HASH",
    "session": "TG_SESSION",
    "output_dir": "TG_OUTPUT_DIR",
    "comments_limit": "TG_COMMENTS_LIMIT",
    "proxy": "TG_PROXY",
    "connections": "TG_CONNECTIONS",
}

_PROXY_SCHEMES = {
    "socks5": "socks5",
    "socks5h": "socks5",
    "socks4": "socks4",
    "socks4a": "socks4",
    "http": "http",
    "https": "http",
}


_PROXY_USERINFO_RE = re.compile(r"(?i)([a-z][a-z0-9+.-]*://)[^/@\s]+@")


def redact_proxy_url(value: str) -> str:
    """隐藏代理 URL 里的用户名/密码，避免出现在错误信息或日志中。"""
    return _PROXY_USERINFO_RE.sub(r"\1***@", str(value))


def parse_proxy(proxy: Optional[str]) -> Optional[Dict[str, Any]]:
    """把代理 URL 转换为 Telethon 的 proxy 字典。

    支持 socks5://、socks5h://、socks4://、http://、https://，
    可选用户名密码：socks5://user:pass@127.0.0.1:7897。
    """
    if proxy is None:
        return None
    if not isinstance(proxy, str):
        raise ConfigError(
            "配置项 proxy 必须是字符串 URL，例如 socks5://127.0.0.1:7897"
        )
    raw = proxy.strip()
    if not raw:
        return None

    if "://" not in raw:
        raise ConfigError(
            "proxy 格式应为 socks5://host:port 或 http://host:port，"
            "例如 socks5://127.0.0.1:7897"
        )

    parsed = urlparse(raw)
    scheme = parsed.scheme.lower()
    if scheme not in _PROXY_SCHEMES:
        raise ConfigError(
            f"不支持的代理协议 {scheme!r}，支持 socks5 / socks4 / http"
        )

    host = parsed.hostname
    if not host:
        raise ConfigError(f"proxy 缺少主机地址: {redact_proxy_url(raw)!r}")
    try:
        port = parsed.port
    except ValueError as exc:
        raise ConfigError(f"proxy 端口无效: {redact_proxy_url(raw)!r}") from exc
    if port is None:
        port = 1080 if scheme.startswith("socks") else 8080
    if not (0 < port < 65536):
        raise ConfigError(f"proxy 端口超出范围: {port}")

    result: Dict[str, Any] = {
        "proxy_type": _PROXY_SCHEMES[scheme],
        "addr": host,
        "port": port,
        "rdns": True,
    }
    if parsed.username is not None:
        result["username"] = unquote(parsed.username)
    if parsed.password is not None:
        result["password"] = unquote(parsed.password)
    return result


def _as_int(value, name: str) -> int:
    try:
        return int(value)
    except (TypeError, ValueError) as exc:
        raise ConfigError(f"配置项 {name} 必须是整数: {value!r}") from exc


def apply_env(config: Config) -> Config:
    """用 TG_* 环境变量覆盖配置（原地修改并返回）。"""
    for attr, env_name in _ENV_MAP.items():
        value = os.getenv(env_name)
        if value not in (None, ""):
            if attr in ("api_id", "comments_limit", "connections"):
                value = _as_int(value, env_name)
            setattr(config, attr, value)
    return config


def load_config(path: Optional[str] = None) -> Config:
    """加载配置。

    优先级：环境变量 > 配置文件 > 默认值。
    不指定 path 时，如果当前目录存在 config.yaml 会自动读取。
    """
    config = Config()

    file_path: Optional[Path] = None
    if path:
        file_path = Path(path)
        if not file_path.is_file():
            raise ConfigError(f"配置文件不存在: {file_path}")
    else:
        default_path = Path("config.yaml")
        if default_path.is_file():
            file_path = default_path

    if file_path is not None:
        try:
            data = yaml.safe_load(file_path.read_text(encoding="utf-8"))
        except (OSError, yaml.YAMLError) as exc:
            raise ConfigError(f"读取配置文件失败 {file_path}: {exc}") from exc
        if data is None:
            data = {}
        if not isinstance(data, dict):
            raise ConfigError(f"配置文件格式错误（应为 YAML 映射）: {file_path}")

        for field in fields(Config):
            if field.name in data and data[field.name] is not None:
                value = data[field.name]
                if field.name in ("api_id", "comments_limit", "connections"):
                    value = _as_int(value, field.name)
                else:
                    value = str(value)
                setattr(config, field.name, value)

    apply_env(config)
    return config


def validate_config(config: Config) -> None:
    if not config.api_id or not config.api_hash or config.api_hash == "your_api_hash_here":
        raise ConfigError(
            "缺少 Telegram API 凭证：请复制 config.yaml.example 为 config.yaml 并填写 "
            "api_id/api_hash，或设置环境变量 TG_API_ID 和 TG_API_HASH。"
            "API 凭证可在 https://my.telegram.org/apps 申请。"
        )
    if not config.session:
        raise ConfigError("配置项 session 不能为空")
    if not (0 <= config.connections <= 20):
        raise ConfigError("配置项 connections 取值范围为 0-20（0 表示使用 Telethon 原生单连接下载）")
    parse_proxy(config.proxy)
