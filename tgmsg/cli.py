"""命令行入口。"""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from typing import Optional

from . import __version__
from .browser import MessageBrowser, format_page
from .chats import (
    fetch_chats,
    filter_chats,
    format_chats_page,
    normalize_chat_type,
    paginate_chats,
    select_chat_from_input,
)
from .config import ConfigError, load_config, validate_config
from .downloader import download_target
from .fast_download import set_connection_count
from .links import LinkParseError, MessageTarget, parse_chat_ref, parse_target
from .telegram import create_client, resolve_chat

log = logging.getLogger("tgmsg")


def add_common_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("-c", "--config", help="配置文件路径（默认读取 ./config.yaml）")
    parser.add_argument("-o", "--output", help="输出目录（默认取配置中的 output_dir）")
    parser.add_argument(
        "--proxy",
        help="代理地址，如 socks5://127.0.0.1:7897 或 http://127.0.0.1:7897（覆盖配置文件）",
    )
    parser.add_argument(
        "--connections",
        type=int,
        default=None,
        help="每个文件的并行下载连接数（0 = Telethon 原生单连接，默认取配置，8）",
    )
    parser.add_argument(
        "--quality",
        "--resolution",
        dest="quality",
        default=None,
        help="视频画质：original=原始文件（默认），best，worst，或分辨率如 1080p/720p/480p",
    )
    album_group = parser.add_mutually_exclusive_group()
    album_group.add_argument(
        "--album",
        dest="album",
        action="store_true",
        help="如果目标消息属于媒体组（相册），下载同组全部消息（默认已开启，保留用于兼容）",
    )
    album_group.add_argument(
        "--no-album",
        dest="album",
        action="store_false",
        help="只下载目标消息本身，不自动下载同组相册的其他消息",
    )
    parser.set_defaults(album=True)
    parser.add_argument(
        "--comments",
        action="store_true",
        help="同时保存评论（仅广播频道帖子有效）",
    )
    parser.add_argument(
        "--comments-limit",
        type=int,
        default=None,
        help="最多保存多少条评论；0 表示不限制（默认取配置，100）",
    )
    parser.add_argument(
        "--no-media", action="store_true", help="只保存文本和元数据，不下载媒体"
    )
    parser.add_argument(
        "-q", "--quiet", action="store_true", help="安静模式（不显示进度条和过程日志）"
    )
    parser.add_argument("-v", "--verbose", action="store_true", help="显示调试日志")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="tgmsg",
        description="下载 Telegram 指定消息：文本、元数据、媒体，可选相册与评论",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""示例:
  tgmsg https://t.me/channel/123
  tgmsg https://t.me/c/1234567890/123
  tgmsg @somechannel 123
  tgmsg somechannel:123
  tgmsg -1001234567890 123 --comments
  tgmsg https://t.me/channel/123 --no-album
  tgmsg https://t.me/channel/123 --no-media
  tgmsg https://t.me/channel/123 --quality 720p
  tgmsg list @somechannel             分页列出消息并交互选择下载
  tgmsg chats                         分页列出当前账号所有聊天/频道/群组
""",
    )
    parser.add_argument("target", help="消息链接（t.me/...）或聊天用户名/ID")
    parser.add_argument(
        "message_id",
        nargs="?",
        type=int,
        help="消息 ID（当 target 是聊天用户名/ID 时提供）",
    )
    add_common_args(parser)
    parser.add_argument(
        "--version", action="version", version=f"%(prog)s {__version__}"
    )
    return parser


def build_list_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="tgmsg list",
        description="按时间倒序分页列出频道/群组/聊天的消息，并可按消息 ID 选择下载",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""示例:
  tgmsg list @somechannel
  tgmsg list @somechannel -n 30 -p 2
  tgmsg list -1001234567890 -n 20
  tgmsg list https://t.me/somechannel/123

交互命令:
  输入消息 ID   下载该消息（媒体组相册会自动整组下载；可配合 --no-album / --comments / --no-media 等选项）
  n             下一页（更早的消息）
  p             上一页（更新的消息）
  q             退出
""",
    )
    parser.add_argument(
        "chat", help="聊天用户名（@name 或 name）、数字 ID 或 t.me 消息链接"
    )
    parser.add_argument(
        "-n", "--page-size", type=int, default=20, help="每页消息数（默认 20）"
    )
    parser.add_argument(
        "-p", "--page", type=int, default=1, help="起始页码，从 1 开始（默认 1，最新消息）"
    )
    parser.add_argument(
        "-i",
        "--interactive",
        action="store_true",
        help="强制进入交互选择模式（默认在终端中自动启用）",
    )
    parser.add_argument(
        "--no-interactive",
        action="store_true",
        help="只打印当前页，不进入交互模式",
    )
    add_common_args(parser)
    return parser


def build_chats_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="tgmsg chats",
        description="分页列出当前账号的所有聊天/频道/群组，支持关键词搜索并可进入消息浏览",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""示例:
  tgmsg chats
  tgmsg chats -n 30 -p 2
  tgmsg chats -k 测试
  tgmsg chats -k "技术 群" -t supergroup
  tgmsg chats --no-archived

交互命令:
  序号 / 聊天ID / @用户名 / 标题   打开该聊天的消息列表
  k 关键词                        关键词过滤（k 清除）
  n / p                           下一页 / 上一页
  q                               退出
""",
    )
    parser.add_argument(
        "-n", "--page-size", type=int, default=20, help="每页聊天数（默认 20）"
    )
    parser.add_argument(
        "-p", "--page", type=int, default=1, help="起始页码，从 1 开始（默认 1）"
    )
    parser.add_argument(
        "-k",
        "--keyword",
        default="",
        help="关键词过滤（不区分大小写，空格分隔多个词需同时匹配；匹配名称、用户名、ID）",
    )
    parser.add_argument(
        "-t",
        "--type",
        dest="chat_type",
        choices=["channel", "supergroup", "group", "private"],
        help="按聊天类型过滤：channel=频道 supergroup=超级群 group=群组 private=私聊",
    )
    parser.add_argument(
        "--no-archived", action="store_true", help="不包含归档聊天（默认包含）"
    )
    parser.add_argument(
        "-i",
        "--interactive",
        action="store_true",
        help="强制进入交互选择模式（默认在终端中自动启用）",
    )
    parser.add_argument(
        "--no-interactive",
        action="store_true",
        help="只打印当前页，不进入交互模式",
    )
    add_common_args(parser)
    return parser


def setup_logging(verbose: bool = False, quiet: bool = False) -> None:
    level = logging.DEBUG if verbose else (logging.WARNING if quiet else logging.INFO)
    logger = logging.getLogger("tgmsg")
    logger.setLevel(level)
    logger.handlers.clear()
    handler = logging.StreamHandler(sys.stderr)
    if verbose:
        handler.setFormatter(
            logging.Formatter(
                "%(asctime)s %(levelname)s %(name)s: %(message)s", "%H:%M:%S"
            )
        )
    else:
        handler.setFormatter(logging.Formatter("%(levelname)s: %(message)s"))
    logger.addHandler(handler)
    logger.propagate = False

    # 压制 Telethon 内部日志，避免干扰输出
    logging.getLogger("telethon").setLevel(
        logging.INFO if verbose else logging.WARNING
    )


def _load_and_prepare_config(args):
    """加载配置、应用命令行覆盖并校验；返回 (config, output_dir, comments_limit)。"""
    config = load_config(args.config)
    if args.proxy:
        config.proxy = args.proxy
    if args.connections is not None:
        config.connections = args.connections
    validate_config(config)
    if args.comments_limit is not None and args.comments_limit < 0:
        raise ConfigError("--comments-limit 不能为负数")
    output_dir = args.output or config.output_dir
    comments_limit = (
        args.comments_limit
        if args.comments_limit is not None
        else config.comments_limit
    )
    return config, output_dir, comments_limit


def print_result(result, comments_requested: bool = False) -> None:
    print()
    print("✅ 下载完成")
    print(f"   聊天: {result['chat_title']} (ID: {result['chat_id']})")
    print(f"   消息: {', '.join(str(i) for i in result['message_ids'])}")
    print(f"   输出目录: {result['output_dir']}")
    print(f"   媒体文件: {len(result['files'])} 个")
    for path in result["files"]:
        print(f"     - {path}")
    if comments_requested:
        print(f"   评论: {result['comments_count']} 条")


def _should_interact(args) -> bool:
    if args.no_interactive:
        return False
    if args.interactive:
        return True
    return sys.stdin.isatty()


async def interact_messages(
    client,
    entity,
    chat_ref,
    args,
    output_dir: str,
    comments_limit: int,
    *,
    page_size: int = 20,
    start_page: int = 1,
    quit_label: str = "退出",
    input_fn=input,
) -> None:
    """显示某聊天的一页消息，并循环处理翻页 / 按消息 ID 下载。"""
    browser = MessageBrowser(client, entity, page_size=page_size)
    actual_page = await browser.goto_page(start_page)
    if actual_page != start_page:
        log.warning(
            "第 %s 页不存在，已显示最后一页（第 %s 页）", start_page, actual_page
        )

    print()
    print(format_page(browser, entity))
    while True:
        try:
            choice = input_fn(
                f"\n输入消息 ID 下载 | n 下一页(更早) | p 上一页(更新) | q {quit_label} > "
            ).strip()
        except EOFError:
            print()
            return

        if not choice:
            continue
        lowered = choice.lower()
        if lowered in ("q", "quit", "exit"):
            return
        if lowered in ("n", "next"):
            if await browser.next_page():
                print()
                print(format_page(browser, entity))
            else:
                print("已经是最后一页了。")
            continue
        if lowered in ("p", "prev", "previous"):
            if await browser.prev_page():
                print()
                print(format_page(browser, entity))
            else:
                print("已经是第一页了。")
            continue

        if choice.isdigit():
            message_id = int(choice)
            try:
                result = await download_target(
                    client,
                    MessageTarget(chat=chat_ref, message_id=message_id),
                    output_dir,
                    entity=entity,
                    album=args.album,
                    comments=args.comments,
                    comments_limit=comments_limit,
                    no_media=args.no_media,
                    quiet=args.quiet,
                    quality=args.quality,
                )
            except Exception as exc:  # noqa: BLE001
                log.error("下载消息 %s 失败: %s", message_id, exc)
                continue
            print_result(result, args.comments)
            continue

        print("无效输入：请输入消息 ID，或使用 n / p / q。")


async def run(args) -> int:
    try:
        target = parse_target(args.target, args.message_id)
    except LinkParseError as exc:
        log.error("%s", exc)
        return 2

    try:
        config, output_dir, comments_limit = _load_and_prepare_config(args)
    except ConfigError as exc:
        log.error("%s", exc)
        return 2

    set_connection_count(config.connections)

    log.info("目标: 聊天 %s | 消息 %s", target.chat, target.message_id)
    log.info("正在连接 Telegram...")
    client = create_client(config)
    try:
        await client.start()
        result = await download_target(
            client,
            target,
            output_dir,
            album=args.album,
            comments=args.comments,
            comments_limit=comments_limit,
            no_media=args.no_media,
            quiet=args.quiet,
            quality=args.quality,
        )
    finally:
        try:
            await client.disconnect()
        except Exception:  # noqa: BLE001
            pass

    print_result(result, args.comments)
    return 0


async def run_list(args) -> int:
    try:
        chat_ref = parse_chat_ref(args.chat)
    except LinkParseError as exc:
        log.error("%s", exc)
        return 2
    if args.page_size <= 0:
        log.error("--page-size 必须大于 0")
        return 2
    if args.page < 1:
        log.error("--page 必须大于等于 1")
        return 2

    try:
        config, output_dir, comments_limit = _load_and_prepare_config(args)
    except ConfigError as exc:
        log.error("%s", exc)
        return 2

    set_connection_count(config.connections)
    interactive = _should_interact(args)

    log.info("正在连接 Telegram...")
    client = create_client(config)
    try:
        await client.start()
        entity = await resolve_chat(client, chat_ref)

        if interactive:
            await interact_messages(
                client,
                entity,
                chat_ref,
                args,
                output_dir,
                comments_limit,
                page_size=args.page_size,
                start_page=args.page,
                quit_label="退出",
            )
            return 0

        browser = MessageBrowser(client, entity, page_size=args.page_size)
        actual_page = await browser.goto_page(args.page)
        if actual_page != args.page:
            log.warning(
                "第 %s 页不存在，已显示最后一页（第 %s 页）", args.page, actual_page
            )
        print()
        print(format_page(browser, entity))
        print(
            "\n提示: 使用 `tgmsg <聊天> <消息ID>` 下载，"
            "或在终端中加 `-i` 进入交互选择模式。"
        )
        return 0
    finally:
        try:
            await client.disconnect()
        except Exception:  # noqa: BLE001
            pass


async def run_chats(args) -> int:
    if args.page_size <= 0:
        log.error("--page-size 必须大于 0")
        return 2
    if args.page < 1:
        log.error("--page 必须大于等于 1")
        return 2

    try:
        chat_type = normalize_chat_type(args.chat_type) if args.chat_type else None
    except ValueError as exc:
        log.error("%s", exc)
        return 2

    try:
        config, output_dir, comments_limit = _load_and_prepare_config(args)
    except ConfigError as exc:
        log.error("%s", exc)
        return 2

    set_connection_count(config.connections)
    interactive = _should_interact(args)

    log.info("正在连接 Telegram...")
    client = create_client(config)
    try:
        await client.start()
        log.info("正在读取聊天列表...")
        all_chats = await fetch_chats(client, include_archived=not args.no_archived)
        log.info("共读取 %s 个聊天", len(all_chats))

        keyword = args.keyword or ""
        filtered = filter_chats(all_chats, keyword=keyword, chat_type=chat_type)
        chat_page = paginate_chats(filtered, args.page, args.page_size)
        if filtered and chat_page.page != args.page:
            log.warning(
                "第 %s 页不存在，已显示最后一页（第 %s 页）",
                args.page,
                chat_page.page,
            )

        print()
        print(format_chats_page(chat_page, keyword=keyword, chat_type=chat_type))
        if not interactive:
            print(
                "\n提示: 使用 `tgmsg list <聊天ID>` 查看消息，"
                "或在终端中加 `-i` 进入交互选择模式。"
            )
            return 0

        while True:
            try:
                raw = input(
                    "\n输入序号/聊天ID 打开消息列表 | k 关键词 搜索(k 清除) | "
                    "n 下一页 | p 上一页 | q 退出 > "
                ).strip()
            except EOFError:
                print()
                return 0

            if not raw:
                continue
            lowered = raw.lower()
            if lowered in ("q", "quit", "exit"):
                return 0
            if lowered in ("n", "next"):
                if chat_page.page < chat_page.pages:
                    chat_page = paginate_chats(
                        filtered, chat_page.page + 1, args.page_size
                    )
                    print()
                    print(
                        format_chats_page(
                            chat_page, keyword=keyword, chat_type=chat_type
                        )
                    )
                else:
                    print("已经是最后一页了。")
                continue
            if lowered in ("p", "prev", "previous"):
                if chat_page.page > 1:
                    chat_page = paginate_chats(
                        filtered, chat_page.page - 1, args.page_size
                    )
                    print()
                    print(
                        format_chats_page(
                            chat_page, keyword=keyword, chat_type=chat_type
                        )
                    )
                else:
                    print("已经是第一页了。")
                continue
            if lowered == "k" or lowered.startswith("k "):
                keyword = raw[1:].strip()
                filtered = filter_chats(
                    all_chats, keyword=keyword, chat_type=chat_type
                )
                chat_page = paginate_chats(filtered, 1, args.page_size)
                print()
                print(
                    format_chats_page(chat_page, keyword=keyword, chat_type=chat_type)
                )
                continue

            entry = select_chat_from_input(raw, chat_page.items, filtered)
            if entry is None:
                print(
                    f"无效输入：请输入当前页序号（1-{len(chat_page.items)}）、聊天ID、"
                    "@用户名或完整标题，或使用 n / p / k / q。"
                )
                continue

            await interact_messages(
                client,
                entry.entity,
                entry.id,
                args,
                output_dir,
                comments_limit,
                page_size=20,
                start_page=1,
                quit_label="返回聊天列表",
                input_fn=input,
            )
            print()
            print(format_chats_page(chat_page, keyword=keyword, chat_type=chat_type))
    finally:
        try:
            await client.disconnect()
        except Exception:  # noqa: BLE001
            pass


def main(argv: Optional[list[str]] = None) -> None:
    argv_list = list(sys.argv[1:] if argv is None else argv)
    first = argv_list[0] if argv_list else None
    if first == "web":
        from .web.server import main as web_main

        web_main(argv_list[1:])
        return
    if first in ("list", "ls"):
        parser = build_list_parser()
        args = parser.parse_args(argv_list[1:])
        coro = run_list(args)
    elif first in ("chats", "dialogs"):
        parser = build_chats_parser()
        args = parser.parse_args(argv_list[1:])
        coro = run_chats(args)
    else:
        parser = build_parser()
        args = parser.parse_args(argv_list)
        coro = run(args)

    setup_logging(args.verbose, args.quiet)

    try:
        code = asyncio.run(coro)
    except KeyboardInterrupt:
        log.warning("已取消")
        code = 130
    except Exception as exc:  # noqa: BLE001
        if args.verbose:
            raise
        message = str(exc)
        if isinstance(exc, (ConnectionError, TimeoutError, OSError)) or (
            "Connection to Telegram failed" in message
        ):
            log.error("连接 Telegram 失败: %s", message)
            log.error(
                "提示：Telethon 不会自动使用系统代理。请检查网络，"
                '或在 config.yaml 中配置 proxy（例如 proxy: "socks5://127.0.0.1:7897"），'
                "或使用 --proxy 参数。"
            )
        else:
            log.error("执行失败: %s", exc)
        code = 1
    sys.exit(code)


if __name__ == "__main__":
    main()
