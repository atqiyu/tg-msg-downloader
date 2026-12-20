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


if __name__ == "__main__":
    unittest.main()
