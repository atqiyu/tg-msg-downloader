"""tg-msg-downloader 的本地 Web 版后端。"""

from .app import create_app


def main(*args, **kwargs):
    """延迟导入 server，避免 `python -m tgmsg.web.server` 触发 runpy 警告。"""
    from .server import main as _main

    return _main(*args, **kwargs)


__all__ = ["create_app", "main"]
