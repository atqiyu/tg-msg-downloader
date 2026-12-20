import asyncio
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace

from tgmsg.chats import (
    ChatEntry,
    fetch_chats,
    filter_chats,
    format_chat_row,
    format_chats_page,
    make_chat_entry,
    normalize_chat_type,
    paginate_chats,
    select_chat_from_input,
)


def make_entry(
    chat_id,
    title,
    chat_type="channel",
    username=None,
    raw_id=None,
    archived=False,
    unread=0,
):
    return ChatEntry(
        entity=SimpleNamespace(id=raw_id if raw_id is not None else abs(chat_id)),
        id=chat_id,
        raw_id=raw_id if raw_id is not None else abs(chat_id),
        title=title,
        chat_type=chat_type,
        username=username,
        archived=archived,
        unread=unread,
        date=datetime(2026, 1, 1, tzinfo=timezone.utc),
    )


class ChatHelpersTests(unittest.TestCase):
    def setUp(self):
        self.entries = [
            make_entry(-100111, "Python 技术群", "supergroup", "pytech", raw_id=111),
            make_entry(-100222, "设计交流", "channel", None, raw_id=222),
            make_entry(-333, "Family Chat", "group", None, raw_id=333),
            make_entry(444, "Alice", "private", "alice", raw_id=444, unread=2),
        ]

    def test_normalize_chat_type(self):
        self.assertIsNone(normalize_chat_type(None))
        self.assertEqual(normalize_chat_type("supergroup"), "supergroup")
        self.assertEqual(normalize_chat_type("超级群"), "supergroup")
        self.assertEqual(normalize_chat_type("user"), "private")
        with self.assertRaises(ValueError):
            normalize_chat_type("nope")

    def test_filter_by_keyword(self):
        self.assertEqual(
            [e.title for e in filter_chats(self.entries, "python")],
            ["Python 技术群"],
        )
        self.assertEqual(
            [e.title for e in filter_chats(self.entries, "PYTECH")],
            ["Python 技术群"],
        )
        self.assertEqual(
            [e.title for e in filter_chats(self.entries, "@pytech")],
            ["Python 技术群"],
        )
        self.assertEqual(
            [e.title for e in filter_chats(self.entries, "技术 群")],
            ["Python 技术群"],
        )
        self.assertEqual(
            [e.title for e in filter_chats(self.entries, "-100222")],
            ["设计交流"],
        )
        self.assertEqual(
            [e.title for e in filter_chats(self.entries, "444")],
            ["Alice"],
        )
        self.assertEqual(
            [e.title for e in filter_chats(self.entries, "no-such-chat")],
            [],
        )

    def test_filter_by_type(self):
        result = filter_chats(self.entries, chat_type="channel")
        self.assertEqual([e.title for e in result], ["设计交流"])
        result = filter_chats(self.entries, keyword="a", chat_type="private")
        self.assertEqual([e.title for e in result], ["Alice"])

    def test_paginate(self):
        page = paginate_chats(self.entries, 1, 2)
        self.assertEqual(page.page, 1)
        self.assertEqual(page.pages, 2)
        self.assertEqual(page.total, 4)
        self.assertEqual([e.title for e in page.items], ["Python 技术群", "设计交流"])

        page = paginate_chats(self.entries, 99, 2)
        self.assertEqual(page.page, 2)
        self.assertEqual([e.title for e in page.items], ["Family Chat", "Alice"])

        page = paginate_chats(self.entries, 0, 2)
        self.assertEqual(page.page, 1)

        empty = paginate_chats([], 1, 20)
        self.assertEqual(empty.total, 0)
        self.assertEqual(empty.pages, 0)
        self.assertEqual(empty.items, [])

        with self.assertRaises(ValueError):
            paginate_chats(self.entries, 1, 0)

    def test_format_row_and_page(self):
        row = format_chat_row(1, self.entries[0])
        self.assertIn("超级群", row)
        self.assertIn("-100111", row)
        self.assertIn("Python 技术群", row)
        self.assertIn("@pytech", row)

        row = format_chat_row(2, make_entry(-100222, "设计交流", archived=True, unread=3))
        self.assertIn("归档", row)
        self.assertIn("未读 3", row)

        page = paginate_chats(self.entries, 1, 2)
        text = format_chats_page(page, keyword="python")
        self.assertIn("共 4 个聊天", text)
        self.assertIn("关键词: python", text)
        self.assertIn("第 1/2 页", text)
        self.assertIn("还有下一页", text)

        page2 = paginate_chats(self.entries, 2, 2)
        text2 = format_chats_page(page2)
        self.assertIn("已经是最后一页", text2)

        empty_text = format_chats_page(paginate_chats([], 1, 20), keyword="xyz")
        self.assertIn("共 0 个聊天", empty_text)
        self.assertIn("没有匹配的聊天", empty_text)

    def test_select_chat_from_input(self):
        page_items = self.entries[:2]
        self.assertIs(select_chat_from_input("1", page_items, self.entries), self.entries[0])
        self.assertIs(select_chat_from_input("2", page_items, self.entries), self.entries[1])
        self.assertIsNone(select_chat_from_input("3", page_items, self.entries))
        self.assertIs(
            select_chat_from_input("-100222", page_items, self.entries),
            self.entries[1],
        )
        self.assertIs(
            select_chat_from_input("333", page_items, self.entries),
            self.entries[2],
        )
        self.assertIs(
            select_chat_from_input("@ALICE", page_items, self.entries),
            self.entries[3],
        )
        self.assertIs(
            select_chat_from_input("family chat", page_items, self.entries),
            self.entries[2],
        )
        self.assertIsNone(select_chat_from_input("", page_items, self.entries))
        self.assertIsNone(select_chat_from_input("nope", page_items, self.entries))


class FetchChatsTests(unittest.TestCase):
    def test_make_chat_entry(self):
        dialog = SimpleNamespace(
            entity=SimpleNamespace(id=111, title="Main Chat", username="main"),
            archived=False,
            unread_count=3,
            date=datetime(2026, 1, 1, tzinfo=timezone.utc),
        )
        entry = make_chat_entry(dialog)
        self.assertEqual(entry.id, 111)
        self.assertEqual(entry.raw_id, 111)
        self.assertEqual(entry.title, "Main Chat")
        self.assertEqual(entry.username, "main")
        self.assertEqual(entry.unread, 3)
        self.assertFalse(entry.archived)

    def test_fetch_chats_includes_archived(self):
        main = [
            SimpleNamespace(
                entity=SimpleNamespace(id=1, title="A"),
                archived=False,
                unread_count=0,
                date=None,
            )
        ]
        archived = [
            SimpleNamespace(
                entity=SimpleNamespace(id=2, title="B"),
                archived=True,
                unread_count=0,
                date=None,
            )
        ]

        class FakeClient:
            async def iter_dialogs(self, folder=None):
                items = archived if folder == 1 else main
                for item in items:
                    yield item

        both = asyncio.run(fetch_chats(FakeClient(), include_archived=True))
        self.assertEqual([e.title for e in both], ["A", "B"])
        self.assertFalse(both[0].archived)
        self.assertTrue(both[1].archived)

        only_main = asyncio.run(fetch_chats(FakeClient(), include_archived=False))
        self.assertEqual([e.title for e in only_main], ["A"])


if __name__ == "__main__":
    unittest.main()
