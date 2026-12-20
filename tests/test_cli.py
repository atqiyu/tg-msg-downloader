import unittest

from tgmsg.cli import build_chats_parser, build_list_parser, build_parser


class CliParserTests(unittest.TestCase):
    def test_download_parser_still_works(self):
        args = build_parser().parse_args(
            ["@channel", "123", "--album", "--comments", "--connections", "4"]
        )
        self.assertEqual(args.target, "@channel")
        self.assertEqual(args.message_id, 123)
        self.assertTrue(args.album)
        self.assertTrue(args.comments)
        self.assertEqual(args.connections, 4)
        self.assertIsNone(args.quality)

    def test_quality_option_alias(self):
        args = build_parser().parse_args(["@channel", "123", "--quality", "720p"])
        self.assertEqual(args.quality, "720p")
        args = build_parser().parse_args(["@channel", "123", "--resolution", "480p"])
        self.assertEqual(args.quality, "480p")
        args = build_list_parser().parse_args(["@channel", "--quality", "1080p"])
        self.assertEqual(args.quality, "1080p")
        args = build_chats_parser().parse_args(["--quality", "worst"])
        self.assertEqual(args.quality, "worst")

    def test_download_parser_with_link(self):
        args = build_parser().parse_args(["https://t.me/channel/123"])
        self.assertEqual(args.message_id, None)
        # 媒体组相册默认自动整组下载
        self.assertTrue(args.album)

    def test_album_download_can_be_disabled(self):
        args = build_parser().parse_args(
            ["https://t.me/channel/123", "--no-album"]
        )
        self.assertFalse(args.album)
        args = build_parser().parse_args(["https://t.me/channel/123", "--album"])
        self.assertTrue(args.album)

    def test_list_parser(self):
        args = build_list_parser().parse_args(
            ["@channel", "-n", "30", "-p", "2", "--no-media", "--comments"]
        )
        self.assertEqual(args.chat, "@channel")
        self.assertEqual(args.page_size, 30)
        self.assertEqual(args.page, 2)
        self.assertTrue(args.no_media)
        self.assertTrue(args.comments)
        self.assertFalse(args.interactive)

    def test_list_parser_defaults(self):
        args = build_list_parser().parse_args(["channel"])
        self.assertEqual(args.page_size, 20)
        self.assertEqual(args.page, 1)

    def test_chats_parser(self):
        args = build_chats_parser().parse_args(
            [
                "-n",
                "30",
                "-p",
                "2",
                "-k",
                "技术 群",
                "-t",
                "supergroup",
                "--no-archived",
                "--no-media",
            ]
        )
        self.assertEqual(args.page_size, 30)
        self.assertEqual(args.page, 2)
        self.assertEqual(args.keyword, "技术 群")
        self.assertEqual(args.chat_type, "supergroup")
        self.assertTrue(args.no_archived)
        self.assertTrue(args.no_media)

    def test_chats_parser_defaults(self):
        args = build_chats_parser().parse_args([])
        self.assertEqual(args.page_size, 20)
        self.assertEqual(args.page, 1)
        self.assertEqual(args.keyword, "")
        self.assertIsNone(args.chat_type)
        self.assertFalse(args.no_archived)


if __name__ == "__main__":
    unittest.main()
