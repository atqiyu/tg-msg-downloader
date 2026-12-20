"""tg-msg-downloader 的本地 Web 版后端。"""

from .app import create_app
from .server import main

__all__ = ["create_app", "main"]
