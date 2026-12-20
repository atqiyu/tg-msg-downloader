import asyncio
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace

from tgmsg.browser import MessageBrowser, format_message_row, format_page


def make_message(message_id, text="hello", post_author=None):
    return SimpleNamespace(
        id=message_id,
        date=datetime(2026, 1, 2, 3, 4, tzinfo=timezone.utc),
        media=None,
        raw_text=text,
        message=text,
        text=text,
        sender=None,
        post_author=post_author,
    )


class FakeListClient:
    def __init__(self, messages):
        self.messages = sorted(messages, key=lambda m: m.id, reverse=True)

    async def get_messages(self, entity, limit=1, offset_id=0, **kwargs):
        if offset_id:
            items = [m for m in self.messages if m.id < offset_id]
        else:
            items = list(self.messages)
        return items[:limit]


class MessageBrowserTests(unittest.TestCase):
    def setUp(self):
        self.entity = SimpleNamespace(id=123, title="Test Chat", username="testchat")
        self.client = FakeListClient([make_message(i, f"msg {i}") for i in range(1, 26)])
        self.browser = MessageBrowser(self.client, self.entity, page_size=10)

    def test_goto_first_page_newest_first(self):
        page = asyncio.run(self.browser.goto_page(1))
        self.assertEqual(page, 1)
        self.assertEqual([m.id for m in self.browser.messages], list(range(25, 15, -1)))
        self.assertTrue(self.browser.has_more)
        self.assertEqual(self.browser.next_cursor, 16)

    def test_next_page_and_cleanup(self):
        async def run():
            await self.browser.goto_page(1)
            self.assertTrue(await self.browser.next_page())
            self.assertEqual(self.browser.page, 2)
            self.assertEqual([m.id for m in self.browser.messages], list(range(15, 5, -1)))
            self.assertTrue(await self.browser.next_page())
            self.assertEqual(self.browser.page, 3)
            self.assertEqual([m.id for m in self.browser.messages], [5, 4, 3, 2, 1])
            self.assertFalse(self.browser.has_more)
            self.assertFalse(await self.browser.next_page())

        asyncio.run(run())

    def test_prev_page(self):
        async def run():
            await self.browser.goto_page(3)
            self.assertTrue(await self.browser.prev_page())
            self.assertEqual(self.browser.page, 2)
            self.assertEqual([m.id for m in self.browser.messages], list(range(15, 5, -1)))
            self.assertTrue(await self.browser.prev_page())
            self.assertEqual(self.browser.page, 1)
            self.assertEqual([m.id for m in self.browser.messages], list(range(25, 15, -1)))
            self.assertFalse(await self.browser.prev_page())

        asyncio.run(run())

    def test_goto_page_clamps_to_last_page(self):
        actual = asyncio.run(self.browser.goto_page(99))
        self.assertEqual(actual, 3)
        self.assertEqual(self.browser.page, 3)
        self.assertEqual([m.id for m in self.browser.messages], [5, 4, 3, 2, 1])

    def test_empty_chat(self):
        browser = MessageBrowser(FakeListClient([]), self.entity, page_size=10)
        asyncio.run(browser.goto_page(1))
        self.assertEqual(browser.messages, [])
        self.assertFalse(browser.has_more)
        self.assertFalse(asyncio.run(browser.next_page()))
        self.assertFalse(asyncio.run(browser.prev_page()))

    def test_format_row_and_page(self):
        row = format_message_row(make_message(42, "hello\n  world", post_author="Alice"))
        self.assertIn("42", row)
        self.assertIn("hello world", row)
        self.assertIn("文本", row)
        self.assertIn("Alice", row)

        asyncio.run(self.browser.goto_page(1))
        text = format_page(self.browser, self.entity)
        self.assertIn("Test Chat", text)
        self.assertIn("第 1 页", text)
        self.assertIn("25", text)
        self.assertIn("还有更早的消息", text)

    def test_invalid_page_size(self):
        with self.assertRaises(ValueError):
            MessageBrowser(self.client, self.entity, page_size=0)


if __name__ == "__main__":
    unittest.main()
