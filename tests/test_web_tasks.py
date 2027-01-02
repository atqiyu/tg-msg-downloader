import asyncio
import json
import tempfile
import unittest
from pathlib import Path

from tgmsg.links import MessageTarget
from tgmsg.metadata import QualityNotFoundError
from tgmsg.web.tasks import DownloadTaskManager


class TaskGateway:
    def __init__(self, mode="ok"):
        self.mode = mode
        self.calls = []
        self.started = asyncio.Event()

    async def download_message(self, target, output_dir, **kwargs):
        self.calls.append((target, output_dir, kwargs))
        progress_callback = kwargs.get("progress_callback")
        base = Path(output_dir) / "testchat" / str(target.message_id)
        if self.mode == "fail":
            raise RuntimeError("模拟下载失败")
        if self.mode == "quality_fail":
            raise QualityNotFoundError("未找到画质 360p，可用画质: 1080p, 720p")
        if self.mode == "slow":
            self.started.set()
            for step in range(200):
                if progress_callback:
                    progress_callback(
                        {
                            "file_name": "slow.mp4",
                            "message_id": target.message_id,
                            "current": step * 100,
                            "total": 20000,
                        }
                    )
                await asyncio.sleep(0.01)
        else:
            if progress_callback:
                progress_callback(
                    {
                        "file_name": "clip_720p.mp4",
                        "message_id": target.message_id,
                        "current": 0,
                        "total": 1000,
                    }
                )
            await asyncio.sleep(0)
            if progress_callback:
                progress_callback(
                    {
                        "file_name": "clip_720p.mp4",
                        "message_id": target.message_id,
                        "current": 600,
                        "total": 1000,
                    }
                )
            await asyncio.sleep(0)
            if progress_callback:
                progress_callback(
                    {
                        "file_name": "clip_720p.mp4",
                        "message_id": target.message_id,
                        "current": 1000,
                        "total": 1000,
                    }
                )

        media_dir = base / "media" / str(target.message_id)
        media_dir.mkdir(parents=True, exist_ok=True)
        (media_dir / "clip_720p.mp4").write_bytes(b"video-bytes")
        meta = {
            "id": target.message_id,
            "chat_title": "Test Chat",
            "text": "hello",
            "media": {"file_name": "clip_720p.mp4"},
            "downloaded_files": [f"media/{target.message_id}/clip_720p.mp4"],
        }
        (base / "message.json").write_text(
            json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        (base / "message.txt").write_text("hello\n", encoding="utf-8")
        if kwargs.get("comments"):
            (base / "comments.json").write_text("[]\n", encoding="utf-8")
            (base / "comments.txt").write_text("comments\n", encoding="utf-8")
        return {
            "chat_title": "Test Chat",
            "chat_id": -1001,
            "message_id": target.message_id,
            "message_ids": [target.message_id],
            "output_dir": str(base),
            "files": [f"media/{target.message_id}/clip_720p.mp4"],
            "comments_count": 0,
            "metadata": meta,
        }


async def wait_terminal(manager, task_id, timeout=3.0):
    deadline = asyncio.get_event_loop().time() + timeout
    while asyncio.get_event_loop().time() < deadline:
        task = manager.get(task_id)
        if task["status"] in ("completed", "failed", "cancelled"):
            return task
        await asyncio.sleep(0.01)
    raise AssertionError(f"task {task_id} did not finish in time")


class TaskManagerTests(unittest.IsolatedAsyncioTestCase):
    async def test_submit_progress_artifacts_and_subscription(self):
        with tempfile.TemporaryDirectory() as tmp:
            gateway = TaskGateway()
            history = Path(tmp) / "history.json"
            manager = DownloadTaskManager(gateway, history)
            task = await manager.submit(
                MessageTarget(chat="testchat", message_id=100),
                Path(tmp) / "out",
                quality="720p",
                comments=True,
                comments_limit=5,
                display_target="testchat:100",
            )
            queue, snapshot = manager.subscribe(task["id"])
            self.assertEqual(snapshot["id"], task["id"])
            self.assertEqual(snapshot["request"]["quality"], "720p")
            self.assertEqual(snapshot["request"]["comments_limit"], 5)
            self.assertTrue(manager.has_active())
            self.assertEqual(manager.active_count(), 1)

            events = []
            while True:
                event = await asyncio.wait_for(queue.get(), timeout=2)
                events.append(event)
                if event["status"] == "completed":
                    break

            self.assertEqual(events[-1]["progress"]["percent"], 100.0)
            self.assertTrue(any(e["progress"]["stage"] == "downloading" for e in events))
            completed = manager.get(task["id"])
            self.assertEqual(completed["status"], "completed")
            self.assertFalse(manager.has_active())
            result = completed["result"]
            self.assertEqual(result["chat_title"], "Test Chat")
            self.assertEqual(result["metadata"]["text"], "hello")
            artifacts = result["artifacts"]
            paths = {a["path"]: a for a in artifacts}
            self.assertIn("media/100/clip_720p.mp4", paths)
            self.assertIn("message.json", paths)
            self.assertIn("message.txt", paths)
            self.assertIn("comments.json", paths)
            self.assertEqual(paths["media/100/clip_720p.mp4"]["kind"], "media")
            self.assertTrue(paths["media/100/clip_720p.mp4"]["previewable"])
            self.assertEqual(paths["message.json"]["kind"], "metadata")
            self.assertEqual(paths["message.json"]["mime"], "application/json")
            self.assertTrue(paths["media/100/clip_720p.mp4"]["url"].startswith("/api/tasks/"))
            self.assertEqual(paths["media/100/clip_720p.mp4"]["size"], len(b"video-bytes"))

            # 日志包含阶段信息
            messages = [entry["message"] for entry in completed["logs"]]
            self.assertTrue(any("正在下载媒体" in message for message in messages))
            self.assertTrue(any("下载完成" in message for message in messages))

            # 历史持久化
            stored = json.loads(history.read_text(encoding="utf-8"))
            self.assertEqual(len(stored["tasks"]), 1)
            self.assertEqual(stored["tasks"][0]["id"], task["id"])

            # 订阅结束后的任务会立即收到快照并结束
            queue2, snapshot2 = manager.subscribe(task["id"])
            self.assertEqual(snapshot2["status"], "completed")
            manager.unsubscribe(task["id"], queue2)
            manager.unsubscribe(task["id"], queue)
            await manager.shutdown()

    async def test_failure_and_history_reload(self):
        with tempfile.TemporaryDirectory() as tmp:
            gateway = TaskGateway(mode="fail")
            history = Path(tmp) / "history.json"
            manager = DownloadTaskManager(gateway, history)
            task = await manager.submit(MessageTarget(chat="testchat", message_id=5), tmp)
            done = await wait_terminal(manager, task["id"])
            self.assertEqual(done["status"], "failed")
            self.assertIn("模拟下载失败", done["error"])
            self.assertTrue(any("下载失败" in log["message"] for log in done["logs"]))
            await manager.shutdown()

            reloaded = DownloadTaskManager(TaskGateway(), history)
            stored = reloaded.get(task["id"])
            self.assertEqual(stored["status"], "failed")
            self.assertEqual(stored["error"], "模拟下载失败")
            self.assertEqual(len(reloaded.list_tasks()), 1)
            await reloaded.shutdown()

    async def test_quality_error_message_is_preserved(self):
        with tempfile.TemporaryDirectory() as tmp:
            manager = DownloadTaskManager(TaskGateway(mode="quality_fail"), Path(tmp) / "h.json")
            task = await manager.submit(MessageTarget(chat="testchat", message_id=5), tmp)
            done = await wait_terminal(manager, task["id"])
            self.assertEqual(done["status"], "failed")
            self.assertIn("未找到画质 360p", done["error"])
            await manager.shutdown()

    async def test_cancel_running_task(self):
        with tempfile.TemporaryDirectory() as tmp:
            gateway = TaskGateway(mode="slow")
            manager = DownloadTaskManager(gateway, Path(tmp) / "history.json")
            task = await manager.submit(MessageTarget(chat="testchat", message_id=8), tmp)
            await asyncio.wait_for(gateway.started.wait(), timeout=2)
            await manager.cancel(task["id"])
            done = await wait_terminal(manager, task["id"])
            self.assertEqual(done["status"], "cancelled")
            self.assertTrue(done["cancel_requested"])
            self.assertEqual(done["progress"]["stage"], "cancelled")
            self.assertTrue(any("任务已取消" in log["message"] for log in done["logs"]))
            with self.assertRaises(ValueError):
                await manager.cancel(task["id"])
            with self.assertRaises(KeyError):
                manager.get("missing")
            await manager.shutdown()

    async def test_cancel_immediately_after_submit(self):
        with tempfile.TemporaryDirectory() as tmp:
            manager = DownloadTaskManager(
                TaskGateway(mode="slow"), Path(tmp) / "history.json"
            )
            task = await manager.submit(MessageTarget(chat="testchat", message_id=11), tmp)
            first = await manager.cancel(task["id"])
            second = await manager.cancel(task["id"])  # 幂等
            self.assertTrue(first["cancel_requested"])
            self.assertEqual(second["cancel_requested"], True)
            done = await wait_terminal(manager, task["id"])
            self.assertEqual(done["status"], "cancelled")
            self.assertFalse(manager.has_active())
            self.assertEqual(manager.active_count(), 0)
            self.assertEqual(
                sum(1 for log in done["logs"] if "任务已取消" in log["message"]), 1
            )
            with self.assertRaises(ValueError):
                await manager.cancel(task["id"])
            await manager.shutdown()

    async def test_shutdown_immediately_after_submit(self):
        with tempfile.TemporaryDirectory() as tmp:
            manager = DownloadTaskManager(
                TaskGateway(mode="slow"), Path(tmp) / "history.json"
            )
            task = await manager.submit(MessageTarget(chat="testchat", message_id=12), tmp)
            await manager.shutdown()
            done = manager.get(task["id"])
            self.assertEqual(done["status"], "cancelled")
            self.assertFalse(manager.has_active())

    async def test_unsafe_mime_types_are_not_previewable(self):
        with tempfile.TemporaryDirectory() as tmp:
            manager = DownloadTaskManager(TaskGateway(), Path(tmp) / "history.json")
            media_dir = Path(tmp) / "out" / "media" / "1"
            media_dir.mkdir(parents=True)
            files = []
            for name, content in (
                ("evil.svg", "<svg onload=alert(1)>"),
                ("page.html", "<script>alert(1)</script>"),
                ("ok.jpg", "jpg"),
                ("ok.mp4", "mp4"),
            ):
                (media_dir / name).write_text(content, encoding="utf-8")
                files.append(f"media/1/{name}")
            artifacts = {
                artifact["path"]: artifact
                for artifact in manager._build_artifacts(
                    "tid",
                    {"output_dir": str(Path(tmp) / "out"), "files": files},
                )
            }
            self.assertFalse(artifacts["media/1/evil.svg"]["previewable"])
            self.assertFalse(artifacts["media/1/page.html"]["previewable"])
            self.assertTrue(artifacts["media/1/ok.jpg"]["previewable"])
            self.assertTrue(artifacts["media/1/ok.mp4"]["previewable"])
            await manager.shutdown()

    async def test_restart_marks_unfinished_task_interrupted(self):
        with tempfile.TemporaryDirectory() as tmp:
            history = Path(tmp) / "history.json"
            history.write_text(
                json.dumps(
                    {
                        "tasks": [
                            {
                                "id": "abc123",
                                "status": "running",
                                "created_at": "2026-01-01T00:00:00+00:00",
                                "request": {"target": "chat/1", "message_id": 1},
                                "progress": {"stage": "downloading"},
                                "logs": [],
                            }
                        ]
                    }
                ),
                encoding="utf-8",
            )
            manager = DownloadTaskManager(TaskGateway(), history)
            task = manager.get("abc123")
            self.assertEqual(task["status"], "failed")
            self.assertIn("应用重启", task["error"])
            stored = json.loads(history.read_text(encoding="utf-8"))
            self.assertEqual(stored["tasks"][0]["status"], "failed")
            await manager.shutdown()

    async def test_shutdown_cancels_pending_tasks(self):
        with tempfile.TemporaryDirectory() as tmp:
            gateway = TaskGateway(mode="slow")
            manager = DownloadTaskManager(gateway, Path(tmp) / "history.json")
            task = await manager.submit(MessageTarget(chat="testchat", message_id=9), tmp)
            await asyncio.wait_for(gateway.started.wait(), timeout=2)
            await manager.shutdown()
            self.assertEqual(manager.get(task["id"])["status"], "cancelled")

    async def test_history_is_not_truncated_to_80(self):
        with tempfile.TemporaryDirectory() as tmp:
            history = Path(tmp) / "history.json"
            seeded = [
                {
                    "id": f"seed{i:03d}",
                    "status": "completed",
                    "created_at": f"2026-01-01T00:{i // 60:02d}:{i % 60:02d}+00:00",
                    "finished_at": f"2026-01-01T00:{i // 60:02d}:{i % 60:02d}+00:00",
                    "request": {"target": f"chat/{i}", "message_id": i + 1},
                    "progress": {"stage": "completed"},
                    "logs": [],
                    "result": None,
                    "error": None,
                }
                for i in range(90)
            ]
            history.write_text(
                json.dumps({"tasks": seeded}, ensure_ascii=False), encoding="utf-8"
            )
            manager = DownloadTaskManager(TaskGateway(), history)
            self.assertEqual(len(manager.list_tasks(0)), 90)
            task = await manager.submit(
                MessageTarget(chat="testchat", message_id=12), Path(tmp) / "out"
            )
            await wait_terminal(manager, task["id"])
            stored = json.loads(history.read_text(encoding="utf-8"))
            self.assertEqual(len(stored["tasks"]), 91)
            self.assertEqual(len(manager.list_tasks(0)), 91)
            self.assertEqual(len(manager.list_tasks(3)), 3)
            reloaded = DownloadTaskManager(TaskGateway(), history)
            self.assertEqual(len(reloaded.list_tasks(0)), 91)
            await manager.shutdown()
            await reloaded.shutdown()

    async def test_export_import_history_merge_and_replace(self):
        with tempfile.TemporaryDirectory() as tmp:
            history = Path(tmp) / "history.json"
            manager = DownloadTaskManager(TaskGateway(), history)
            first = await manager.submit(
                MessageTarget(chat="testchat", message_id=21), Path(tmp) / "out"
            )
            second = await manager.submit(
                MessageTarget(chat="testchat", message_id=22), Path(tmp) / "out"
            )
            await wait_terminal(manager, first["id"])
            await wait_terminal(manager, second["id"])
            exported = manager.export_history()
            self.assertEqual(exported["format"], "tgmsg-download-history")
            self.assertEqual(exported["version"], 1)
            self.assertEqual(exported["task_count"], 2)
            self.assertEqual(
                {t["id"] for t in exported["tasks"]}, {first["id"], second["id"]}
            )

            # 导入到空管理器
            restored = DownloadTaskManager(TaskGateway(), Path(tmp) / "restored.json")
            summary = restored.import_history(exported)
            self.assertEqual(summary["imported"], 2)
            self.assertEqual(summary["duplicates"], 0)
            self.assertEqual(summary["total"], 2)
            self.assertEqual(restored.get(first["id"])["status"], "completed")
            self.assertEqual(
                {t["id"] for t in restored.list_tasks(0)},
                {first["id"], second["id"]},
            )
            persisted = json.loads(
                (Path(tmp) / "restored.json").read_text(encoding="utf-8")
            )
            self.assertEqual(len(persisted["tasks"]), 2)

            # 合并导入跳过重复
            again = restored.import_history(exported, mode="merge")
            self.assertEqual(again["imported"], 0)
            self.assertEqual(again["duplicates"], 2)

            # 无效条目跳过；非终态被规整为失败；有效条目导入
            extra = {
                "id": "imported001",
                "status": "running",
                "created_at": "2026-02-01T00:00:00+00:00",
                "request": {"target": "chat/99", "message_id": 99},
            }
            summary = restored.import_history(
                {"format": "tgmsg-download-history", "version": 1, "tasks": [
                    extra,
                    {"id": "../bad", "status": "completed"},
                    {"id": "bad status", "status": "completed"},
                    "not-a-dict",
                ]}
            )
            self.assertEqual(summary["imported"], 1)
            self.assertEqual(summary["skipped"], 3)
            imported = restored.get("imported001")
            self.assertEqual(imported["status"], "failed")
            self.assertIn("未完成", imported["error"])

            # 替换模式清空旧记录
            replacement = {
                "tasks": [
                    {
                        "id": "only001",
                        "status": "cancelled",
                        "created_at": "2026-03-01T00:00:00+00:00",
                        "request": {"target": "chat/1", "message_id": 1},
                    }
                ]
            }
            summary = restored.import_history(replacement, mode="replace")
            self.assertEqual(summary["imported"], 1)
            self.assertEqual(summary["total"], 1)
            self.assertEqual(restored.list_tasks(0)[0]["id"], "only001")
            with self.assertRaises(ValueError):
                restored.import_history({"format": "wrong", "tasks": []})
            with self.assertRaises(ValueError):
                restored.import_history({"tasks": "oops"})
            with self.assertRaises(ValueError):
                restored.import_history({"tasks": [{"id": "x"}]}, mode="invalid")
            await manager.shutdown()
            await restored.shutdown()


    async def test_delete_history_records_and_optional_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            history = Path(tmp) / "history.json"
            manager = DownloadTaskManager(TaskGateway(), history)
            out = Path(tmp) / "out"
            first = await manager.submit(
                MessageTarget(chat="testchat", message_id=41), out
            )
            second = await manager.submit(
                MessageTarget(chat="testchat", message_id=42), out
            )
            third = await manager.submit(
                MessageTarget(chat="testchat", message_id=43), out
            )
            await wait_terminal(manager, first["id"])
            await wait_terminal(manager, second["id"])
            await wait_terminal(manager, third["id"])
            dir1 = Path(manager.get(first["id"])["result"]["output_dir"])
            dir2 = Path(manager.get(second["id"])["result"]["output_dir"])
            dir3 = Path(manager.get(third["id"])["result"]["output_dir"])
            location = "Movies/tgmsgdown/Test Chat/43/clip_720p.mp4"
            manager.mark_exported(
                third["id"],
                [{"path": "media/43/clip_720p.mp4", "location": location}],
            )

            # 仅删除记录：保留内容目录
            summary = manager.delete_tasks([first["id"]], delete_files=False)
            self.assertEqual(summary["deleted"], [first["id"]])
            self.assertEqual(summary["missing"], [])
            self.assertEqual(summary["exported_locations"], [])
            self.assertFalse(summary["delete_files"])
            self.assertTrue(dir1.is_dir())
            with self.assertRaises(KeyError):
                manager.get(first["id"])

            # 重复 ID 去重；不存在的 ID 进入 missing
            summary = manager.delete_tasks(
                [second["id"], "missing-id", second["id"]], delete_files=False
            )
            self.assertEqual(summary["deleted"], [second["id"]])
            self.assertEqual(summary["missing"], ["missing-id"])
            self.assertTrue(dir2.is_dir())

            # 删除记录并删除私有目录 + 收集已导出媒体位置
            summary = manager.delete_tasks([third["id"]], delete_files=True)
            self.assertEqual(summary["deleted"], [third["id"]])
            self.assertEqual(summary["exported_locations"], [location])
            self.assertFalse(dir3.exists())
            self.assertIn(str(dir3.resolve()), summary["deleted_dirs"])
            self.assertEqual(summary["file_errors"], [])
            self.assertEqual(summary["total"], 0)

            stored = json.loads(history.read_text(encoding="utf-8"))
            self.assertEqual(stored["tasks"], [])
            reloaded = DownloadTaskManager(TaskGateway(), history)
            self.assertEqual(reloaded.list_tasks(0), [])
            with self.assertRaises(ValueError):
                manager.delete_tasks([], delete_files=True)
            with self.assertRaises(ValueError):
                manager.delete_tasks("not-a-list", delete_files=True)
            await manager.shutdown()
            await reloaded.shutdown()

    async def test_delete_active_task_and_unsafe_output_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            gateway = TaskGateway(mode="slow")
            manager = DownloadTaskManager(gateway, Path(tmp) / "history.json")
            task = await manager.submit(
                MessageTarget(chat="testchat", message_id=50), Path(tmp) / "out"
            )
            await asyncio.wait_for(gateway.started.wait(), timeout=2)
            summary = manager.delete_tasks([task["id"]], delete_files=True)
            self.assertEqual(summary["deleted"], [])
            self.assertEqual(len(summary["skipped"]), 1)
            self.assertEqual(summary["skipped"][0]["id"], task["id"])
            self.assertIn("正在进行", summary["skipped"][0]["reason"])
            self.assertIn(task["id"], manager._tasks)
            await manager.shutdown()

        with tempfile.TemporaryDirectory() as tmp:
            manager = DownloadTaskManager(TaskGateway(), Path(tmp) / "history.json")
            task = await manager.submit(
                MessageTarget(chat="testchat", message_id=51), Path(tmp) / "out"
            )
            await wait_terminal(manager, task["id"])
            outside = Path(tmp) / "outside"
            outside.mkdir()
            keep = outside / "keep.txt"
            keep.write_text("keep", encoding="utf-8")
            manager._tasks[task["id"]]["result"]["output_dir"] = str(outside)
            summary = manager.delete_tasks([task["id"]], delete_files=True)
            self.assertEqual(summary["deleted"], [task["id"]])
            self.assertTrue(keep.is_file())
            self.assertEqual(summary["deleted_dirs"], [])
            await manager.shutdown()


if __name__ == "__main__":
    unittest.main()
