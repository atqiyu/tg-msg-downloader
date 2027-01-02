"""后台下载任务管理：进度、取消、历史与 SSE 订阅。"""

from __future__ import annotations

import asyncio
import copy
import json
import logging
import mimetypes
import re
import shutil
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Set
from urllib.parse import quote

from .. import __version__
from ..links import MessageTarget
from ..metadata import QualityNotFoundError
from .gateway import (
    friendly_connection_error,
    is_connection_error,
    is_session_locked_error,
    session_locked_message,
)

log = logging.getLogger("tgmsg.web.tasks")

TERMINAL_STATUSES = {"completed", "failed", "cancelled"}
_METADATA_FILES = (
    "message.json",
    "message.txt",
    "album.json",
    "album.txt",
    "comments.json",
    "comments.txt",
)

# 只有这些 MIME 类型允许在浏览器内联预览；明确排除 SVG/HTML 等可执行脚本的类型
INLINE_IMAGE_TYPES = {
    "image/jpeg",
    "image/png",
    "image/gif",
    "image/webp",
    "image/avif",
    "image/bmp",
}
_SSE_QUEUE_SIZE = 8
_HISTORY_FORMAT = "tgmsg-download-history"
_HISTORY_VERSION = 1
_MAX_IMPORT_TASKS = 10000
_TASK_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def is_inline_safe_mime(mime: str) -> bool:
    mime = (mime or "").split(";", 1)[0].strip().lower()
    return mime in INLINE_IMAGE_TYPES or mime.startswith(("video/", "audio/"))


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _clean_error(exc: BaseException) -> str:
    if isinstance(exc, QualityNotFoundError):
        return str(exc)
    if is_session_locked_error(exc):
        return session_locked_message()
    if is_connection_error(exc):
        return friendly_connection_error(exc)
    return str(exc).strip() or exc.__class__.__name__


def _normalize_imported_task(raw: Any) -> Optional[Dict[str, Any]]:
    """Validate an imported history record and fill legacy defaults."""
    if not isinstance(raw, dict):
        return None
    task_id = raw.get("id")
    if not isinstance(task_id, str):
        return None
    task_id = task_id.strip()
    if not _TASK_ID_RE.fullmatch(task_id):
        return None
    task = copy.deepcopy(raw)
    task["id"] = task_id
    status = task.get("status")
    if status not in TERMINAL_STATUSES:
        if status in ("queued", "running"):
            task["error"] = task.get("error") or "导入记录：任务未完成"
        else:
            task["error"] = task.get("error") or "导入记录状态无效"
        status = "failed"
    task["status"] = status
    now = _utc_now()
    task["created_at"] = str(task.get("created_at") or now)
    if task.get("started_at") is not None:
        task["started_at"] = str(task["started_at"])
    else:
        task["started_at"] = None
    task["finished_at"] = str(task.get("finished_at") or task["created_at"])
    task["cancel_requested"] = bool(task.get("cancel_requested"))
    request = task.get("request")
    if not isinstance(request, dict):
        request = {}
    request.setdefault("target", "")
    request.setdefault("chat", "")
    request.setdefault("message_id", 0)
    task["request"] = request
    progress = task.get("progress")
    if not isinstance(progress, dict):
        progress = {}
    progress.setdefault("stage", "completed" if status == "completed" else status)
    task["progress"] = progress
    logs = task.get("logs")
    task["logs"] = [entry for entry in logs if isinstance(entry, dict)] if isinstance(logs, list) else []
    result = task.get("result")
    if result is not None and not isinstance(result, dict):
        result = None
    task["result"] = result
    error = task.get("error")
    if error is not None and not isinstance(error, str):
        task["error"] = str(error)
    return task


class DownloadTaskManager:
    def __init__(
        self,
        gateway,
        history_path: Optional[str | Path] = None,
        *,
        max_history: Optional[int] = None,
        max_concurrent: int = 2,
    ):
        self.gateway = gateway
        self.history_path = Path(history_path) if history_path else None
        self.max_history = max_history
        self._semaphore = asyncio.Semaphore(max_concurrent)
        self._tasks: Dict[str, Dict[str, Any]] = {}
        self._order: List[str] = []
        self._async_tasks: Dict[str, asyncio.Task] = {}
        self._subscribers: Dict[str, Set[asyncio.Queue]] = {}
        self._load_history()

    # ------------------------------------------------------------------ 持久化

    def _load_history(self) -> None:
        if self.history_path is None or not self.history_path.is_file():
            return
        try:
            payload = json.loads(self.history_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            log.warning("读取下载历史失败 %s: %s", self.history_path, exc)
            return
        items = payload.get("tasks") if isinstance(payload, dict) else payload
        if not isinstance(items, list):
            return
        dirty = False
        for raw in items:
            if not isinstance(raw, dict) or not raw.get("id"):
                continue
            task = raw
            if task.get("status") not in TERMINAL_STATUSES:
                task["status"] = "failed"
                task["error"] = "应用重启，任务已中断"
                task["finished_at"] = task.get("finished_at") or _utc_now()
                dirty = True
            task.setdefault("logs", [])
            task.setdefault("progress", {"stage": "finished", "percent": None})
            self._tasks[task["id"]] = task
            self._order.append(task["id"])
        if dirty:
            self._persist()

    def _persist(self) -> None:
        if self.history_path is None:
            return
        terminal = [
            copy.deepcopy(self._tasks[task_id])
            for task_id in self._order
            if task_id in self._tasks
            and self._tasks[task_id].get("status") in TERMINAL_STATUSES
        ]
        if self.max_history is not None and self.max_history > 0:
            terminal = terminal[: self.max_history]
        try:
            self.history_path.parent.mkdir(parents=True, exist_ok=True)
            temp_path = self.history_path.with_name(self.history_path.name + ".tmp")
            temp_path.write_text(
                json.dumps({"tasks": terminal}, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            temp_path.replace(self.history_path)
        except OSError as exc:
            log.warning("保存下载历史失败: %s", exc)

    # ------------------------------------------------------------------ 查询/订阅

    def get(self, task_id: str) -> Dict[str, Any]:
        if task_id not in self._tasks:
            raise KeyError(task_id)
        return copy.deepcopy(self._tasks[task_id])

    def list_tasks(self, limit: Optional[int] = 50) -> List[Dict[str, Any]]:
        result = []
        for task_id in self._order:
            task = self._tasks.get(task_id)
            if task is not None:
                result.append(copy.deepcopy(task))
            if limit is not None and limit > 0 and len(result) >= limit:
                break
        return result

    # ------------------------------------------------------------------ 导入/导出

    def _sort_order_by_created(self) -> None:
        def sort_key(task_id: str) -> float:
            created = str(self._tasks.get(task_id, {}).get("created_at") or "")
            try:
                parsed = datetime.fromisoformat(created.replace("Z", "+00:00"))
                if parsed.tzinfo is None:
                    parsed = parsed.replace(tzinfo=timezone.utc)
                return parsed.timestamp()
            except ValueError:
                return 0.0

        self._order.sort(key=sort_key, reverse=True)

    def export_history(self) -> Dict[str, Any]:
        tasks_out = [
            copy.deepcopy(self._tasks[task_id])
            for task_id in self._order
            if task_id in self._tasks
            and self._tasks[task_id].get("status") in TERMINAL_STATUSES
        ]
        return {
            "format": _HISTORY_FORMAT,
            "version": _HISTORY_VERSION,
            "exported_at": _utc_now(),
            "app_version": __version__,
            "task_count": len(tasks_out),
            "tasks": tasks_out,
        }

    def import_history(self, payload: Any, *, mode: str = "merge") -> Dict[str, Any]:
        if mode not in ("merge", "replace"):
            raise ValueError("导入模式无效")
        if isinstance(payload, dict):
            fmt = payload.get("format")
            if fmt is not None and fmt != _HISTORY_FORMAT:
                raise ValueError("不是有效的下载记录文件")
            version = payload.get("version")
            if version is not None and version != _HISTORY_VERSION:
                raise ValueError(f"不支持的下载记录版本: {version}")
            raw_tasks = payload.get("tasks")
        else:
            raw_tasks = payload
        if not isinstance(raw_tasks, list):
            raise ValueError("导入文件缺少 tasks 列表")
        if len(raw_tasks) > _MAX_IMPORT_TASKS:
            raise ValueError(f"导入记录过多（最多 {_MAX_IMPORT_TASKS} 条）")
        normalized: List[Dict[str, Any]] = []
        skipped = 0
        for raw in raw_tasks:
            task = _normalize_imported_task(raw)
            if task is None:
                skipped += 1
                continue
            normalized.append(task)
        if raw_tasks and not normalized:
            raise ValueError("导入文件中没有有效的下载记录")
        if mode == "replace":
            if self.has_active():
                raise ValueError("当前有正在进行的下载任务，无法覆盖下载记录")
            self._tasks = {}
            self._order = []
        imported = 0
        duplicates = 0
        for task in normalized:
            task_id = task["id"]
            if task_id in self._tasks:
                duplicates += 1
                continue
            self._tasks[task_id] = task
            self._order.append(task_id)
            imported += 1
        self._sort_order_by_created()
        self._persist()
        return {
            "mode": mode,
            "imported": imported,
            "duplicates": duplicates,
            "skipped": skipped,
            "total": len(self._tasks),
        }

    # ------------------------------------------------------------------ 删除记录

    @staticmethod
    def _safe_task_output_dir(task: Dict[str, Any]) -> Optional[Path]:
        """Resolve a task's output dir only when it is strictly inside its output root."""
        request = task.get("request") or {}
        result = task.get("result") or {}
        raw_base = request.get("output_dir")
        raw_target = result.get("output_dir")
        if not raw_base or not raw_target:
            return None
        try:
            base = Path(str(raw_base)).expanduser().resolve()
            target = Path(str(raw_target)).expanduser().resolve()
            target.relative_to(base)
        except (OSError, ValueError):
            return None
        if target == base:
            return None
        return target

    def delete_tasks(
        self, task_ids: List[Any], *, delete_files: bool = False
    ) -> Dict[str, Any]:
        if not isinstance(task_ids, list):
            raise ValueError("任务 ID 列表格式无效")
        selected: List[str] = []
        seen: Set[str] = set()
        for raw in task_ids:
            if not isinstance(raw, str):
                continue
            task_id = raw.strip()
            if not task_id or task_id in seen:
                continue
            seen.add(task_id)
            selected.append(task_id)
        if not selected:
            raise ValueError("请选择要删除的下载记录")
        if len(selected) > 1000:
            raise ValueError("一次最多删除 1000 条下载记录")
        deleted: List[str] = []
        missing: List[str] = []
        skipped: List[Dict[str, str]] = []
        deleted_dirs: List[str] = []
        file_errors: List[str] = []
        exported_locations: List[str] = []
        for task_id in selected:
            task = self._tasks.get(task_id)
            if task is None:
                missing.append(task_id)
                continue
            if task.get("status") not in TERMINAL_STATUSES:
                skipped.append(
                    {"id": task_id, "reason": "任务正在进行中，请先取消任务"}
                )
                continue
            if delete_files:
                result = task.get("result") or {}
                artifacts = result.get("artifacts")
                if isinstance(artifacts, list):
                    for artifact in artifacts:
                        if not isinstance(artifact, dict):
                            continue
                        location = str(artifact.get("exported_to") or "").strip()
                        if artifact.get("exported") and location and location not in exported_locations:
                            exported_locations.append(location)
                target_dir = self._safe_task_output_dir(task)
                if target_dir is not None:
                    try:
                        if target_dir.is_symlink():
                            file_errors.append(f"{target_dir}: 拒绝删除符号链接目录")
                        elif target_dir.is_dir():
                            shutil.rmtree(target_dir)
                            deleted_dirs.append(str(target_dir))
                            base = Path(str(task["request"]["output_dir"])).expanduser().resolve()
                            parent = target_dir.parent
                            if parent != base and parent.is_dir():
                                try:
                                    parent.rmdir()
                                except OSError:
                                    pass
                        elif target_dir.exists():
                            file_errors.append(f"{target_dir}: 不是目录，跳过删除")
                    except OSError as exc:
                        log.warning("删除任务输出目录失败 %s: %s", target_dir, exc)
                        file_errors.append(f"{target_dir}: {exc}")
            self._tasks.pop(task_id, None)
            try:
                self._order.remove(task_id)
            except ValueError:
                pass
            self._subscribers.pop(task_id, None)
            deleted.append(task_id)
        if deleted:
            self._persist()
        return {
            "deleted": deleted,
            "missing": missing,
            "skipped": skipped,
            "deleted_dirs": deleted_dirs,
            "file_errors": file_errors,
            "exported_locations": exported_locations,
            "delete_files": bool(delete_files),
            "total": len(self._tasks),
        }

    def has_active(self) -> bool:
        return any(
            task.get("status") not in TERMINAL_STATUSES
            for task in self._tasks.values()
        )

    def active_count(self) -> int:
        return sum(
            1
            for task in self._tasks.values()
            if task.get("status") not in TERMINAL_STATUSES
        )

    def subscribe(self, task_id: str):
        if task_id not in self._tasks:
            raise KeyError(task_id)
        queue: asyncio.Queue = asyncio.Queue(maxsize=_SSE_QUEUE_SIZE)
        self._subscribers.setdefault(task_id, set()).add(queue)
        return queue, copy.deepcopy(self._tasks[task_id])

    def unsubscribe(self, task_id: str, queue: asyncio.Queue) -> None:
        subscribers = self._subscribers.get(task_id)
        if not subscribers:
            return
        subscribers.discard(queue)
        if not subscribers:
            self._subscribers.pop(task_id, None)

    def _publish(self, task: Dict[str, Any]) -> None:
        subscribers = self._subscribers.get(task["id"])
        if not subscribers:
            return
        payload = copy.deepcopy(task)
        for queue in list(subscribers):
            # 每个事件都是完整快照，队列满时丢弃最旧的事件，保证最新状态/终态能进入队列
            if queue.full():
                try:
                    queue.get_nowait()
                except asyncio.QueueEmpty:
                    pass
            try:
                queue.put_nowait(payload)
            except Exception:  # noqa: BLE001
                pass

    # ------------------------------------------------------------------ 任务操作

    @staticmethod
    def _log(task: Dict[str, Any], level: str, message: str) -> None:
        logs = task.setdefault("logs", [])
        logs.append({"time": _utc_now(), "level": level, "message": message})
        if len(logs) > 100:
            del logs[: len(logs) - 100]

    async def submit(
        self,
        target: MessageTarget,
        output_dir: str | Path,
        *,
        album: bool = True,
        comments: bool = False,
        comments_limit: Optional[int] = 100,
        no_media: bool = False,
        quality: Optional[str] = None,
        display_target: str = "",
    ) -> Dict[str, Any]:
        task_id = uuid.uuid4().hex[:12]
        now = _utc_now()
        request = {
            "target": display_target or f"{target.chat}/{target.message_id}",
            "chat": str(target.chat),
            "message_id": target.message_id,
            "album": bool(album),
            "comments": bool(comments),
            "comments_limit": comments_limit,
            "no_media": bool(no_media),
            "quality": quality,
            "output_dir": str(output_dir),
        }
        task: Dict[str, Any] = {
            "id": task_id,
            "status": "queued",
            "created_at": now,
            "started_at": None,
            "finished_at": None,
            "cancel_requested": False,
            "request": request,
            "progress": {
                "stage": "queued",
                "file_name": None,
                "message_id": None,
                "current": 0,
                "total": None,
                "percent": None,
                "speed": None,
                "eta": None,
            },
            "logs": [],
            "result": None,
            "error": None,
        }
        self._log(task, "info", "任务已创建，等待开始")
        self._tasks[task_id] = task
        self._order.insert(0, task_id)
        async_task = asyncio.create_task(self._run(task_id, target, Path(output_dir)))
        self._async_tasks[task_id] = async_task
        async_task.add_done_callback(
            lambda finished, tid=task_id: self._on_task_done(tid, finished)
        )
        return copy.deepcopy(task)

    def _on_task_done(self, task_id: str, finished: asyncio.Task) -> None:
        """兜底处理协程尚未开始就被取消/异常退出的情况，避免任务永久卡在 queued。"""
        current = self._tasks.get(task_id)
        if current is not None:
            if finished.cancelled() and current.get("status") not in TERMINAL_STATUSES:
                self._log(current, "warning", "任务已取消")
                self._finish(current, "cancelled")
            elif not finished.cancelled():
                try:
                    exc = finished.exception()
                except asyncio.CancelledError:
                    exc = None
                if exc is not None and current.get("status") not in TERMINAL_STATUSES:
                    current["error"] = _clean_error(exc)
                    self._log(current, "error", f"下载失败：{current['error']}")
                    self._finish(current, "failed")
            if current.get("status") in TERMINAL_STATUSES:
                current["finished_at"] = current.get("finished_at") or _utc_now()
                self._persist()
        self._async_tasks.pop(task_id, None)

    async def _run(self, task_id: str, target: MessageTarget, output_dir: Path) -> None:
        task = self._tasks[task_id]
        try:
            async with self._semaphore:
                if task.get("cancel_requested"):
                    self._log(task, "warning", "任务已取消")
                    self._finish(task, "cancelled")
                    return
                task["status"] = "running"
                task["started_at"] = _utc_now()
                task["progress"]["stage"] = "resolving"
                self._log(task, "info", "正在解析消息并连接 Telegram…")
                self._publish(task)

                loop = asyncio.get_running_loop()
                state = {
                    "file": None,
                    "last_emit": 0.0,
                    "sample_time": time.monotonic(),
                    "sample_bytes": 0,
                    "last_bytes": None,
                }

                def on_progress(info: Dict[str, Any]) -> None:
                    try:
                        loop.call_soon_threadsafe(
                            self._on_progress, task_id, info, state
                        )
                    except RuntimeError:
                        pass

                request = task["request"]
                result = await self.gateway.download_message(
                    target,
                    str(output_dir),
                    album=request["album"],
                    comments=request["comments"],
                    comments_limit=request["comments_limit"],
                    no_media=request["no_media"],
                    quality=request["quality"],
                    progress_callback=on_progress,
                )
                result = dict(result)
                result["artifacts"] = self._build_artifacts(task_id, result)
                task["result"] = result
                task["progress"].update(
                    {
                        "stage": "completed",
                        "percent": 100.0,
                        "eta": 0,
                    }
                )
                files_count = len(result.get("files") or [])
                self._log(
                    task,
                    "success",
                    f"下载完成：{result.get('chat_title', '')} / 消息 {result.get('message_id')}，"
                    f"媒体文件 {files_count} 个",
                )
                self._finish(task, "completed")
        except asyncio.CancelledError:
            current = self._tasks.get(task_id)
            if current is not None and current.get("status") not in TERMINAL_STATUSES:
                self._log(current, "warning", "任务已取消")
                self._finish(current, "cancelled")
        except Exception as exc:  # noqa: BLE001
            current = self._tasks.get(task_id)
            if current is not None and current.get("status") not in TERMINAL_STATUSES:
                current["error"] = _clean_error(exc)
                self._log(current, "error", f"下载失败：{current['error']}")
                self._finish(current, "failed")
        finally:
            current = self._tasks.get(task_id)
            if current is not None and current.get("status") in TERMINAL_STATUSES:
                current["finished_at"] = current.get("finished_at") or _utc_now()
                self._persist()

    def _finish(self, task: Dict[str, Any], status: str) -> None:
        task["status"] = status
        task["finished_at"] = _utc_now()
        progress = task.setdefault("progress", {})
        if status == "cancelled":
            progress["stage"] = "cancelled"
        elif status == "failed":
            progress["stage"] = "failed"
        self._publish(task)

    def _on_progress(
        self, task_id: str, info: Dict[str, Any], state: Dict[str, Any]
    ) -> None:
        task = self._tasks.get(task_id)
        if task is None or task.get("status") != "running":
            return
        now = time.monotonic()
        current = int(info.get("current") or 0)
        total = int(info.get("total") or 0) or None
        file_name = info.get("file_name") or ""
        message_id = info.get("message_id")

        new_file = state["file"] != file_name
        restarted = state["last_bytes"] is not None and current < state["last_bytes"]
        if new_file or restarted:
            state["file"] = file_name
            state["sample_time"] = now
            state["sample_bytes"] = current
            if new_file and file_name:
                self._log(task, "info", f"正在下载媒体：{file_name}")

        elapsed = max(now - state["sample_time"], 1e-6)
        delta = current - state["sample_bytes"]
        previous_speed = task["progress"].get("speed") or 0.0
        if elapsed >= 0.35 or (total is not None and current >= total):
            speed = max(delta, 0) / elapsed
            state["sample_time"] = now
            state["sample_bytes"] = current
        else:
            speed = previous_speed
        state["last_bytes"] = current

        percent = (
            round(max(0.0, min(100.0, current / total * 100.0)), 1)
            if total
            else None
        )
        eta = None
        if total is not None and speed > 0 and current < total:
            eta = max(0, int((total - current) / speed))
        task["progress"].update(
            {
                "stage": "downloading",
                "file_name": file_name or None,
                "message_id": message_id,
                "current": current,
                "total": total,
                "percent": percent,
                "speed": speed if speed > 0 else None,
                "eta": eta,
            }
        )
        if now - state["last_emit"] >= 0.12 or (
            total is not None and current >= total
        ):
            state["last_emit"] = now
            self._publish(task)

    def _build_artifacts(
        self, task_id: str, result: Dict[str, Any]
    ) -> List[Dict[str, Any]]:
        output = result.get("output_dir")
        if not output:
            return []
        base = Path(output)
        if not base.is_dir():
            return []
        relatives: List[str] = []
        for rel in result.get("files") or []:
            if rel not in relatives:
                relatives.append(rel)
        for name in _METADATA_FILES:
            if (base / name).is_file() and name not in relatives:
                relatives.append(name)

        artifacts: List[Dict[str, Any]] = []
        base_resolved = base.resolve()
        for rel in relatives:
            candidate = (base / rel).resolve()
            try:
                normalized = candidate.relative_to(base_resolved).as_posix()
            except ValueError:
                continue
            if not candidate.is_file():
                continue
            mime = mimetypes.guess_type(candidate.name)[0] or "application/octet-stream"
            if candidate.name.endswith(".json"):
                mime = "application/json"
            elif candidate.name.endswith(".txt"):
                mime = "text/plain; charset=utf-8"
            is_media = rel in (result.get("files") or []) or rel.startswith("media/")
            previewable = is_media and is_inline_safe_mime(mime)
            artifacts.append(
                {
                    "path": normalized,
                    "name": candidate.name,
                    "size": candidate.stat().st_size,
                    "mime": mime,
                    "kind": "media" if is_media else "metadata",
                    "previewable": previewable,
                    "exported": False,
                    "url": f"/api/tasks/{task_id}/files/{quote(normalized)}",
                }
            )
        return artifacts

    def mark_exported(self, task_id: str, items: List[Dict[str, Any]]) -> Dict[str, Any]:
        """Record exported artifacts; delete private copies of exported media only."""
        if task_id not in self._tasks:
            raise KeyError(task_id)
        task = self._tasks[task_id]
        if task.get("status") != "completed":
            raise ValueError("任务尚未完成，无法标记导出")
        result = task.get("result") or {}
        artifacts = result.get("artifacts")
        if not isinstance(artifacts, list):
            return copy.deepcopy(task)
        artifacts_by_path = {
            artifact.get("path"): artifact
            for artifact in artifacts
            if isinstance(artifact, dict) and isinstance(artifact.get("path"), str)
        }
        output = result.get("output_dir")
        base: Optional[Path] = None
        if output:
            try:
                base = Path(output).resolve()
            except OSError:
                base = None
        changed = False
        exported_media_count = 0
        for item in items:
            if not isinstance(item, dict):
                continue
            rel = str(item.get("path") or "").replace("\\", "/").strip()
            location = str(item.get("location") or "").strip()[:400]
            artifact = artifacts_by_path.get(rel)
            if artifact is None:
                continue
            is_media = artifact.get("kind") == "media"
            if is_media and base is not None:
                try:
                    candidate = (base / rel).resolve()
                    candidate.relative_to(base)
                except (OSError, ValueError):
                    candidate = None
                if candidate is not None and candidate.is_file():
                    try:
                        candidate.unlink()
                    except OSError as exc:
                        log.warning("删除已导出媒体失败 %s: %s", candidate, exc)
                    else:
                        parent = candidate.parent
                        while parent != base and parent.is_dir():
                            try:
                                parent.rmdir()
                            except OSError:
                                break
                            parent = parent.parent
            if not artifact.get("exported") and is_media:
                exported_media_count += 1
            artifact["exported"] = True
            if location:
                artifact["exported_to"] = location
            if is_media:
                artifact["previewable"] = False
            changed = True
        if changed:
            result["artifacts"] = artifacts
            task["result"] = result
            if exported_media_count:
                self._log(task, "info", f"已导出 {exported_media_count} 个媒体文件到系统媒体库")
            self._persist()
        return copy.deepcopy(task)

    async def cancel(self, task_id: str) -> Dict[str, Any]:
        if task_id not in self._tasks:
            raise KeyError(task_id)
        task = self._tasks[task_id]
        if task.get("status") in TERMINAL_STATUSES:
            raise ValueError("任务已结束，无法取消")
        if task.get("cancel_requested"):
            return copy.deepcopy(task)
        task["cancel_requested"] = True
        self._log(task, "info", "正在取消任务…")
        async_task = self._async_tasks.get(task_id)
        if async_task is not None and not async_task.done():
            async_task.cancel()
        self._publish(task)
        return copy.deepcopy(task)

    async def shutdown(self) -> None:
        pending = [
            task for task in self._async_tasks.values() if not task.done()
        ]
        for task in pending:
            task.cancel()
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)
        # 让 add_done_callback 有机会执行
        await asyncio.sleep(0)
        for task in self._tasks.values():
            if task.get("status") not in TERMINAL_STATUSES:
                self._log(task, "warning", "任务已取消")
                self._finish(task, "cancelled")
                self._persist()
        self._subscribers.clear()
