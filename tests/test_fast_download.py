import asyncio
import unittest
from types import SimpleNamespace

from telethon import TelegramClient

from tgmsg.fast_download import ParallelDownloader


class FakeSender:
    def __init__(self, chunks):
        self.chunks = list(chunks)
        self.disconnected = False

    async def next(self):
        if not self.chunks:
            return None
        return self.chunks.pop(0)

    async def disconnect(self):
        self.disconnected = True


class FakeDownloader(ParallelDownloader):
    def __init__(self, senders):
        fake_client = SimpleNamespace(
            session=SimpleNamespace(dc_id=2, auth_key=b"key")
        )
        super().__init__(fake_client, dc_id=2)
        self._fake_senders = senders

    async def _init_download(self, connections, file, part_count, part_size):
        self.senders = self._fake_senders


class ParallelDownloaderTests(unittest.TestCase):
    def test_download_yields_chunks_in_order_and_cleans_up(self):
        sender0 = FakeSender([b"0", b"2", b"4"])
        sender1 = FakeSender([b"1", b"3"])
        downloader = FakeDownloader([sender0, sender1])

        async def collect():
            chunks = []
            async for chunk in downloader.download(
                file=object(),
                file_size=5 * 1024,
                part_size_kb=1,
                connection_count=2,
            ):
                chunks.append(chunk)
            return chunks

        chunks = asyncio.run(collect())
        self.assertEqual(chunks, [b"0", b"1", b"2", b"3", b"4"])
        self.assertTrue(sender0.disconnected)
        self.assertTrue(sender1.disconnected)
        self.assertIsNone(downloader.senders)

    def test_empty_file_yields_nothing(self):
        downloader = FakeDownloader([])

        async def collect():
            chunks = []
            async for chunk in downloader.download(
                file=object(), file_size=0, part_size_kb=1, connection_count=2
            ):
                chunks.append(chunk)
            return chunks

        self.assertEqual(asyncio.run(collect()), [])

    def test_patch_installed(self):
        self.assertTrue(
            getattr(TelegramClient, "_tgmsg_fast_download_installed", False)
        )


if __name__ == "__main__":
    unittest.main()
