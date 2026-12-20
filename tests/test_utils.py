import unittest

from tgmsg.utils import format_size, sanitize_filename


class SanitizeFilenameTests(unittest.TestCase):
    def test_keeps_normal_name(self):
        self.assertEqual(sanitize_filename("report_2026.pdf"), "report_2026.pdf")

    def test_strips_path_traversal(self):
        self.assertEqual(sanitize_filename("../../etc/passwd"), "passwd")
        self.assertEqual(sanitize_filename(r"C:\Windows\system32\evil.dll"), "evil.dll")

    def test_replaces_invalid_chars(self):
        self.assertEqual(sanitize_filename('a<b>:c?.jpg'), "a_b__c_.jpg")

    def test_removes_trailing_dots_and_spaces(self):
        self.assertEqual(sanitize_filename("name. . "), "name")

    def test_reserved_windows_names(self):
        self.assertEqual(sanitize_filename("CON.txt"), "_CON.txt")
        self.assertEqual(sanitize_filename("nul"), "_nul")

    def test_empty_or_dots_uses_fallback(self):
        self.assertEqual(sanitize_filename(""), "file")
        self.assertEqual(sanitize_filename(".."), "file")
        self.assertEqual(sanitize_filename("   "), "file")

    def test_truncates_long_names_keep_extension(self):
        name = "a" * 300 + ".mp4"
        result = sanitize_filename(name, max_length=50)
        self.assertLessEqual(len(result), 50)
        self.assertTrue(result.endswith(".mp4"))

    def test_unicode_name(self):
        self.assertEqual(sanitize_filename("测试 文档.pdf"), "测试 文档.pdf")


class FormatSizeTests(unittest.TestCase):
    def test_format_size(self):
        self.assertEqual(format_size(None), "未知")
        self.assertEqual(format_size(0), "0 B")
        self.assertEqual(format_size(1023), "1023 B")
        self.assertEqual(format_size(1024), "1.0 KB")
        self.assertEqual(format_size(1536), "1.5 KB")
        self.assertEqual(format_size(1024 * 1024), "1.0 MB")


if __name__ == "__main__":
    unittest.main()
