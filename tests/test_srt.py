import unittest

from srt_parser import parse_srt


class ParseSrtTests(unittest.TestCase):
    def test_parses_multiline_text_and_strips_formatting(self):
        cues = parse_srt(
            "\ufeff1\r\n"
            "00:00:01,250 --> 00:00:02,500\r\n"
            "<i>Xin</i>\r\n"
            "chào bạn!\r\n\r\n"
            "2\n"
            "00:00:03.000 --> 00:00:04.000\n"
            "{\\an8}Tạm biệt.\n"
        )

        self.assertEqual(
            [(cue.start_ms, cue.end_ms, cue.text) for cue in cues],
            [
                (1250, 2500, "Xin chào bạn!"),
                (3000, 4000, "Tạm biệt."),
            ],
        )

    def test_ignores_invalid_or_empty_cues(self):
        cues = parse_srt(
            "1\n00:00:01,000 --> 00:00:01,000\nKhông hợp lệ\n\n"
            "2\n00:00:02,000 --> 00:00:03,000\n<i></i>\n"
        )
        self.assertEqual(cues, [])


if __name__ == "__main__":
    unittest.main()
