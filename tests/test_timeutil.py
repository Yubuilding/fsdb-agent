import unittest

from fsdb_agent.timeutil import parse_time


class TimeUtilTest(unittest.TestCase):
    def test_parse_and_format_ns(self):
        self.assertEqual(parse_time("125430ns").format(), "125430ns")

    def test_window_subtract_clamps_at_zero(self):
        self.assertEqual(parse_time("50ns").minus(parse_time("100ns")).format(), "0ns")

    def test_us_conversion(self):
        self.assertEqual(parse_time("1.5us").format(), "1500ns")


if __name__ == "__main__":
    unittest.main()
