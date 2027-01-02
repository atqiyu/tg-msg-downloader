"""FastAPI 应用：JSON API、SSE 进度、文件下载与前端静态资源。"""

from __future__ import annotations

import asyncio
import json
import logging
import mimetypes
import secrets
import sys
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import parse_qsl, urlencode, urlsplit

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import (
    FileResponse,
    HTMLResponse,
    JSONResponse,
    Response,
    StreamingResponse,
)
from pydantic import BaseModel

from .. import __version__
from ..config import ConfigError
from ..links import LinkParseError, parse_target
from .gateway import (
    GatewayError,
    NotAuthorizedError,
    NotConfiguredError,
    TelegramGateway,
)
from .settings import WebSettings, build_settings
from .tasks import TERMINAL_STATUSES, DownloadTaskManager, is_inline_safe_mime

log = logging.getLogger("tgmsg.web.app")


class ConfigUpdate(BaseModel):
    api_id: Optional[int] = None
    api_hash: Optional[str] = None
    proxy: Optional[str] = None
    output_dir: Optional[str] = None
    session: Optional[str] = None
    connections: Optional[int] = None
    comments_limit: Optional[int] = None


class PhoneRequest(BaseModel):
    phone: str


class CodeRequest(BaseModel):
    code: str


class PasswordRequest(BaseModel):
    password: str


class DownloadCreate(BaseModel):
    target: Optional[str] = None
    chat: Optional[str] = None
    message_id: Optional[int] = None
    album: Optional[bool] = None
    comments: bool = False
    comments_limit: Optional[int] = None
    no_media: bool = False
    quality: Optional[str] = None


class ResolveLinkRequest(BaseModel):
    target: str


class ExportItem(BaseModel):
    path: str
    location: str = ""


class ExportMarkRequest(BaseModel):
    items: List[ExportItem] = []


class HistoryDeleteRequest(BaseModel):
    task_ids: List[str] = []
    delete_files: bool = False


def find_static_dir() -> Optional[Path]:
    candidates = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(meipass) / "tgmsg" / "web" / "static")
    here = Path(__file__).resolve().parent
    candidates.append(here / "static")
    candidates.append(here.parents[1] / "frontend" / "dist")
    for candidate in candidates:
        if (candidate / "index.html").is_file():
            return candidate
    return None


def _http_error(exc: BaseException) -> HTTPException:
    if isinstance(exc, NotConfiguredError):
        return HTTPException(status_code=400, detail=str(exc))
    if isinstance(exc, NotAuthorizedError):
        return HTTPException(status_code=401, detail=str(exc))
    if isinstance(exc, GatewayError):
        return HTTPException(status_code=502, detail=str(exc))
    if isinstance(exc, (ConfigError, LinkParseError, ValueError)):
        return HTTPException(status_code=400, detail=str(exc))
    return HTTPException(status_code=500, detail=str(exc) or exc.__class__.__name__)


def _sse(payload: Dict[str, Any]) -> str:
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"


def _request_hostname(header_value: Optional[str]) -> Optional[str]:
    if not header_value:
        return None
    try:
        parsed = urlsplit("//" + header_value.strip())
        return parsed.hostname.lower() if parsed.hostname else None
    except ValueError:
        return None


def _allowed_hostnames(settings: WebSettings) -> set:
    hosts = {"127.0.0.1", "localhost", "::1"}
    configured = (settings.host or "").strip().lower().strip("[]")
    if configured and configured not in ("0.0.0.0", "::", "*"):
        hosts.add(configured)
    return hosts


# Android 端已导出到 MediaStore 的文件由本机原生回环代理提供预览，
# 因此允许加载 127.0.0.1/localhost 任意端口的本地媒体（仅本机回环）。
_LOCAL_MEDIA_SOURCES = "http://127.0.0.1:* http://localhost:*"
_SPA_CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
    f"img-src 'self' data: blob: {_LOCAL_MEDIA_SOURCES}; "
    f"media-src 'self' blob: {_LOCAL_MEDIA_SOURCES}; connect-src 'self'; "
    "frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
)
_FILE_CSP = "sandbox; default-src 'none'"

_AUTH_COOKIE = "tgmsg_auth"
_AUTH_HEADER = "x-tgmsg-token"
_CSRF_HEADER = "x-requested-with"
_CSRF_VALUE = "tgmsg-web"
_SAFE_METHODS = ("GET", "HEAD", "OPTIONS")


def create_app(
    settings: Optional[WebSettings] = None,
    *,
    gateway: Optional[Any] = None,
    tasks: Optional[DownloadTaskManager] = None,
) -> FastAPI:
    if settings is None:
        settings = build_settings()
    settings.ensure_data_dir()
    if gateway is None:
        gateway = TelegramGateway(settings)
    if tasks is None:
        tasks = DownloadTaskManager(gateway, settings.data_dir / "download_history.json")

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        try:
            yield
        finally:
            await tasks.shutdown()
            try:
                await gateway.close()
            except Exception:  # noqa: BLE001
                pass

    app = FastAPI(
        title="tg-msg-downloader Web",
        version=__version__,
        docs_url="/api/docs",
        redoc_url=None,
        openapi_url="/api/openapi.json",
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.state.gateway = gateway
    app.state.tasks = tasks
    config_lock = asyncio.Lock()
    allowed_hosts = _allowed_hostnames(settings)
    auth_token = (settings.auth_token or "").strip() or None

    # ------------------------------------------------------------------ 本地访问防护

    @app.middleware("http")
    async def local_guard(request: Request, call_next):
        """只允许本机 Host 访问，并拦截跨站请求（CSRF / DNS rebinding）。"""
        hostname = _request_hostname(request.headers.get("host"))
        if hostname not in allowed_hosts:
            return JSONResponse(
                {"detail": "拒绝访问：Host 不在本机允许的地址列表中。"},
                status_code=403,
            )

        origin = request.headers.get("origin")
        if origin is not None:
            if origin.strip().lower() == "null":
                return JSONResponse(
                    {"detail": "拒绝跨站请求。"}, status_code=403
                )
            origin_host = _request_hostname(origin.split("://", 1)[-1])
            if origin_host not in allowed_hosts:
                return JSONResponse(
                    {"detail": "拒绝跨站请求：Origin 不在允许列表中。"},
                    status_code=403,
                )

        sec_fetch_site = (request.headers.get("sec-fetch-site") or "").strip().lower()
        if sec_fetch_site == "cross-site":
            return JSONResponse({"detail": "拒绝跨站请求。"}, status_code=403)

        if request.method not in _SAFE_METHODS:
            referer = request.headers.get("referer")
            if referer:
                try:
                    referer_host = (urlsplit(referer).hostname or "").lower()
                except ValueError:
                    referer_host = ""
                if referer_host not in allowed_hosts:
                    return JSONResponse(
                        {"detail": "拒绝跨站请求：Referer 不在允许列表中。"},
                        status_code=403,
                    )

        if auth_token:
            redirect: Optional[Response] = None
            header_token = request.headers.get(_AUTH_HEADER)
            cookie_token = request.cookies.get(_AUTH_COOKIE)
            via_header = bool(
                header_token is not None
                and secrets.compare_digest(header_token, auth_token)
            )
            via_cookie = bool(
                cookie_token is not None
                and secrets.compare_digest(cookie_token, auth_token)
            )
            query_token = request.query_params.get("token")
            if (
                request.method in ("GET", "HEAD")
                and query_token is not None
                and secrets.compare_digest(query_token, auth_token)
            ):
                # 把 URL 中的 token 换成 HttpOnly Cookie，并从地址栏移除 token，
                # 避免留在历史记录/Referer 中（即使 Cookie 已存在也重定向清理）。
                remaining = [
                    (key, value)
                    for key, value in parse_qsl(
                        request.url.query, keep_blank_values=True
                    )
                    if key != "token"
                ]
                location = request.url.path
                if remaining:
                    location += "?" + urlencode(remaining)
                redirect = Response(status_code=302)
                redirect.headers["Location"] = location
                redirect.headers["Cache-Control"] = "no-store"
                redirect.set_cookie(
                    _AUTH_COOKIE,
                    auth_token,
                    path="/",
                    httponly=True,
                    samesite="strict",
                )
                redirect.headers.setdefault("X-Content-Type-Options", "nosniff")
                redirect.headers.setdefault("X-Frame-Options", "DENY")
                redirect.headers.setdefault("Referrer-Policy", "same-origin")
                return redirect
            if not via_header and not via_cookie:
                return JSONResponse(
                    {"detail": "未授权：缺少或无效的访问令牌。"},
                    status_code=401,
                    headers={"Cache-Control": "no-store"},
                )
            if via_cookie and not via_header and request.method not in _SAFE_METHODS:
                requested_with = request.headers.get(_CSRF_HEADER, "")
                if not secrets.compare_digest(requested_with, _CSRF_VALUE):
                    return JSONResponse(
                        {"detail": "拒绝请求：缺少防跨站请求标记。"},
                        status_code=403,
                    )

        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "same-origin")
        content_type = response.headers.get("content-type", "")
        if content_type.startswith("text/html"):
            response.headers.setdefault("Content-Security-Policy", _SPA_CSP)
        return response

    # ------------------------------------------------------------------ 基础

    @app.get("/api/health")
    async def health():
        return {"ok": True, "version": __version__}

    @app.get("/api/status")
    async def status():
        data = await gateway.status()
        data["version"] = __version__
        data["active_tasks"] = tasks.active_count() if hasattr(tasks, "active_count") else 0
        return data

    @app.get("/api/config")
    async def get_config():
        return {"config": gateway.public_config()}

    @app.put("/api/config")
    async def put_config(payload: ConfigUpdate):
        changes = payload.model_dump(exclude_unset=True, exclude_none=True)
        async with config_lock:
            if (tasks.has_active() if hasattr(tasks, "has_active") else False):
                raise HTTPException(
                    status_code=409,
                    detail="当前有正在进行的下载任务，请等待完成或取消后再修改配置。",
                )
            try:
                config = await gateway.update_config(changes)
            except Exception as exc:  # noqa: BLE001
                raise _http_error(exc) from exc
        return {"config": config}

    # ------------------------------------------------------------------ 登录

    @app.post("/api/auth/send-code")
    async def auth_send_code(payload: PhoneRequest):
        try:
            return await gateway.send_code(payload.phone)
        except Exception as exc:  # noqa: BLE001
            raise _http_error(exc) from exc

    @app.post("/api/auth/verify-code")
    async def auth_verify_code(payload: CodeRequest):
        try:
            return await gateway.verify_code(payload.code)
        except Exception as exc:  # noqa: BLE001
            raise _http_error(exc) from exc

    @app.post("/api/auth/verify-password")
    async def auth_verify_password(payload: PasswordRequest):
        try:
            return await gateway.verify_password(payload.password)
        except Exception as exc:  # noqa: BLE001
            raise _http_error(exc) from exc

    @app.post("/api/auth/logout")
    async def auth_logout():
        async with config_lock:
            if (tasks.has_active() if hasattr(tasks, "has_active") else False):
                raise HTTPException(
                    status_code=409,
                    detail="当前有正在进行的下载任务，请等待完成或取消后再退出登录。",
                )
            try:
                return await gateway.logout()
            except Exception as exc:  # noqa: BLE001
                raise _http_error(exc) from exc

    # ------------------------------------------------------------------ 聊天/消息

    @app.get("/api/chats")
    async def list_chats(
        keyword: str = "",
        chat_type: Optional[str] = Query(None, alias="type"),
        page: int = Query(1, ge=1),
        page_size: int = Query(20, ge=1, le=100),
        include_archived: bool = True,
        refresh: bool = False,
    ):
        try:
            return await gateway.list_chats(
                keyword=keyword,
                chat_type=chat_type,
                page=page,
                page_size=page_size,
                include_archived=include_archived,
                refresh=refresh,
            )
        except Exception as exc:  # noqa: BLE001
            raise _http_error(exc) from exc

    @app.get("/api/chats/{chat_id}/messages")
    async def list_messages(
        chat_id: str,
        offset_id: int = Query(0, ge=0),
        limit: int = Query(20, ge=1, le=100),
    ):
        try:
            return await gateway.list_messages(
                chat_id, offset_id=offset_id, limit=limit
            )
        except Exception as exc:  # noqa: BLE001
            raise _http_error(exc) from exc

    @app.get("/api/chats/{chat_id}/messages/around")
    async def messages_around(
        chat_id: str,
        message_id: Optional[int] = Query(None, ge=1),
        date: Optional[str] = None,
        limit: int = Query(20, ge=1, le=100),
    ):
        try:
            return await gateway.get_messages_around(
                chat_id, message_id=message_id, date=date, limit=limit
            )
        except Exception as exc:  # noqa: BLE001
            raise _http_error(exc) from exc

    @app.get("/api/chats/{chat_id}/messages/newer")
    async def messages_newer(
        chat_id: str,
        after_id: int = Query(..., ge=1),
        limit: int = Query(20, ge=1, le=100),
    ):
        try:
            return await gateway.list_messages_newer(
                chat_id, after_id=after_id, limit=limit
            )
        except Exception as exc:  # noqa: BLE001
            raise _http_error(exc) from exc

    @app.post("/api/resolve-link")
    async def resolve_link(payload: ResolveLinkRequest):
        target = (payload.target or "").strip()
        if not target:
            raise HTTPException(status_code=400, detail="请输入消息链接")
        try:
            return await gateway.resolve_message_link(target)
        except Exception as exc:  # noqa: BLE001
            raise _http_error(exc) from exc

    def _image_response(data: bytes, mime: str) -> Response:
        return Response(
            content=data,
            media_type=mime,
            headers={
                "Cache-Control": "private, max-age=3600",
                "Content-Security-Policy": _FILE_CSP,
                "X-Content-Type-Options": "nosniff",
            },
        )

    @app.get("/api/chats/{chat_id}/avatar")
    async def chat_avatar(chat_id: str):
        try:
            avatar = await gateway.get_chat_avatar(chat_id)
        except Exception as exc:  # noqa: BLE001
            raise _http_error(exc) from exc
        if avatar is None:
            raise HTTPException(
                status_code=404,
                detail="该聊天没有可用头像",
                headers={"Cache-Control": "no-store"},
            )
        data, mime = avatar
        return _image_response(data, mime)

    @app.get("/api/chats/{chat_id}/messages/{message_id}/thumbnail")
    async def message_thumbnail(chat_id: str, message_id: int):
        if message_id <= 0:
            raise HTTPException(
                status_code=404,
                detail="消息不存在",
                headers={"Cache-Control": "no-store"},
            )
        try:
            thumbnail = await gateway.get_message_thumbnail(chat_id, message_id)
        except Exception as exc:  # noqa: BLE001
            raise _http_error(exc) from exc
        if thumbnail is None:
            raise HTTPException(
                status_code=404,
                detail="该消息没有可显示的缩略图",
                headers={"Cache-Control": "no-store"},
            )
        data, mime = thumbnail
        return _image_response(data, mime)

    # ------------------------------------------------------------------ 下载任务

    @app.post("/api/downloads", status_code=202)
    async def create_download(payload: DownloadCreate):
        try:
            if payload.chat is not None and str(payload.chat).strip():
                if payload.message_id is None:
                    raise HTTPException(status_code=400, detail="请提供消息 ID")
                target = parse_target(str(payload.chat).strip(), payload.message_id)
                display = f"{str(payload.chat).strip()}:{payload.message_id}"
            elif payload.target is not None and payload.target.strip():
                raw = payload.target.strip()
                target = parse_target(raw, payload.message_id)
                display = raw if payload.message_id is None else f"{raw} {payload.message_id}"
            else:
                raise HTTPException(status_code=422, detail="请输入消息链接，或聊天与消息 ID")
        except HTTPException:
            raise
        except Exception as exc:  # noqa: BLE001
            raise _http_error(exc) from exc

        comments_limit = payload.comments_limit
        if comments_limit is not None and comments_limit < 0:
            raise HTTPException(status_code=400, detail="评论上限不能为负数")
        quality = payload.quality.strip() if isinstance(payload.quality, str) else None
        if quality == "":
            quality = None

        try:
            async with config_lock:
                config = gateway.public_config()
                if comments_limit is None:
                    comments_limit = config["comments_limit"]
                task = await tasks.submit(
                    target,
                    config["output_dir_resolved"],
                    album=True if payload.album is None else payload.album,
                    comments=payload.comments,
                    comments_limit=comments_limit,
                    no_media=payload.no_media,
                    quality=quality,
                    display_target=display,
                )
        except Exception as exc:  # noqa: BLE001
            raise _http_error(exc) from exc
        return task

    @app.get("/api/tasks")
    async def list_tasks(limit: int = Query(50, ge=0, le=100000)):
        # limit=0 表示返回完整历史（不再截断最近 80 条）
        return {"tasks": tasks.list_tasks(limit if limit > 0 else None)}

    @app.get("/api/history/export")
    async def export_history():
        payload = tasks.export_history()
        body = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
        stamp = datetime.now().strftime("%Y%m%d-%H%M")
        return Response(
            content=body.encode("utf-8"),
            media_type="application/json; charset=utf-8",
            headers={
                "Content-Disposition": f'attachment; filename="tgmsg-history-{stamp}.json"',
                "Cache-Control": "no-store",
            },
        )

    @app.post("/api/history/import")
    async def import_history(request: Request, mode: str = Query("merge")):
        if mode not in ("merge", "replace"):
            raise HTTPException(status_code=400, detail="导入模式无效")
        max_bytes = 20 * 1024 * 1024
        content_length = (request.headers.get("content-length") or "").strip()
        if content_length.isdigit() and int(content_length) > max_bytes:
            raise HTTPException(status_code=413, detail="导入文件过大（最大 20 MB）")
        body = await request.body()
        if len(body) > max_bytes:
            raise HTTPException(status_code=413, detail="导入文件过大（最大 20 MB）")
        if not body.strip():
            raise HTTPException(status_code=400, detail="导入文件为空")
        try:
            payload = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise HTTPException(status_code=400, detail="导入文件不是有效的 JSON") from exc
        try:
            return tasks.import_history(payload, mode=mode)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/history/delete")
    async def delete_history(payload: HistoryDeleteRequest):
        try:
            return tasks.delete_tasks(
                payload.task_ids, delete_files=payload.delete_files
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/tasks/{task_id}")
    async def get_task(task_id: str):
        try:
            return tasks.get(task_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="下载任务不存在") from exc

    @app.delete("/api/tasks/{task_id}")
    async def cancel_task(task_id: str):
        try:
            return await tasks.cancel(task_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="下载任务不存在") from exc
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @app.post("/api/tasks/{task_id}/exports")
    async def mark_task_exports(task_id: str, payload: ExportMarkRequest):
        try:
            return tasks.mark_exported(task_id, [item.model_dump() for item in payload.items])
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="下载任务不存在") from exc
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @app.get("/api/tasks/{task_id}/events")
    async def task_events(task_id: str, request: Request):
        try:
            queue, snapshot = tasks.subscribe(task_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="下载任务不存在") from exc

        async def event_stream():
            try:
                yield _sse(snapshot)
                if snapshot.get("status") in TERMINAL_STATUSES:
                    return
                while True:
                    if await request.is_disconnected():
                        break
                    try:
                        event = await asyncio.wait_for(queue.get(), timeout=15)
                    except asyncio.TimeoutError:
                        yield ": ping\n\n"
                        continue
                    yield _sse(event)
                    if event.get("status") in TERMINAL_STATUSES:
                        break
            finally:
                tasks.unsubscribe(task_id, queue)

        return StreamingResponse(
            event_stream(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    @app.get("/api/tasks/{task_id}/files/{rel_path:path}")
    async def download_task_file(task_id: str, rel_path: str, inline: bool = False):
        try:
            task = tasks.get(task_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="下载任务不存在") from exc

        result = task.get("result") or {}
        output = result.get("output_dir")
        if not output:
            raise HTTPException(status_code=404, detail="任务尚未生成文件")

        base = Path(output).resolve()
        candidate = (base / rel_path).resolve()
        try:
            candidate.relative_to(base)
        except ValueError as exc:
            raise HTTPException(status_code=404, detail="文件不存在") from exc
        if not candidate.is_file():
            raise HTTPException(status_code=404, detail="文件不存在")

        mime = mimetypes.guess_type(candidate.name)[0] or "application/octet-stream"
        if candidate.name.endswith(".json"):
            mime = "application/json"
        elif candidate.name.endswith(".txt"):
            mime = "text/plain; charset=utf-8"
        allow_inline = bool(inline) and is_inline_safe_mime(mime)
        return FileResponse(
            candidate,
            media_type=mime,
            filename=candidate.name,
            content_disposition_type="inline" if allow_inline else "attachment",
            headers={
                "Content-Security-Policy": _FILE_CSP,
                "X-Content-Type-Options": "nosniff",
            },
        )

    # ------------------------------------------------------------------ 前端 SPA

    @app.get("/{full_path:path}", include_in_schema=False)
    async def spa_fallback(full_path: str):
        if full_path == "api" or full_path.startswith("api/"):
            raise HTTPException(status_code=404, detail="API 路由不存在")
        static_dir = find_static_dir()
        if static_dir is not None:
            base = static_dir.resolve()
            if full_path:
                candidate = (base / full_path).resolve()
                try:
                    candidate.relative_to(base)
                    inside = True
                except ValueError:
                    inside = False
                if inside and candidate.is_file():
                    return FileResponse(candidate)
            index = base / "index.html"
            if index.is_file():
                headers = {"Cache-Control": "no-cache"}
                return FileResponse(
                    index,
                    media_type="text/html; charset=utf-8",
                    headers=headers,
                )
        return HTMLResponse(
            "<!doctype html><html lang='zh-CN'><meta charset='utf-8'>"
            "<title>tg-msg-downloader</title>"
            "<body style='font-family:system-ui;padding:40px;background:#0b1220;color:#e5eefb'>"
            "<h2>前端尚未构建</h2>"
            "<p>请在 frontend 目录运行 <code>npm install &amp;&amp; npm run build</code>，"
            "或直接使用已打包的发布版本。</p></body></html>",
            status_code=503,
        )

    return app
