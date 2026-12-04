from unittest import TestCase

from media_utils import parse_range_header


class TestParseRangeHeader(TestCase):
    SIZE = 1024

    def test_start_and_end(self):
        self.assertEqual((0, 99), parse_range_header('bytes=0-99', self.SIZE))

    def test_open_ended(self):
        self.assertEqual((1000, 1023), parse_range_header('bytes=1000-', self.SIZE))

    def test_end_past_file_is_clamped(self):
        self.assertEqual((0, 1023), parse_range_header('bytes=0-1048575', self.SIZE))
        self.assertEqual((1000, 1023), parse_range_header('bytes=1000-1024', self.SIZE))

    def test_suffix_range(self):
        self.assertEqual((924, 1023), parse_range_header('bytes=-100', self.SIZE))

    def test_suffix_larger_than_file(self):
        self.assertEqual((0, 1023), parse_range_header('bytes=-5000', self.SIZE))

    def test_last_byte(self):
        self.assertEqual((1023, 1023), parse_range_header('bytes=1023-', self.SIZE))

    def test_start_past_end_of_file(self):
        with self.assertRaises(ValueError):
            parse_range_header('bytes=1024-', self.SIZE)
        with self.assertRaises(ValueError):
            parse_range_header('bytes=2000-3000', self.SIZE)

    def test_start_after_end(self):
        with self.assertRaises(ValueError):
            parse_range_header('bytes=500-100', self.SIZE)

    def test_empty_suffix(self):
        with self.assertRaises(ValueError):
            parse_range_header('bytes=-0', self.SIZE)

    def test_malformed(self):
        for header in ['bytes=', 'bytes=abc-', 'bytes=0-1,5-6', 'bytes=-']:
            with self.assertRaises(ValueError, msg=header):
                parse_range_header(header, self.SIZE)

    def test_empty_file(self):
        with self.assertRaises(ValueError):
            parse_range_header('bytes=0-', 0)

    def test_not_bytes_unit(self):
        self.assertEqual((0, 1023), parse_range_header('items=0-5', self.SIZE))
