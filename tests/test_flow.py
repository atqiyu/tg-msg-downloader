import asyncio
import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

from telethon.tl import types

from tgmsg.downloader import download_target
from tgmsg.links import MessageTarget

DT = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)


def make_photo_message(message_id, grouped_id=None, replies=None):
    doc = types.Document(
        id=1,
        access_hash=0,
        file_reference=b"",
        date=DT,
        mime_type="image/jpeg",
        size=4,
        dc_id=2,
        attributes=[types.DocumentAttributeFilename(f"photo_{message_id}.jpg")],
    )
    return SimpleNamespace(
        id=message_id,
        media=types.MessageMediaDocument(document=doc),
        grouped_id=grouped_id,
        date=DT,
        raw_text=f"text {message_id}",
        message=f"text {message_id}",
        text=f"text {message_id}",
        sender=None,
        sender_id=42,
        reply_to_msg_id=None,
        reply_to=None,
        forward=None,
        replies=replies,
        views=10,
        forwards=None,
        edit_date=None,
        post_author=None,
        is_reply=False,
        action=None,
        chat_id=-100123,
    )


def make_video_message(message_id=100):
    def make_doc(doc_id, width, height, size, codec):
        return types.Document(
            id=doc_id,
            access_hash=0,
            file_reference=b"",
            date=DT,
            mime_type="video/mp4",
            size=size,
            dc_id=2,
            attributes=[
                types.DocumentAttributeVideo(
                    duration=10.0, w=width, h=height, video_codec=codec
                ),
                types.DocumentAttributeFilename("clip.mp4"),
            ],
        )

    main = types.Document(
        id=1,
        access_hash=0,
        file_reference=b"",
        date=DT,
        mime_type="video/mp4",
        size=60000,
        dc_id=2,
        attributes=[
            types.DocumentAttributeVideo(duration=10.0, w=1080, h=1920),
            types.DocumentAttributeFilename("clip.mp4"),
        ],
    )
    media = types.MessageMediaDocument(
        video=True,
        document=main,
        alt_documents=[
            make_doc(2, 720, 1280, 3600000, "h264"),
            make_doc(3, 720, 1280, 2900000, "av01"),
        ],
    )
    return SimpleNamespace(
        id=message_id,
        media=media,
        grouped_id=None,
        date=DT,
        raw_text=f"video {message_id}",
        message=f"video {message_id}",
        text=f"video {message_id}",
        sender=None,
        sender_id=42,
        reply_to_msg_id=None,
        reply_to=None,
        forward=None,
        replies=None,
        views=10,
        forwards=None,
        edit_date=None,
        post_author=None,
        is_reply=False,
        action=None,
        chat_id=-100123,
    )


class FakeClient:
    def __init__(self, messages, comments=()):
        self.chat = SimpleNamespace(id=123, title="Test Chat", username="testchat")
        self.messages = {m.id: m for m in messages}
        self.comments = list(comments)

    async def get_entity(self, ref):
        return self.chat

    async def get_messages(self, entity, ids=None, **kwargs):
        if isinstance(ids, list):
            return [self.messages.get(i) for i in ids]
        return self.messages.get(ids)

    async def download_media(self, message, file=None, progress_callback=None):
        path = Path(file)
        path.parent.mkdir(parents=True, exist_ok=True)
        data = b"test"
        path.write_bytes(data)
        if progress_callback:
            progress_callback(len(data), len(data))
        return str(path)

    async def iter_messages(self, entity, reply_to=None, limit=None, **kwargs):
        comments = self.comments if limit is None else self.comments[:limit]
        for comment in comments:
            yield comment


def fake_comment(comment_id, text):
    return SimpleNamespace(
        id=comment_id,
        date=DT,
        raw_text=text,
        message=text,
        text=text,
        sender=None,
        sender_id=7,
        media=None,
        reply_to_msg_id=None,
        reply_to=None,
        views=3,
        chat_id=-100999,
    )


class DownloadFlowTests(unittest.TestCase):
    def test_single_message_download(self):
        msg = make_photo_message(100)
        client = FakeClient([msg])

        with tempfile.TemporaryDirectory() as tmp:
            result = asyncio.run(
                download_target(
                    client, MessageTarget(chat="testchat", message_id=100), tmp
                )
            )

            out_dir = Path(tmp) / "testchat" / "100"
            self.assertEqual(Path(result["output_dir"]), out_dir)
            self.assertEqual(result["files"], ["media/100/photo_100.jpg"])
            self.assertTrue((out_dir / "message.json").is_file())
            self.assertTrue((out_dir / "message.txt").is_file())
            self.assertEqual(
                (out_dir / "media" / "100" / "photo_100.jpg").read_bytes(), b"test"
            )

            meta = json.loads((out_dir / "message.json").read_text(encoding="utf-8"))
            self.assertEqual(meta["id"], 100)
            self.assertEqual(meta["text"], "text 100")
            self.assertEqual(meta["media"]["file_name"], "photo_100.jpg")
            self.assertEqual(meta["downloaded_files"], ["media/100/photo_100.jpg"])
            self.assertFalse((out_dir / "album.json").exists())

    def test_video_quality_selection_download(self):
        msg = make_video_message(100)
        client = FakeClient([msg])

        with tempfile.TemporaryDirectory() as tmp:
            result = asyncio.run(
                download_target(
                    client,
                    MessageTarget(chat="testchat", message_id=100),
                    tmp,
                    quality="720p",
                )
            )
            out_dir = Path(tmp) / "testchat" / "100"
            self.assertEqual(result["files"], ["media/100/clip_720p.mp4"])
            self.assertTrue((out_dir / "media" / "100" / "clip_720p.mp4").is_file())

            meta = json.loads((out_dir / "message.json").read_text(encoding="utf-8"))
            media = meta["media"]
            self.assertEqual(media["file_name"], "clip_720p.mp4")
            self.assertEqual(media["width"], 720)
            self.assertEqual(media["height"], 1280)
            self.assertEqual(media["codec"], "h264")
            self.assertEqual(media["resolution"], "720p")
            self.assertEqual(media["size"], 3600000)
            self.assertEqual(len(media["available_versions"]), 3)

    def test_video_quality_not_found(self):
        msg = make_video_message(100)
        client = FakeClient([msg])
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                asyncio.run(
                    download_target(
                        client,
                        MessageTarget(chat="testchat", message_id=100),
                        tmp,
                        quality="360p",
                    )
                )

    def test_progress_callback_receives_events(self):
        msg = make_photo_message(100)
        client = FakeClient([msg])
        events = []
        with tempfile.TemporaryDirectory() as tmp:
            asyncio.run(
                download_target(
                    client,
                    MessageTarget(chat="testchat", message_id=100),
                    tmp,
                    quiet=True,
                    progress_callback=events.append,
                )
            )
        self.assertTrue(events)
        self.assertEqual(events[-1]["file_name"], "photo_100.jpg")
        self.assertEqual(events[-1]["message_id"], 100)
        self.assertEqual(events[-1]["current"], 4)
        self.assertEqual(events[-1]["total"], 4)

    def test_no_media(self):
        msg = make_photo_message(100)
        client = FakeClient([msg])
        with tempfile.TemporaryDirectory() as tmp:
            result = asyncio.run(
                download_target(
                    client,
                    MessageTarget(chat="testchat", message_id=100),
                    tmp,
                    no_media=True,
                )
            )
            out_dir = Path(tmp) / "testchat" / "100"
            self.assertEqual(result["files"], [])
            self.assertFalse((out_dir / "media").exists())
            meta = json.loads((out_dir / "message.json").read_text(encoding="utf-8"))
            self.assertEqual(meta["downloaded_files"], [])
            self.assertEqual(meta["media"]["type"], "document")

    def test_album_download(self):
        msg_a = make_photo_message(100, grouped_id=555)
        msg_b = make_photo_message(101, grouped_id=555)
        client = FakeClient([msg_a, msg_b])

        with tempfile.TemporaryDirectory() as tmp:
            result = asyncio.run(
                download_target(
                    client,
                    MessageTarget(chat="testchat", message_id=100),
                    tmp,
                    album=True,
                )
            )
            out_dir = Path(tmp) / "testchat" / "100"
            self.assertEqual(result["message_ids"], [100, 101])
            self.assertEqual(
                result["files"],
                ["media/100/photo_100.jpg", "media/101/photo_101.jpg"],
            )
            self.assertTrue((out_dir / "album.json").is_file())
            self.assertTrue((out_dir / "album.txt").is_file())
            album = json.loads((out_dir / "album.json").read_text(encoding="utf-8"))
            self.assertEqual(album["grouped_id"], 555)
            self.assertEqual([m["id"] for m in album["messages"]], [100, 101])

    def test_album_download_is_default_for_album_messages(self):
        msg_a = make_photo_message(100, grouped_id=555)
        msg_b = make_photo_message(101, grouped_id=555)
        client = FakeClient([msg_a, msg_b])

        with tempfile.TemporaryDirectory() as tmp:
            result = asyncio.run(
                download_target(
                    client,
                    MessageTarget(chat="testchat", message_id=100),
                    tmp,
                )
            )
            self.assertEqual(result["message_ids"], [100, 101])
            self.assertEqual(
                result["files"],
                ["media/100/photo_100.jpg", "media/101/photo_101.jpg"],
            )
            self.assertTrue((Path(tmp) / "testchat" / "100" / "album.json").is_file())

    def test_album_download_can_be_disabled_explicitly(self):
        msg_a = make_photo_message(100, grouped_id=555)
        msg_b = make_photo_message(101, grouped_id=555)
        client = FakeClient([msg_a, msg_b])

        with tempfile.TemporaryDirectory() as tmp:
            result = asyncio.run(
                download_target(
                    client,
                    MessageTarget(chat="testchat", message_id=100),
                    tmp,
                    album=False,
                )
            )
            self.assertEqual(result["message_ids"], [100])
            self.assertEqual(result["files"], ["media/100/photo_100.jpg"])
            self.assertFalse(
                (Path(tmp) / "testchat" / "100" / "album.json").exists()
            )

    def test_comments_download(self):
        msg = make_photo_message(
            100,
            replies=SimpleNamespace(replies=2, channel_id=999, comments=True),
        )
        client = FakeClient(
            [msg], comments=[fake_comment(201, "nice"), fake_comment(202, "great")]
        )

        with tempfile.TemporaryDirectory() as tmp:
            result = asyncio.run(
                download_target(
                    client,
                    MessageTarget(chat="testchat", message_id=100),
                    tmp,
                    comments=True,
                )
            )
            out_dir = Path(tmp) / "testchat" / "100"
            self.assertEqual(result["comments_count"], 2)
            comments = json.loads(
                (out_dir / "comments.json").read_text(encoding="utf-8")
            )
            self.assertEqual([c["id"] for c in comments], [201, 202])
            self.assertEqual(comments[0]["text"], "nice")
            self.assertIn("nice", (out_dir / "comments.txt").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
