import os
import tempfile
from unittest import TestCase

from m3u8_parser import M3u8Playlist, M3u8PassthroughEntry

BASE_URL = 'https://cdn.example.com/hls/'


def _write(playlist: M3u8Playlist) -> list[str]:
    with tempfile.TemporaryDirectory() as folder:
        path = os.path.join(folder, 'remade.m3u8')
        playlist.write(path)
        with open(path) as f:
            return f.read().splitlines()


class TestM3u8Playlist(TestCase):

    def test_relative_key_uri_is_rewritten(self):
        text = '\n'.join([
            '#EXTM3U',
            '#EXT-X-KEY:METHOD=AES-128,URI="enc.key",IV=0x0102',
            '#EXTINF:4.0,',
            'seg1.ts',
        ])
        playlist = M3u8Playlist.parse(text, BASE_URL)

        keys = playlist.key_entries()
        self.assertEqual(1, len(keys))
        self.assertEqual(BASE_URL + 'enc.key', keys[0].uri)

        lines = _write(playlist)
        self.assertIn('#EXT-X-KEY:METHOD=AES-128,URI="download_0.key",IV=0x0102', lines)

    def test_absolute_key_uri_is_rewritten(self):
        text = '\n'.join([
            '#EXTM3U',
            '#EXT-X-KEY:METHOD=AES-128,URI="https://keys.example.com/a/../k.bin?t=1"',
            '#EXTINF:4.0,',
            'seg1.ts',
        ])
        lines = _write(M3u8Playlist.parse(text, BASE_URL))
        self.assertIn('#EXT-X-KEY:METHOD=AES-128,URI="download_0.key"', lines)

    def test_noop_key_is_written_verbatim(self):
        text = '\n'.join([
            '#EXTM3U',
            '#EXT-X-KEY:METHOD=NONE',
            '#EXTINF:4.0,',
            'seg1.ts',
        ])
        playlist = M3u8Playlist.parse(text, BASE_URL)
        self.assertEqual([], playlist.key_entries())
        self.assertIn('#EXT-X-KEY:METHOD=NONE', _write(playlist))

    def test_map_keeps_byterange(self):
        text = '\n'.join([
            '#EXTM3U',
            '#EXT-X-MAP:URI="main.mp4",BYTERANGE="720@0"',
            '#EXTINF:4.0,',
            'seg1.m4s',
        ])
        playlist = M3u8Playlist.parse(text, BASE_URL)
        self.assertEqual(BASE_URL + 'main.mp4', playlist.map_entries()[0].uri)
        self.assertIn('#EXT-X-MAP:URI="download_0.map",BYTERANGE="720@0"', _write(playlist))

    def test_tags_between_extinf_and_uri(self):
        text = '\n'.join([
            '#EXTM3U',
            '#EXTINF:4.0,',
            '#EXT-X-BYTERANGE:1000@720',
            'main.mp4',
            '#EXTINF:4.0,',
            '#EXT-X-BYTERANGE:1000',
            'main.mp4',
            '#EXT-X-ENDLIST',
        ])
        playlist = M3u8Playlist.parse(text, BASE_URL)

        segments = playlist.segments()
        self.assertEqual(2, len(segments))
        self.assertEqual(BASE_URL + 'main.mp4', segments[0].uri)
        self.assertEqual(['#EXT-X-BYTERANGE:1000@720'], segments[0].tag_lines)
        self.assertEqual(['#EXT-X-BYTERANGE:1000'], segments[1].tag_lines)

        self.assertEqual([
            '#EXTM3U',
            '#EXTINF:4.0,',
            '#EXT-X-BYTERANGE:1000@720',
            'seg_0.mp4',
            '#EXTINF:4.0,',
            '#EXT-X-BYTERANGE:1000',
            'seg_1.mp4',
            '#EXT-X-ENDLIST',
        ], _write(playlist))

    def test_invalid_segment_drops_its_tags(self):
        text = '\n'.join([
            '#EXTM3U',
            '#EXTINF:4.0,',
            '#EXT-X-BYTERANGE:1000@0',
            'main.mp4',
            '#EXTINF:4.0,',
            '#EXT-X-BYTERANGE:1000@1000',
            'main.mp4',
        ])
        playlist = M3u8Playlist.parse(text, BASE_URL)
        playlist.segments()[0].valid = False

        self.assertEqual([
            '#EXTM3U',
            '#EXTINF:4.0,',
            '#EXT-X-BYTERANGE:1000@1000',
            'seg_1.mp4',
        ], _write(playlist))

    def test_key_between_extinf_and_uri(self):
        text = '\n'.join([
            '#EXTM3U',
            '#EXTINF:4.0,',
            '#EXT-X-KEY:METHOD=AES-128,URI="k1.key"',
            'seg1.ts',
        ])
        playlist = M3u8Playlist.parse(text, BASE_URL)
        self.assertEqual(1, len(playlist.key_entries()))
        self.assertEqual(1, len(playlist.segments()))
        self.assertEqual([], playlist.segments()[0].tag_lines)

    def test_extinf_without_uri_is_passthrough(self):
        text = '\n'.join([
            '#EXTM3U',
            '#EXTINF:4.0,',
            'seg1.ts',
            '#EXTINF:4.0,',
            '#EXT-X-ENDLIST',
        ])
        playlist = M3u8Playlist.parse(text, BASE_URL)
        self.assertEqual(1, len(playlist.segments()))
        self.assertIsInstance(playlist.entries[-2], M3u8PassthroughEntry)
        self.assertEqual([
            '#EXTM3U',
            '#EXTINF:4.0,',
            'seg_0.mp4',
            '#EXTINF:4.0,',
            '#EXT-X-ENDLIST',
        ], _write(playlist))

    def test_blank_lines_and_effective_name(self):
        text = '#EXTM3U\n\n#EXTINF:4.0,\n\nseg1.ts\n\n#EXT-X-ENDLIST\n'
        playlist = M3u8Playlist.parse(text, BASE_URL)
        segment = playlist.segments()[0]
        self.assertEqual(BASE_URL + 'seg1.ts', segment.uri)
        segment.determined_extension = 'ts'
        self.assertEqual(['#EXTM3U', '#EXTINF:4.0,', 'seg_0.ts', '#EXT-X-ENDLIST'], _write(playlist))
