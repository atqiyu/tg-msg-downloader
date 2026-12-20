import unittest

from tgmsg.links import LinkParseError, parse_chat_ref, parse_target


class LinkParsingTests(unittest.TestCase):
    def test_public_link(self):
        target = parse_target("https://t.me/durov/123")
        self.assertEqual(target.chat, "durov")
        self.assertEqual(target.message_id, 123)
        self.assertIsNone(target.topic_id)

    def test_public_link_without_scheme_and_query(self):
        target = parse_target("t.me/durov/123?single")
        self.assertEqual(target.chat, "durov")
        self.assertEqual(target.message_id, 123)

    def test_public_link_web_preview(self):
        target = parse_target("https://t.me/s/durov/456")
        self.assertEqual(target.chat, "durov")
        self.assertEqual(target.message_id, 456)

    def test_telegram_me_host(self):
        target = parse_target("https://telegram.me/durov/789")
        self.assertEqual(target.chat, "durov")
        self.assertEqual(target.message_id, 789)

    def test_private_channel_link(self):
        target = parse_target("https://t.me/c/1234567890/42")
        self.assertEqual(target.chat, -1001234567890)
        self.assertEqual(target.message_id, 42)

    def test_private_channel_topic_link(self):
        target = parse_target("https://t.me/c/1234567890/7/42")
        self.assertEqual(target.chat, -1001234567890)
        self.assertEqual(target.message_id, 42)
        self.assertEqual(target.topic_id, 7)

    def test_public_topic_link(self):
        target = parse_target("https://t.me/somegroup/7/42")
        self.assertEqual(target.chat, "somegroup")
        self.assertEqual(target.message_id, 42)
        self.assertEqual(target.topic_id, 7)

    def test_private_link_with_marked_channel_id(self):
        target = parse_target("https://t.me/c/1001234567890/42")
        self.assertEqual(target.chat, -1001234567890)
        self.assertEqual(target.message_id, 42)

    def test_tg_resolve_link(self):
        target = parse_target("tg://resolve?domain=durov&post=42")
        self.assertEqual(target.chat, "durov")
        self.assertEqual(target.message_id, 42)

    def test_tg_privatepost_link(self):
        target = parse_target("tg://privatepost?channel=1234567890&post=42")
        self.assertEqual(target.chat, -1001234567890)
        self.assertEqual(target.message_id, 42)

    def test_username_and_message_id(self):
        target = parse_target("@durov", 42)
        self.assertEqual(target.chat, "durov")
        self.assertEqual(target.message_id, 42)

    def test_numeric_chat_and_message_id(self):
        target = parse_target("-1001234567890", 42)
        self.assertEqual(target.chat, -1001234567890)
        self.assertEqual(target.message_id, 42)

    def test_positive_numeric_chat_and_message_id(self):
        target = parse_target("12345", 42)
        self.assertEqual(target.chat, 12345)
        self.assertEqual(target.message_id, 42)

    def test_colon_shorthand(self):
        target = parse_target("@durov:42")
        self.assertEqual(target.chat, "durov")
        self.assertEqual(target.message_id, 42)

        target = parse_target("-1001234567890:42")
        self.assertEqual(target.chat, -1001234567890)
        self.assertEqual(target.message_id, 42)

    def test_invalid_targets(self):
        bad_inputs = [
            "",
            "https://t.me/+invitehash",
            "https://t.me/joinchat/abc",
            "https://t.me/durov",
            "https://t.me/durov/abc",
            "https://t.me/c/123",
            "https://example.com/durov/123",
            "hello world",
        ]
        for value in bad_inputs:
            with self.subTest(value=value):
                with self.assertRaises(LinkParseError):
                    parse_target(value)

    def test_invalid_message_id(self):
        with self.assertRaises(LinkParseError):
            parse_target("@durov", 0)
        with self.assertRaises(LinkParseError):
            parse_target("@durov", -1)

    def test_url_with_extra_message_id(self):
        with self.assertRaises(LinkParseError):
            parse_target("https://t.me/durov/123", 456)

    def test_single_numeric_target_has_powershell_hint(self):
        with self.assertRaises(LinkParseError) as ctx:
            parse_target("8392")
        self.assertIn("PowerShell", str(ctx.exception))

    def test_parse_chat_ref(self):
        self.assertEqual(parse_chat_ref("@channel"), "channel")
        self.assertEqual(parse_chat_ref("channel"), "channel")
        self.assertEqual(parse_chat_ref("-1001234567890"), -1001234567890)
        self.assertEqual(parse_chat_ref("https://t.me/channel/123"), "channel")
        self.assertEqual(
            parse_chat_ref("https://t.me/c/1234567890/42"), -1001234567890
        )
        with self.assertRaises(LinkParseError):
            parse_chat_ref("")


if __name__ == "__main__":
    unittest.main()
