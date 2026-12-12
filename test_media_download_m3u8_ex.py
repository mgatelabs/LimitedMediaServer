import os
import tempfile
from unittest import TestCase
from unittest.mock import patch

from m3u8_parser import M3u8SegmentEntry
from plugins.media_download_m3u8_ex import _validate_downloaded_segments


class _StubTask:
    def __init__(self):
        self.progress_values = []

    def update_progress(self, value):
        self.progress_values.append(value)

    def error(self, message):
        pass

    def trace(self, message):
        pass


def _run_validate(folder: str, entries: list, encrypted: bool, probe_result: str | None = None):
    task = _StubTask()
    total = len(entries)
    confirmed = [0]
    rejected = [0]
    with patch('plugins.media_download_m3u8_ex.get_file_formats', return_value=probe_result):
        _validate_downloaded_segments(entries, folder, encrypted, task, total, confirmed, rejected)
    return confirmed[0], rejected[0]


class TestValidateDownloadedSegments(TestCase):

    def _make_entries(self, n: int, folder: str, ext: str = 'mp4') -> list:
        entries = []
        for i in range(n):
            name = f'seg_{i}.{ext}'
            with open(os.path.join(folder, name), 'wb') as f:
                f.write(b'\x00' * (100 * 1024))
            entries.append(M3u8SegmentEntry(
                extinf_line='#EXTINF:4.0,',
                uri=f'https://cdn.example.com/hls/{name}',
                local_name=name,
            ))
        return entries

    def test_encrypted_segments_are_renamed_to_ts(self):
        """Regression test: the batch-download refactor stopped moving files
        for encrypted streams, so the rewritten playlist (seg_N.ts) pointed at
        files that were still named seg_N.mp4.  The fix must move encrypted
        segments to the name the rewritten playlist references."""
        with tempfile.TemporaryDirectory() as folder:
            entries = self._make_entries(3, folder, 'mp4')
            confirmed, rejected = _run_validate(folder, entries, encrypted=True)

            self.assertEqual(3, confirmed)
            self.assertEqual(0, rejected)
            for i, entry in enumerate(entries):
                self.assertTrue(os.path.exists(os.path.join(folder, f'seg_{i}.ts')),
                                f'seg_{i}.ts missing on disk')
                self.assertFalse(os.path.exists(os.path.join(folder, f'seg_{i}.mp4')),
                                 f'seg_{i}.mp4 was not renamed')
                self.assertEqual('ts', entry.determined_extension)
                self.assertTrue(entry.valid)
                self.assertFalse(entry.missing)

    def test_unencrypted_segments_are_renamed_to_probed_extension(self):
        with tempfile.TemporaryDirectory() as folder:
            entries = self._make_entries(2, folder, 'mp4')
            confirmed, rejected = _run_validate(folder, entries, encrypted=False, probe_result='ts')

            self.assertEqual(2, confirmed)
            self.assertEqual(0, rejected)
            self.assertTrue(os.path.exists(os.path.join(folder, 'seg_0.ts')))
            self.assertTrue(os.path.exists(os.path.join(folder, 'seg_1.ts')))
            self.assertEqual('ts', entries[0].determined_extension)
            self.assertTrue(entries[0].valid)

    def test_unrecognized_format_is_renamed_to_mp4_and_marked_invalid(self):
        """get_file_formats returning None means the entry is excluded from the
        playlist, but the file must still be renamed so no stale seg_N.mp4
        (or seg_N.{probed ext}) lingers in the temp folder."""
        with tempfile.TemporaryDirectory() as folder:
            entries = self._make_entries(1, folder, 'mp4')
            confirmed, rejected = _run_validate(folder, entries, encrypted=False, probe_result=None)

            self.assertEqual(0, confirmed)
            self.assertEqual(0, rejected)
            self.assertTrue(os.path.exists(os.path.join(folder, 'seg_0.mp4')))
            self.assertEqual('mp4', entries[0].determined_extension)
            self.assertFalse(entries[0].valid)
            self.assertFalse(entries[0].missing)

    def test_png_pipe_format_is_treated_as_ts(self):
        with tempfile.TemporaryDirectory() as folder:
            entries = self._make_entries(1, folder, 'mp4')
            confirmed, rejected = _run_validate(folder, entries, encrypted=False, probe_result='png_pipe')

            self.assertEqual(1, confirmed)
            self.assertTrue(os.path.exists(os.path.join(folder, 'seg_0.ts')))
            self.assertEqual('ts', entries[0].determined_extension)
            self.assertTrue(entries[0].valid)

    def test_aac_probe_result_checks_short_transport_stream_packets(self):
        ts_payload = (b'\x47\x40\x00\x10' + b'\xff' * 184) * 4
        png_prefix = b'\x89PNG\r\n\x1a\nIEND\xaeB`\x82'
        for payload, expected_name in (
            (ts_payload, 'seg_0.ts'),
            (png_prefix + ts_payload, 'seg_0.ts'),
            (b'\xff\xf1' + b'\x00' * 750, 'seg_0.aac'),
        ):
            with self.subTest(expected_name=expected_name, size=len(payload)), tempfile.TemporaryDirectory() as folder:
                entries = self._make_entries(1, folder)
                with open(os.path.join(folder, entries[0].local_name), 'wb') as segment:
                    segment.write(payload)

                self.assertEqual((1, 0), _run_validate(folder, entries, encrypted=False, probe_result='aac'))
                self.assertEqual(expected_name, entries[0].effective_name)
                self.assertTrue(os.path.isfile(os.path.join(folder, expected_name)))

    def test_small_text_files_are_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            with open(os.path.join(folder, 'seg_0.mp4'), 'w', encoding='utf-8') as f:
                f.write('<html>404 Not Found</html>')
            entry = M3u8SegmentEntry(
                extinf_line='#EXTINF:4.0,',
                uri='https://cdn.example.com/hls/seg_0.mp4',
                local_name='seg_0.mp4',
            )
            confirmed, rejected = _run_validate(folder, [entry], encrypted=True)

            self.assertEqual(0, confirmed)
            self.assertEqual(1, rejected)
            self.assertFalse(os.path.exists(os.path.join(folder, 'seg_0.mp4')))
            self.assertFalse(entry.valid)
            self.assertTrue(entry.missing)

    def test_missing_files_are_marked_missing(self):
        with tempfile.TemporaryDirectory() as folder:
            entry = M3u8SegmentEntry(
                extinf_line='#EXTINF:4.0,',
                uri='https://cdn.example.com/hls/seg_0.mp4',
                local_name='seg_0.mp4',
            )
            confirmed, rejected = _run_validate(folder, [entry], encrypted=True)

            self.assertEqual(0, confirmed)
            self.assertEqual(0, rejected)
            self.assertFalse(entry.valid)
            self.assertTrue(entry.missing)
