"""启动本地 Web 服务并自动打开浏览器。"""

from __future__ import annotations

import argparse
import logging
import os
import socket
import sys
import threading
import webbrowser
from pathlib import Path
from typing import Optional

from .app import create_app
from .settings import build_settings


class InstanceLock:
    """数据目录级单实例锁，避免多个 WebUI 进程共用同一个 SQLite session 文件。"""

    def __init__(self, path: Path):
        self.path = Path(path)
        self._handle = None

    def acquire(self) -> None:
        if self._handle is not None:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        handle = open(self.path, "a+b")
        try:
            handle.seek(0)
            if not handle.read(1):
                handle.write(b"\0")
                handle.flush()
            handle.seek(0)
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            handle.close()
            raise OSError(
                f"已经有一个 tgmsg-web 实例正在运行并使用数据目录 {self.path.parent}。"
                "请先关闭已运行的实例；多个 WebUI 同时使用同一个 session 文件会互相锁住数据库。"
            ) from exc
        self._handle = handle

    def release(self) -> None:
        handle = self._handle
        self._handle = None
        if handle is None:
            return
        try:
            if os.name == "nt":
                import msvcrt

                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        except OSError:
            pass
        try:
            handle.close()
        except OSError:
            pass

    def __enter__(self) -> "InstanceLock":
        self.acquire()
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.release()


def _port_available(host: str, port: int) -> bool:
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError:
        return False
    for family, socktype, proto, _, sockaddr in infos:
        sock = socket.socket(family, socktype, proto)
        try:
            if os.name != "nt":
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind(sockaddr)
            return True
        except OSError:
            continue
        finally:
            sock.close()
    return False


def choose_port(host: str, preferred: int, *, strict: bool = False) -> int:
    if _port_available(host, preferred):
        return preferred
    if strict:
        raise OSError(f"端口 {preferred} 已被占用")
    for offset in range(1, 30):
        candidate = preferred + offset
        if candidate > 65535:
            break
        if _port_available(host, candidate):
            return candidate
    raise OSError(f"从 {preferred} 开始找不到可用端口")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="tgmsg-web",
        description="启动 tg-msg-downloader 的本地 WebUI 服务",
    )
    parser.add_argument("--host", default="127.0.0.1", help="监听地址（默认仅本机 127.0.0.1）")
    parser.add_argument("--port", type=int, default=8765, help="首选端口（默认 8765，被占用时自动顺延）")
    parser.add_argument(
        "--strict-port", action="store_true", help="端口被占用时直接报错，不自动顺延"
    )
    parser.add_argument(
        "--data-dir",
        help="数据目录（存放 config.yaml、session、output；源码运行时默认当前目录）",
    )
    parser.add_argument("-c", "--config", help="配置文件路径（默认 <data-dir>/config.yaml）")
    parser.add_argument("--no-browser", action="store_true", help="启动后不自动打开浏览器")
    parser.add_argument(
        "--log-level",
        default="info",
        choices=["critical", "error", "warning", "info", "debug"],
        help="日志级别（默认 info）",
    )
    return parser


def main(argv: Optional[list[str]] = None) -> None:
    args = build_parser().parse_args(argv)
    logging.basicConfig(
        level=getattr(logging, args.log_level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )
    logging.getLogger("telethon").setLevel(
        logging.INFO if args.log_level == "debug" else logging.WARNING
    )
    settings = build_settings(
        data_dir=args.data_dir,
        config=args.config,
        host=args.host,
        port=args.port,
        open_browser=not args.no_browser,
    )
    settings.ensure_data_dir()
    lock = InstanceLock(settings.data_dir / ".tgmsg-web.lock")
    try:
        lock.acquire()
    except OSError as exc:
        logging.getLogger("tgmsg.web.server").error("%s", exc)
        print(f"错误: {exc}", file=sys.stderr, flush=True)
        raise SystemExit(1) from exc

    try:
        port = choose_port(args.host, args.port, strict=args.strict_port)
        settings.port = port
        app = create_app(settings)

        display_host = args.host
        if display_host in ("0.0.0.0", "::", ""):
            display_host = "127.0.0.1"
        url = f"http://{display_host}:{port}"

        print("", flush=True)
        print("  tg-msg-downloader WebUI", flush=True)
        print(f"  访问地址:   {url}", flush=True)
        print(f"  数据目录:   {settings.data_dir}", flush=True)
        print(f"  配置文件:   {settings.config_path}", flush=True)
        if args.host not in ("127.0.0.1", "localhost", "::1"):
            print("  ⚠ 当前监听的不是本机回环地址，请勿在不可信网络中暴露该服务。", flush=True)
        print("  按 Ctrl+C 或关闭此窗口即可停止服务。", flush=True)
        print("", flush=True)

        should_open = (
            settings.open_browser
            and not args.no_browser
            and not os.getenv("TGMSG_NO_BROWSER")
        )
        if should_open:
            timer = threading.Timer(0.8, lambda: webbrowser.open(url))
            timer.daemon = True
            timer.start()

        import uvicorn

        uvicorn.run(
            app,
            host=args.host,
            port=port,
            log_level=args.log_level,
            access_log=False,
            loop="asyncio",
            http="h11",
            ws="none",
        )
    finally:
        lock.release()


if __name__ == "__main__":
    main()
