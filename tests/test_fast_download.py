import asyncio
import io
import unittest
from types import SimpleNamespace
from unittest import mock

from telethon import TelegramClient, types

from tgmsg import fast_download
from tgmsg.downloader import _media_dc_id
from tgmsg.fast_download import DownloadPool, DownloadSession, ParallelDownloader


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


class PoolSender:
    def __init__(self, connected=True):
        self.connected = connected
        self.disconnected = False
        self.connect_count = 0

    def is_connected(self):
        return self.connected

    async def connect(self, connection):
        self.connected = True
        self.connect_count += 1

    async def disconnect(self):
        self.connected = False
        self.disconnected = True


class FakePoolClient:
    def __init__(self, dc_id=2):
        self.session = SimpleNamespace(dc_id=dc_id, auth_key=b"key")
        self._log = None
        self._proxy = None
        self._local_addr = None

    async def _get_dc(self, dc_id):
        return SimpleNamespace(ip_address="127.0.0.1", port=443, id=dc_id)

    def _connection(self, ip, port, dc_id, **kwargs):
        return ("connection", ip, port, dc_id)


class FakeDownloader(ParallelDownloader):
    def __init__(self, senders):
        fake_client = SimpleNamespace(
            session=SimpleNamespace(dc_id=2, auth_key=b"key")
        )
        super().__init__(fake_client, dc_id=2)
        self._fake_senders = senders

    async def _init_download(self, connections, file, part_count, part_size):
        self.senders = self._fake_senders


class PoolDownloader(ParallelDownloader):
    def __init__(self, client, senders):
        super().__init__(client, dc_id=2)
        self._fake_senders = senders

    async def _init_download(self, connections, file, part_count, part_size):
        self.senders = self._fake_senders


class PooledChunkSender(FakeSender):
    def __init__(self, chunks, raw):
        super().__init__(chunks)
        self.sender = raw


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


class DownloadPoolTests(unittest.TestCase):
    def test_pool_reuses_sender_and_reconnects_dropped_connection(self):
        client = FakePoolClient()
        pool = DownloadPool(client)
        sender = PoolSender()

        async def scenario():
            await pool.release(2, sender)
            first = await pool.borrow(2)
            self.assertIs(first, sender)
            self.assertIsNone(await pool.borrow(2))

            # Server-side close while idle: borrow reconnects the same sender.
            await pool.release(2, sender)
            sender.connected = False
            reconnected = await pool.borrow(2)
            self.assertIs(reconnected, sender)
            self.assertTrue(sender.connected)
            self.assertEqual(sender.connect_count, 1)

            await pool.release(2, sender)
            await pool.close()
            self.assertFalse(sender.connected)
            self.assertTrue(sender.disconnected)

        asyncio.run(scenario())

    def test_disconnected_sender_is_not_pooled(self):
        pool = DownloadPool(FakePoolClient())
        sender = PoolSender(connected=False)

        async def scenario():
            await pool.release(2, sender)
            self.assertIsNone(await pool.borrow(2))

        asyncio.run(scenario())

    def test_download_session_sets_and_resets_context_pool(self):
        client = FakePoolClient()
        self.assertIsNone(fast_download._current_pool.get())

        async def scenario():
            async with DownloadSession(client) as pool:
                self.assertIs(fast_download._current_pool.get(), pool)
                self.assertIs(pool.client, client)
            self.assertIsNone(fast_download._current_pool.get())

        asyncio.run(scenario())

    def test_successful_download_returns_senders_to_active_pool(self):
        client = FakePoolClient()
        raw = PoolSender()
        chunk_sender = PooledChunkSender([b"x"], raw)

        async def scenario():
            async with DownloadSession(client) as pool:
                downloader = PoolDownloader(client, [chunk_sender])
                chunks = [
                    chunk
                    async for chunk in downloader.download(
                        file=object(),
                        file_size=1,
                        part_size_kb=1,
                        connection_count=1,
                    )
                ]
                self.assertEqual(chunks, [b"x"])
                self.assertFalse(raw.disconnected)
                borrowed = await pool.borrow(2)
                self.assertIs(borrowed, raw)
                await pool.release(2, borrowed)
            self.assertFalse(raw.connected)
            self.assertTrue(raw.disconnected)

        asyncio.run(scenario())


class DcHintTests(unittest.TestCase):
    def test_patched_download_file_prefers_resolved_dc_then_hint(self):
        captured = {}

        async def fake_parallel(client, location, stream, **kwargs):
            captured.clear()
            captured.update(kwargs)

        def fake_get_input_location(location):
            return None, "resolved-location"

        location = types.InputDocumentFileLocation(
            id=1, access_hash=2, file_reference=b"", thumb_size=""
        )
        with mock.patch.object(fast_download, "parallel_download_file", fake_parallel), \
                mock.patch.object(fast_download.utils, "get_input_location", fake_get_input_location):
            token = fast_download.set_download_dc_hint(1)
            try:
                asyncio.run(
                    fast_download._patched_download_file(
                        SimpleNamespace(), location, file=io.BytesIO(), file_size=8
                    )
                )
            finally:
                fast_download.reset_download_dc_hint(token)
            self.assertEqual(captured.get("dc_id"), 1)

            token = fast_download.set_download_dc_hint(1)
            try:
                with mock.patch.object(
                    fast_download.utils, "get_input_location", lambda loc: (4, "resolved")
                ):
                    asyncio.run(
                        fast_download._patched_download_file(
                            SimpleNamespace(), location, file=io.BytesIO(), file_size=8
                        )
                    )
            finally:
                fast_download.reset_download_dc_hint(token)
            self.assertEqual(captured.get("dc_id"), 4)

    def test_media_dc_id_extracts_document_and_photo_dc(self):
        self.assertEqual(
            _media_dc_id(SimpleNamespace(document=SimpleNamespace(dc_id=1))), 1
        )
        self.assertEqual(
            _media_dc_id(SimpleNamespace(photo=SimpleNamespace(dc_id=4))), 4
        )
        self.assertEqual(
            _media_dc_id(
                SimpleNamespace(
                    media=SimpleNamespace(
                        document=SimpleNamespace(dc_id=2), photo=None
                    )
                )
            ),
            2,
        )
        self.assertIsNone(
            _media_dc_id(SimpleNamespace(document=None, photo=None, media=None))
        )


if __name__ == "__main__":
    unittest.main()
