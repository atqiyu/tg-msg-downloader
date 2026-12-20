import unittest
from types import SimpleNamespace

from telethon import types

from tgmsg.web.media import (
    BoundedByteCache,
    choose_thumbnail_size,
    download_message_thumbnail,
    entity_cache_key,
    profile_photo_id,
    sniff_image_mime,
    thumbnail_meta,
)

JPEG = b"\xff\xd8\xff\xe0" + b"0" * 32
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 32
GIF = b"GIF89a" + b"0" * 32
WEBP = b"RIFF\x24\x00\x00\x00WEBP" + b"0" * 32
AVIF = b"\x00\x00\x00\x1cftypavif" + b"0" * 32


def make_photo(sizes=None, photo_id=1001, video_sizes=None):
    return types.Photo(
        id=photo_id,
        access_hash=42,
        file_reference=b"ref-photo",
        date=None,
        sizes=sizes
        if sizes is not None
        else [
            types.PhotoSize("s", 90, 90, 500),
            types.PhotoSize("m", 320, 320, 2500),
            types.PhotoSize("x", 800, 800, 12000),
        ],
        dc_id=2,
        video_sizes=video_sizes,
    )


def make_document(thumbs=None, doc_id=2002):
    return types.Document(
        id=doc_id,
        access_hash=99,
        file_reference=b"ref-doc",
        date=None,
        mime_type="video/mp4",
        size=1024 * 1024,
        dc_id=2,
        attributes=[
            types.DocumentAttributeVideo(
                duration=10, w=1280, h=720, supports_streaming=True
            )
        ],
        thumbs=thumbs
        if thumbs is not None
        else [
            types.PhotoSize("s", 90, 50, 400),
            types.PhotoSize("m", 320, 180, 1800),
            types.PhotoSize("x", 800, 450, 9000),
        ],
    )


def make_message(media):
    return SimpleNamespace(id=7, media=media)


class ThumbnailHelperTests(unittest.TestCase):
    def test_profile_photo_id(self):
        self.assertEqual(
            profile_photo_id(SimpleNamespace(photo=types.ChatPhoto(555, 2))), 555
        )
        self.assertEqual(
            profile_photo_id(
                SimpleNamespace(photo=types.UserProfilePhoto(666, 2))
            ),
            666,
        )
        self.assertIsNone(
            profile_photo_id(SimpleNamespace(photo=types.ChatPhotoEmpty()))
        )
        self.assertIsNone(
            profile_photo_id(SimpleNamespace(photo=types.UserProfilePhotoEmpty()))
        )
        self.assertIsNone(profile_photo_id(SimpleNamespace()))
        self.assertIsNone(profile_photo_id(None))

    def test_entity_cache_key_uses_marked_peer_id(self):
        channel = types.Channel(
            id=1234567890,
            title="Test",
            photo=types.ChatPhotoEmpty(),
            date=None,
            access_hash=1,
            broadcast=True,
        )
        self.assertEqual(entity_cache_key(channel), "-1001234567890")
        self.assertEqual(
            entity_cache_key(SimpleNamespace(id=9), fallback="@fallback"), "9"
        )
        self.assertEqual(entity_cache_key(SimpleNamespace(), fallback="@x"), "@x")

    def test_choose_thumbnail_size_prefers_target_edge(self):
        sizes = [
            types.PhotoSize("s", 90, 90, 100),
            types.PhotoSize("m", 320, 240, 900),
            types.PhotoSize("x", 800, 600, 4000),
        ]
        chosen = choose_thumbnail_size(sizes)
        self.assertEqual(chosen.type, "m")

        small = [
            types.PhotoSize("s", 90, 90, 100),
            types.PhotoSize("m", 200, 200, 500),
        ]
        self.assertEqual(choose_thumbnail_size(small).type, "m")

        mixed = [
            types.VideoSize("v", 1280, 720, 50000),
            types.PhotoPathSize("j", b"path"),
            types.PhotoSizeEmpty("i"),
            types.PhotoSize("s", 100, 100, 200),
        ]
        self.assertEqual(choose_thumbnail_size(mixed).type, "s")
        self.assertIsNone(choose_thumbnail_size([]))
        self.assertIsNone(choose_thumbnail_size(None))
        self.assertIsNone(
            choose_thumbnail_size(
                [types.VideoSize("v", 1280, 720, 50000), types.PhotoPathSize("j", b"p")]
            )
        )

    def test_choose_thumbnail_size_supports_progressive_and_stripped(self):
        progressive = types.PhotoSizeProgressive("m", 320, 320, [100, 800, 1600])
        chosen = choose_thumbnail_size([types.PhotoSize("s", 100, 100, 100), progressive])
        self.assertIs(chosen, progressive)

        stripped = types.PhotoStrippedSize("i", b"\x01\x02")
        self.assertIs(choose_thumbnail_size([stripped]), stripped)
        cached = types.PhotoCachedSize("m", 100, 100, PNG)
        self.assertIs(choose_thumbnail_size([stripped, cached]), cached)

    def test_thumbnail_meta_for_photo_document_and_webpage(self):
        photo_msg = make_message(types.MessageMediaPhoto(photo=make_photo()))
        self.assertEqual(thumbnail_meta(photo_msg), (True, 1001))

        doc_msg = make_message(
            types.MessageMediaDocument(document=make_document(), video=True)
        )
        self.assertEqual(thumbnail_meta(doc_msg), (True, 2002))

        webpage = types.WebPage(
            id=1,
            url="https://example.com",
            display_url="example.com",
            hash=0,
            photo=make_photo(photo_id=3003),
        )
        self.assertEqual(
            thumbnail_meta(make_message(types.MessageMediaWebPage(webpage=webpage))),
            (True, 3003),
        )

        no_thumb_doc = make_message(
            types.MessageMediaDocument(document=make_document(thumbs=[]))
        )
        self.assertEqual(thumbnail_meta(no_thumb_doc), (False, None))
        self.assertEqual(thumbnail_meta(make_message(None)), (False, None))
        self.assertEqual(
            thumbnail_meta(make_message(types.MessageMediaWebPage(types.WebPageEmpty(1)))),
            (False, None),
        )
        self.assertEqual(
            thumbnail_meta(
                make_message(types.MessageMediaPhoto(photo=types.PhotoEmpty(1)))
            ),
            (False, None),
        )

    def test_sniff_image_mime(self):
        self.assertEqual(sniff_image_mime(JPEG), "image/jpeg")
        self.assertEqual(sniff_image_mime(PNG), "image/png")
        self.assertEqual(sniff_image_mime(GIF), "image/gif")
        self.assertEqual(sniff_image_mime(WEBP), "image/webp")
        self.assertEqual(sniff_image_mime(b"BM" + b"0" * 20), "image/bmp")
        self.assertEqual(sniff_image_mime(AVIF), "image/avif")
        self.assertIsNone(sniff_image_mime(b""))
        self.assertIsNone(sniff_image_mime(b"<svg></svg>"))
        self.assertIsNone(sniff_image_mime(b"not-an-image"))

    def test_bounded_byte_cache_evicts_by_entries_and_bytes(self):
        cache = BoundedByteCache(max_entries=2, max_bytes=100)
        cache.put("a", b"1" * 10, "image/jpeg")
        cache.put("b", b"2" * 10, "image/jpeg")
        self.assertEqual(cache.get("a"), (b"1" * 10, "image/jpeg"))
        cache.put("c", b"3" * 10, "image/jpeg")
        self.assertIsNone(cache.get("b"))
        self.assertIsNotNone(cache.get("a"))
        self.assertEqual(len(cache), 2)

        cache.put("big", b"x" * 101, "image/jpeg")
        self.assertIsNone(cache.get("big"))
        cache.put("d", b"4" * 50, "image/jpeg")
        cache.put("e", b"5" * 45, "image/jpeg")
        self.assertLessEqual(cache.total_bytes, 100)
        self.assertEqual(len(cache), 2)
        cache.clear()
        self.assertEqual(len(cache), 0)
        self.assertEqual(cache.total_bytes, 0)


class FakeDownloadClient:
    def __init__(self, response=JPEG):
        self.response = response
        self.calls = []

    async def download_file(self, location, file, **kwargs):
        self.calls.append((location, file, kwargs))
        return self.response


class DownloadThumbnailTests(unittest.IsolatedAsyncioTestCase):
    async def test_downloads_selected_photo_size_without_file_size(self):
        client = FakeDownloadClient()
        message = make_message(
            types.MessageMediaPhoto(photo=make_photo(photo_id=1888))
        )
        data = await download_message_thumbnail(client, message)
        self.assertEqual(data, JPEG)
        self.assertEqual(len(client.calls), 1)
        location, file, kwargs = client.calls[0]
        self.assertIsInstance(location, types.InputPhotoFileLocation)
        self.assertEqual(location.id, 1888)
        self.assertEqual(location.thumb_size, "m")
        self.assertIs(file, bytes)
        # 不传 file_size，确保走 Telethon 原生单连接下载而不是并行补丁
        self.assertNotIn("file_size", kwargs)

    async def test_downloads_document_thumbnail(self):
        client = FakeDownloadClient()
        message = make_message(
            types.MessageMediaDocument(document=make_document(doc_id=2888), video=True)
        )
        data = await download_message_thumbnail(client, message)
        self.assertEqual(data, JPEG)
        location, file, _ = client.calls[0]
        self.assertIsInstance(location, types.InputDocumentFileLocation)
        self.assertEqual(location.id, 2888)
        self.assertEqual(location.thumb_size, "m")
        self.assertIs(file, bytes)

    async def test_uses_cached_size_bytes_without_network(self):
        client = FakeDownloadClient()
        cached = types.PhotoCachedSize("m", 160, 160, PNG)
        photo = make_photo(sizes=[cached])
        data = await download_message_thumbnail(
            client, make_message(types.MessageMediaPhoto(photo=photo))
        )
        self.assertEqual(data, PNG)
        self.assertEqual(client.calls, [])

    async def test_rejects_non_image_and_missing_media(self):
        client = FakeDownloadClient(response=b"<html>not image</html>")
        message = make_message(types.MessageMediaPhoto(photo=make_photo()))
        self.assertIsNone(await download_message_thumbnail(client, message))
        self.assertIsNone(await download_message_thumbnail(client, make_message(None)))

    async def test_stripped_photo_size_is_converted_without_network(self):
        client = FakeDownloadClient()
        valid = types.PhotoStrippedSize("i", bytes([1, 10, 20]) + b"payload")
        photo = make_photo(sizes=[valid])
        data = await download_message_thumbnail(
            client, make_message(types.MessageMediaPhoto(photo=photo))
        )
        self.assertIsNotNone(data)
        self.assertTrue(data.startswith(b"\xff\xd8\xff"))
        self.assertEqual(client.calls, [])

        invalid = types.PhotoStrippedSize("i", b"zz")
        photo = make_photo(sizes=[invalid])
        self.assertIsNone(
            await download_message_thumbnail(
                client, make_message(types.MessageMediaPhoto(photo=photo))
            )
        )
        self.assertEqual(client.calls, [])

    async def test_downloads_webpage_preview_photo(self):
        client = FakeDownloadClient()
        webpage = types.WebPage(
            id=1,
            url="https://example.com",
            display_url="example.com",
            hash=0,
            photo=make_photo(photo_id=3999),
        )
        data = await download_message_thumbnail(
            client, make_message(types.MessageMediaWebPage(webpage=webpage))
        )
        self.assertEqual(data, JPEG)
        location, _, _ = client.calls[0]
        self.assertIsInstance(location, types.InputPhotoFileLocation)
        self.assertEqual(location.id, 3999)


if __name__ == "__main__":
    unittest.main()
