import os
import shutil
import tempfile
from unittest import TestCase, mock

import plugins.media_download_yt_music as yt_music


class TestDownloadYtMusicSplitChapters(TestCase):
    """Runs DownloadYtMusic with yt-dlp replaced by creating the files it would write."""

    def setUp(self):
        self.temp_path = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.temp_path, ignore_errors=True)

    def run_task(self, file_names, split_chapters=True):
        class FakeProcess:
            def __init__(self, args, cwd):
                for file_name in file_names:
                    open(os.path.join(cwd, file_name), 'wb').close()
                self.returncode = 0

            def wait(self):
                pass

        ingested = []

        def fake_ingest(item_path, item_name, *args):
            ingested.append(item_name)
            return True

        task = yt_music.DownloadYtMusic('test', 'test', 'folder', 'https://example.com', split_chapters, 'primary',
                                        self.temp_path, self.temp_path, self.temp_path)

        with mock.patch.object(yt_music.subprocess, 'Popen', FakeProcess), \
                mock.patch.object(yt_music, 'find_folder_by_id', return_value=mock.MagicMock()), \
                mock.patch.object(yt_music, 'ingest_file', fake_ingest), \
                mock.patch.object(yt_music, 'extract_album_art', return_value='cover.jpg'), \
                mock.patch.object(yt_music, 'crop_and_resize'), \
                mock.patch.object(yt_music, 'replace_album_art_d3'):
            task.run(mock.MagicMock())

        return sorted(ingested)

    def test_video_with_chapters(self):
        names = self.run_task([
            'Test Album [abcDEF12345].mp3',
            'Test Album - 001 Intro [abcDEF12345].mp3',
            'Test Album - 002 Second Song [abcDEF12345].mp3',
            'Test Album - 003 Outro [abcDEF12345].mp3',
        ])
        self.assertEqual(['Intro[abcDEF12345].mp3', 'Outro[abcDEF12345].mp3', 'Second Song[abcDEF12345].mp3'],
                         names)

    def test_video_without_chapters_keeps_name(self):
        names = self.run_task(['Single Song [xyzXYZ98765].mp3'])
        self.assertEqual(['Single Song [xyzXYZ98765].mp3'], names)

    def test_playlist_mixing_chapters_and_no_chapters(self):
        names = self.run_task([
            'Test Album [abcDEF12345].mp3',
            'Test Album - 001 Intro [abcDEF12345].mp3',
            'Test Album - 002 Outro [abcDEF12345].mp3',
            'Single Song [xyzXYZ98765].mp3',
        ])
        self.assertEqual(['Intro[abcDEF12345].mp3', 'Outro[abcDEF12345].mp3', 'Single Song [xyzXYZ98765].mp3'],
                         names)

    def test_name_without_video_id(self):
        names = self.run_task(['Single Song.mp3'])
        self.assertEqual(['Single Song.mp3'], names)

    def test_single_file_mode_keeps_names(self):
        names = self.run_task(['Test Album [abcDEF12345].mp3'], split_chapters=False)
        self.assertEqual(['Test Album [abcDEF12345].mp3'], names)
