import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tgmsg.web import server
from tgmsg.web.server import InstanceLock

REPO_ROOT = Path(__file__).resolve().parents[1]


class InstanceLockTests(unittest.TestCase):
    def test_lock_blocks_second_instance_and_releases(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / ".tgmsg-web.lock"
            first = InstanceLock(path)
            second = InstanceLock(path)
            first.acquire()
            try:
                with self.assertRaises(OSError) as ctx:
                    second.acquire()
                self.assertIn("已经有一个 tgmsg-web 实例", str(ctx.exception))
            finally:
                first.release()
            # 释放后其他实例可以获取锁
            second.acquire()
            second.release()

    def test_context_manager_and_idempotent_acquire(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / ".tgmsg-web.lock"
            with InstanceLock(path) as lock:
                lock.acquire()  # 幂等
                with self.assertRaises(OSError):
                    InstanceLock(path).acquire()
            # 退出上下文后可再次获取
            again = InstanceLock(path)
            again.acquire()
            again.release()
            again.release()  # 幂等释放

    def test_lock_is_exclusive_across_processes(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / ".tgmsg-web.lock"
            env = dict(os.environ)
            existing = env.get("PYTHONPATH")
            env["PYTHONPATH"] = (
                str(REPO_ROOT)
                if not existing
                else str(REPO_ROOT) + os.pathsep + existing
            )
            script = (
                "import sys\n"
                "from tgmsg.web.server import InstanceLock\n"
                "lock = InstanceLock(sys.argv[1])\n"
                "lock.acquire()\n"
                "print('locked', flush=True)\n"
                "sys.stdin.readline()\n"
            )
            proc = subprocess.Popen(
                [sys.executable, "-c", script, str(path)],
                cwd=str(REPO_ROOT),
                env=env,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            try:
                line = proc.stdout.readline().strip()
                self.assertEqual(line, "locked")
                with self.assertRaises(OSError):
                    InstanceLock(path).acquire()
            finally:
                try:
                    if proc.stdin is not None:
                        proc.stdin.write("stop\n")
                        proc.stdin.flush()
                        proc.stdin.close()
                except OSError:
                    pass
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=5)
                if proc.stdout is not None:
                    proc.stdout.close()
                if proc.stderr is not None:
                    proc.stderr.close()
            lock = InstanceLock(path)
            lock.acquire()
            lock.release()

    def test_main_releases_lock_when_startup_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(
                server, "choose_port", side_effect=OSError("端口被占用")
            ):
                with self.assertRaises(OSError):
                    server.main(
                        [
                            "--no-browser",
                            "--data-dir",
                            tmp,
                            "--port",
                            "8799",
                            "--strict-port",
                        ]
                    )
            lock = InstanceLock(Path(tmp) / ".tgmsg-web.lock")
            lock.acquire()
            lock.release()


if __name__ == "__main__":
    unittest.main()
