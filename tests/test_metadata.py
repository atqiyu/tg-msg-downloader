import unittest
from datetime import datetime, timezone
from types import SimpleNamespace

from telethon.tl import types

from tgmsg.metadata import (
    QualityNotFoundError,
    build_media_info,
    build_message_metadata,
    classify_media,
    format_message_text,
    list_video_versions,
    resolve_media_filename,
    select_video_variant,
)

DT = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)


def make_doc(mime_type="application/octet-stream", attrs=None, size=1234):
    return types.Document(
        id=1,
        access_hash=0,
        file_reference=b"",
        date=DT,
        mime_type=mime_type,
        size=size,
        dc_id=2,
        attributes=attrs or [],
    )


def make_message(message_id, media=None, text="caption", grouped_id=None, replies=None):
    return SimpleNamespace(
        id=message_id,
        media=media,
        grouped_id=grouped_id,
        date=DT,
        raw_text=text,
        message=text,
        text=text,
        sender=None,
        sender_id=42,
        reply_to_msg_id=None,
        reply_to=None,
        forward=None,
        replies=replies,
        views=10,
        forwards=2,
        edit_date=None,
        post_author=None,
        is_reply=False,
        action=None,
        chat_id=-1001234567890,
    )


class MediaClassificationTests(unittest.TestCase):
    def test_no_media(self):
        msg = SimpleNamespace(id=1, media=None, grouped_id=None)
        self.assertEqual(classify_media(msg), "text")
        self.assertIsNone(build_media_info(msg))

    def test_photo(self):
        photo = types.Photo(
            id=2,
            access_hash=0,
            file_reference=b"",
            date=DT,
            sizes=[types.PhotoSize("m", 800, 600, 55555)],
            dc_id=2,
        )
        msg = SimpleNamespace(id=3, media=types.MessageMediaPhoto(photo=photo), grouped_id=None)
        info = build_media_info(msg)
        self.assertEqual(classify_media(msg), "photo")
        self.assertEqual(info["type"], "photo")
        self.assertEqual(info["file_name"], "photo_3.jpg")
        self.assertEqual(info["width"], 800)
        self.assertEqual(info["height"], 600)
        self.assertEqual(info["size"], 55555)

    def test_document_with_filename(self):
        doc = make_doc(
            "application/pdf",
            [types.DocumentAttributeFilename("report.pdf")],
        )
        msg = SimpleNamespace(
            id=9,
            media=types.MessageMediaDocument(document=doc),
            grouped_id=None,
        )
        info = build_media_info(msg)
        self.assertEqual(classify_media(msg), "document")
        self.assertEqual(info["file_name"], "report.pdf")
        self.assertEqual(info["original_file_name"], "report.pdf")
        self.assertEqual(info["mime_type"], "application/pdf")
        self.assertEqual(info["size"], 1234)

    def test_audio_uses_performer_and_title(self):
        doc = make_doc(
            "audio/mpeg",
            [types.DocumentAttributeAudio(10, title="Song", performer="Artist")],
        )
        msg = SimpleNamespace(
            id=8,
            media=types.MessageMediaDocument(document=doc),
            grouped_id=None,
        )
        info = build_media_info(msg)
        self.assertEqual(classify_media(msg), "audio")
        self.assertEqual(info["file_name"], "Artist - Song.mp3")
        self.assertEqual(info["duration"], 10)
        self.assertEqual(info["performer"], "Artist")
        self.assertEqual(info["title"], "Song")

    def test_video(self):
        doc = make_doc(
            "video/mp4",
            [types.DocumentAttributeVideo(duration=12.0, w=1920, h=1080)],
        )
        msg = SimpleNamespace(
            id=9,
            media=types.MessageMediaDocument(video=True, document=doc),
            grouped_id=None,
        )
        info = build_media_info(msg)
        self.assertEqual(classify_media(msg), "video")
        self.assertEqual(info["file_name"], "video_9.mp4")
        self.assertEqual(info["width"], 1920)
        self.assertEqual(info["height"], 1080)
        self.assertEqual(info["duration"], 12.0)

    def test_video_note_voice_sticker_gif(self):
        vn = make_doc(
            "video/mp4",
            [types.DocumentAttributeVideo(duration=5.0, w=240, h=240, round_message=True)],
        )
        self.assertEqual(
            classify_media(
                SimpleNamespace(
                    id=1, media=types.MessageMediaDocument(round=True, document=vn)
                )
            ),
            "video_note",
        )

        voice = make_doc("audio/ogg", [types.DocumentAttributeAudio(3, voice=True)])
        self.assertEqual(
            classify_media(
                SimpleNamespace(
                    id=2, media=types.MessageMediaDocument(voice=True, document=voice)
                )
            ),
            "voice",
        )

        sticker = make_doc(
            "image/webp",
            [
                types.DocumentAttributeSticker(
                    alt="😀", stickerset=types.InputStickerSetEmpty()
                )
            ],
        )
        self.assertEqual(
            classify_media(
                SimpleNamespace(id=3, media=types.MessageMediaDocument(document=sticker))
            ),
            "sticker",
        )

        gif = make_doc(
            "video/mp4",
            [
                types.DocumentAttributeAnimated(),
                types.DocumentAttributeVideo(duration=2.0, w=100, h=100),
            ],
        )
        self.assertEqual(
            classify_media(
                SimpleNamespace(id=4, media=types.MessageMediaDocument(document=gif))
            ),
            "gif",
        )

    def test_contact_location_webpage(self):
        contact = types.MessageMediaContact(
            phone_number="+123", first_name="A", last_name="B", vcard="", user_id=1
        )
        contact_msg = SimpleNamespace(id=15, media=contact, grouped_id=None)
        self.assertEqual(classify_media(contact_msg), "contact")
        self.assertEqual(build_media_info(contact_msg)["file_name"], "contact_15.vcard")

        geo = types.MessageMediaGeo(
            geo=types.GeoPoint(long=120.0, lat=30.0, access_hash=0)
        )
        geo_msg = SimpleNamespace(id=16, media=geo, grouped_id=None)
        self.assertEqual(classify_media(geo_msg), "location")
        geo_info = build_media_info(geo_msg)
        self.assertNotIn("file_name", geo_info)
        self.assertEqual(geo_info["latitude"], 30.0)
        self.assertEqual(geo_info["longitude"], 120.0)

        web = types.WebPage(
            id=1,
            url="https://example.com",
            display_url="example.com",
            hash=0,
            title="Example",
            description="desc",
            site_name="Ex",
        )
        web_msg = SimpleNamespace(
            id=17, media=types.MessageMediaWebPage(webpage=web), grouped_id=None
        )
        web_info = build_media_info(web_msg)
        self.assertEqual(classify_media(web_msg), "webpage")
        self.assertEqual(web_info["webpage"]["url"], "https://example.com")
        self.assertNotIn("file_name", web_info)

    def test_explicit_filename_without_extension_gets_one(self):
        doc = make_doc("application/pdf", [types.DocumentAttributeFilename("report")])
        msg = SimpleNamespace(
            id=5, media=types.MessageMediaDocument(document=doc), grouped_id=None
        )
        self.assertEqual(resolve_media_filename(msg, "document"), "report.pdf")


def make_video_doc(doc_id, width, height, size, codec=None, filename="clip.mp4"):
    attrs = [types.DocumentAttributeVideo(duration=10.0, w=width, h=height, video_codec=codec)]
    if filename:
        attrs.append(types.DocumentAttributeFilename(filename))
    return types.Document(
        id=doc_id,
        access_hash=0,
        file_reference=b"",
        date=DT,
        mime_type="video/mp4",
        size=size,
        dc_id=2,
        attributes=attrs,
    )


def make_video_message(message_id=100):
    main = make_video_doc(1, 1080, 1920, 60000)
    alt_1080_av1 = make_video_doc(2, 1080, 1920, 5600000, "av01")
    alt_1080_h264 = make_video_doc(3, 1080, 1920, 7600000, "h264")
    alt_720_av1 = make_video_doc(4, 720, 1280, 2900000, "av01")
    alt_720_h264 = make_video_doc(5, 720, 1280, 3600000, "h264")
    alt_480_av1 = make_video_doc(6, 480, 852, 1600000, "av01")
    alt_480_h264 = make_video_doc(7, 480, 852, 1900000, "h264")
    playlist = types.Document(
        id=8,
        access_hash=0,
        file_reference=b"",
        date=DT,
        mime_type="application/x-mpegurl",
        size=500,
        dc_id=2,
        attributes=[types.DocumentAttributeFilename("mtproto:2")],
    )
    media = types.MessageMediaDocument(
        video=True,
        document=main,
        alt_documents=[
            alt_1080_av1,
            playlist,
            alt_1080_h264,
            alt_720_av1,
            alt_720_h264,
            alt_480_av1,
            alt_480_h264,
        ],
    )
    return SimpleNamespace(id=message_id, media=media, grouped_id=None)


class VideoQualityTests(unittest.TestCase):
    def test_list_video_versions_skips_non_video_alt_docs(self):
        msg = make_video_message()
        versions = list_video_versions(msg)
        self.assertEqual(len(versions), 7)
        self.assertTrue(versions[0]["is_main"])
        self.assertEqual(versions[0]["resolution"], "1080p")
        self.assertEqual(versions[0]["doc"].id, 1)
        self.assertNotIn(8, [v["doc"].id for v in versions])

    def test_select_video_variant(self):
        msg = make_video_message()
        self.assertEqual(select_video_variant(msg, None)["doc"].id, 1)
        self.assertEqual(select_video_variant(msg, "original")["doc"].id, 1)
        self.assertEqual(select_video_variant(msg, "best")["doc"].id, 1)
        # 指定分辨率优先选择 alt_documents 中的 H.264 版本
        selected = select_video_variant(msg, "720p")
        self.assertEqual(selected["doc"].id, 5)
        self.assertEqual(selected["codec"], "h264")
        self.assertEqual(select_video_variant(msg, "720")["doc"].id, 5)
        self.assertEqual(select_video_variant(msg, "1080p")["doc"].id, 3)
        self.assertEqual(select_video_variant(msg, "480p")["doc"].id, 7)
        worst = select_video_variant(msg, "worst")
        self.assertEqual(worst["doc"].id, 7)
        self.assertEqual(worst["resolution"], "480p")

    def test_select_video_variant_errors(self):
        msg = make_video_message()
        with self.assertRaises(QualityNotFoundError) as ctx:
            select_video_variant(msg, "360p")
        text = str(ctx.exception)
        self.assertIn("480p", text)
        self.assertIn("1080p", text)
        with self.assertRaises(QualityNotFoundError):
            select_video_variant(msg, "ultra")

    def test_build_media_info_with_video_variant(self):
        msg = make_video_message()
        default_info = build_media_info(msg)
        self.assertEqual(default_info["file_name"], "clip.mp4")
        self.assertEqual(default_info["resolution"], "1080p")
        self.assertTrue(default_info["is_original"])
        self.assertEqual(len(default_info["available_versions"]), 7)

        variant = select_video_variant(msg, "720p")
        info = build_media_info(msg, video_variant=variant)
        self.assertEqual(info["file_name"], "clip_720p.mp4")
        self.assertEqual(info["width"], 720)
        self.assertEqual(info["height"], 1280)
        self.assertEqual(info["size"], 3600000)
        self.assertEqual(info["codec"], "h264")
        self.assertEqual(info["resolution"], "720p")
        self.assertNotIn("is_original", info)

    def test_audio_only_message_has_no_video_versions(self):
        doc = make_doc("audio/mpeg", [types.DocumentAttributeAudio(10, title="Song")])
        msg = SimpleNamespace(
            id=9, media=types.MessageMediaDocument(document=doc), grouped_id=None
        )
        self.assertEqual(list_video_versions(msg), [])
        self.assertIsNone(select_video_variant(msg, "720p"))


class MessageMetadataTests(unittest.TestCase):
    def test_build_and_format(self):
        doc = make_doc(
            "application/pdf", [types.DocumentAttributeFilename("report.pdf")]
        )
        msg = make_message(
            7, media=types.MessageMediaDocument(document=doc), text="hello world"
        )
        chat = SimpleNamespace(id=123, title="Test Chat", username="testchat")

        meta = build_message_metadata(msg, chat, ["media/7/report.pdf"])
        self.assertEqual(meta["id"], 7)
        self.assertEqual(meta["chat_title"], "Test Chat")
        self.assertEqual(meta["chat_username"], "testchat")
        self.assertEqual(meta["link"], "https://t.me/testchat/7")
        self.assertEqual(meta["text"], "hello world")
        self.assertEqual(meta["views"], 10)
        self.assertEqual(meta["forwards"], 2)
        self.assertEqual(meta["sender"]["id"], 42)
        self.assertEqual(meta["media"]["type"], "document")
        self.assertEqual(meta["downloaded_files"], ["media/7/report.pdf"])

        text = format_message_text(meta)
        self.assertIn("hello world", text)
        self.assertIn("report.pdf", text)
        self.assertIn("https://t.me/testchat/7", text)


if __name__ == "__main__":
    unittest.main()
