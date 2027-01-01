"""Web 版运行目录与配置路径。"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Optional


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def default_data_dir() -> Path:
    """默认数据目录。

    源码运行时使用当前工作目录（与 CLI 的 config.yaml / tgmsg.session 保持一致）；
    打包后的桌面程序使用各平台标准的用户数据目录，避免受启动位置影响。
    """
    env_dir = os.getenv("TGMSG_DATA_DIR")
    if env_dir:
        return Path(env_dir).expanduser().resolve()

    if not is_frozen():
        return Path.cwd().resolve()

    home = Path.home()
    if sys.platform == "win32":
        base = Path(os.getenv("APPDATA") or (home / "AppData" / "Roaming"))
        return (base / "tg-msg-downloader").resolve()
    if sys.platform == "darwin":
        return (home / "Library" / "Application Support" / "tg-msg-downloader").resolve()
    base = Path(os.getenv("XDG_DATA_HOME") or (home / ".local" / "share"))
    return (base / "tg-msg-downloader").resolve()


@dataclass
class WebSettings:
    data_dir: Path
    config_path: Path
    host: str = "127.0.0.1"
    port: int = 8765
    open_browser: bool = True
    # 可选的本机访问令牌。设置后页面与 API 都需要令牌：首次用 ?token= 换取
    # HttpOnly Cookie，或请求携带 X-Tgmsg-Token 头。供 Android 容器壳使用。
    auth_token: Optional[str] = None

    def __post_init__(self) -> None:
        self.data_dir = Path(self.data_dir).expanduser().resolve()
        self.config_path = Path(self.config_path).expanduser().resolve()

    def ensure_data_dir(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)


def build_settings(
    *,
    data_dir: Optional[str] = None,
    config: Optional[str] = None,
    host: str = "127.0.0.1",
    port: int = 8765,
    open_browser: bool = True,
    auth_token: Optional[str] = None,
) -> WebSettings:
    base = Path(data_dir).expanduser().resolve() if data_dir else default_data_dir()
    config_path = (
        Path(config).expanduser().resolve() if config else base / "config.yaml"
    )
    if auth_token is None:
        auth_token = os.getenv("TGMSG_AUTH_TOKEN")
    auth_token = (auth_token or "").strip() or None
    return WebSettings(
        data_dir=base,
        config_path=config_path,
        host=host,
        port=port,
        open_browser=open_browser,
        auth_token=auth_token,
    )
