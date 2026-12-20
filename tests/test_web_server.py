import tempfile
import unittest
from pathlib import Path

from tgmsg.web.server import InstanceLock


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


if __name__ == "__main__":
    unittest.main()
