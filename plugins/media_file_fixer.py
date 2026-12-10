import argparse
import logging
import os

from flask_sqlalchemy.session import Session

from controller_utils import ActionMediaFolderControllerPlugin, ControllerJob
from db import MediaFile
from feature_flags import MANAGE_MEDIA
from media_queries import find_files_in_folder
from media_utils import get_folder_by_user
from plugin_methods import plugin_string_arg
from text_utils import is_blank, clean_string

DEFAULT_AUDIO_SUFFIX = '-A'
MAX_FOLDER_FILES = 1000

ACTION_MUX = 'action.files.mux'
ACTION_SUBTITLE = 'action.file.subtitle'
ACTION_ENCODE = 'action.file.encode'
ACTION_NORMALIZE = 'action.folder.normalize.names'


class MediaFileFixerPlugin(ActionMediaFolderControllerPlugin):
    """
    Scans a media folder for common download artifacts and fixes them by
    issuing sub-tasks to the mux / subtitle / encode plugins.
    """
    AI_QUICK_DESCRIPTION = ('Scans a media folder for common download artifacts and fixes them by '
                            'issuing mux / subtitle / encode sub-tasks: muxes a <base>-A audio video '
                            'with its <base> video, burns a matching .vtt/.srt into its video, and '
                            'encodes any video that still has no preview (purging the source).')
    AI_LONG_DESCRIPTION = (
        'Controller that runs for a single media folder and walks it in three passes, refetching '
        'the folder once after each pass. Pass 1 (mux): for every video named <base>.<ext> that has '
        'a <base>-A.<ext> video companion (the Audio Suffix is configurable, default -A), issues '
        'action.files.mux with both file ids (video first, then audio) and waits for the whole '
        'batch before moving on; the mux keeps the video name and deletes both sources. '
        'Pass 2 (subtitles): for every video <base>.<ext> that has a <base>.vtt or <base>.srt '
        'companion in the folder, issues action.file.subtitle with that file id and cleanup set '
        'to purge (so the raw source is deleted, leaving the subtitled _sub file with a preview '
        'as the finished file) and waits for the batch. Pass 3 (encode): for every video that '
        'still has no preview (including muxed results, but excluding videos whose subtitle burn '
        'succeeded), issues action.file.encode with cleanup set to purge so the original is '
        'deleted after a successful encode. All '
        'sub-tasks are built from the target plugin effective default arguments (including any '
        'PLUGIN.DEFAULT.* user overrides) plus the overrides the controller applies. A dangling '
        'audio file (a <base>-A with no <base> video, e.g. the video never downloaded) is never '
        'muxed, subtitled or encoded; it is left in place and reported as a warning at the end. '
        'Finally, when (and only when) nothing went wrong - no failed sub-tasks and no dangling '
        'audio files - it issues action.folder.normalize.names on the folder so the file names '
        'are cleaned up; if anything is left dangling or a sub-task failed, normalization is '
        'skipped and the task finishes as a warning. Runs at weight 1 and holds the shared '
        'controller lock for the whole run, so no other controller executes while it is working.')

    def __init__(self):
        super().__init__()
        self.prefix_lang_id = 'medfix'

    def get_sort(self):
        return {'id': 'media_file_fixer', 'sequence': 1}

    def add_args(self, parser: argparse):
        pass

    def use_args(self, args):
        pass

    def get_action_name(self):
        return 'Media File Fixer'

    def get_action_id(self):
        return 'action.folder.file_fixer'

    def get_action_icon(self):
        return 'build'

    def get_action_args(self):
        result = super().get_action_args()

        result.append(plugin_string_arg('Audio Suffix', 'audio_suffix',
                                        'Suffix that marks an audio companion file; the video file '
                                        'has the same name without the suffix (default: -A)'))

        return result

    def process_action_args(self, args):
        results = []

        if 'folder_id' not in args or is_blank(args['folder_id']):
            results.append('folder_id is required')

        if 'audio_suffix' not in args or is_blank(args['audio_suffix']):
            args['audio_suffix'] = DEFAULT_AUDIO_SUFFIX
        else:
            args['audio_suffix'] = clean_string(args['audio_suffix'])

        if len(results) > 0:
            return results
        return None

    def get_feature_flags(self):
        return MANAGE_MEDIA

    def create_task(self, db_session: Session, args):
        return MediaFileFixerJob("MediaFileFixer", 'Fixing: ' + args['folder_id'],
                                 args['folder_id'], args['audio_suffix'])


class MediaFileFixerJob(ControllerJob):
    """
    Controller task that scans one media folder in three passes and fixes
    common download artifacts by issuing sub-tasks:

      Pass 1 (mux):      <base>-A video + <base> video      -> action.files.mux
      Pass 2 (subtitle): <base> video + <base>.vtt/.srt     -> action.file.subtitle (cleanup purge)
      Pass 3 (encode):   <base> video without preview       -> action.file.encode (cleanup purge)
      Pass 4 (normalize): the whole folder                   -> action.folder.normalize.names

    The folder is refetched once after each pass, so each pass sees the
    results of the previous one without re-scanning after every sub-task.
    A dangling audio file (no video counterpart) is left untouched and
    reported as a warning at the end.

    Normalization (pass 4) only runs when everything else went fine: no
    dangling audio files remain and no sub-task failed or was cancelled.
    Otherwise it is skipped and the task finishes as a warning.
    """

    def __init__(self, name, description, folder_id: str, audio_suffix: str = DEFAULT_AUDIO_SUFFIX):
        super().__init__(name, description)
        self.folder_id = folder_id
        self.audio_suffix = audio_suffix

    # -- file helpers --------------------------------------------------------

    @staticmethod
    def _base_name(filename: str) -> str:
        base, _ext = os.path.splitext(filename)
        return base

    def _is_audio_file(self, base: str) -> bool:
        return self.audio_suffix != '' and base.endswith(self.audio_suffix) and \
            len(base) > len(self.audio_suffix)

    @staticmethod
    def _is_video(file: MediaFile) -> bool:
        return file.mime_type is not None and file.mime_type.startswith('video/')

    def _load_files(self, db_session: Session) -> list[MediaFile]:
        # Sub-tasks run in their own sessions and commit their changes; expire
        # this session's cached objects so the refetch reflects the latest
        # committed state of the folder (new rows, deleted rows, flipped flags).
        db_session.expire_all()
        files = find_files_in_folder(self.folder_id, None, 0, MAX_FOLDER_FILES, db_session=db_session)
        return files or []

    # -- pass planning ---------------------------------------------------------

    def _plan_mux_pass(self, files: list[MediaFile]) -> list[tuple[MediaFile, MediaFile]]:
        """
        (video, audio) pairs whose names match <base> and <base><audio_suffix>.
        A dangling audio file (no video counterpart) produces no pair.
        """
        audio_by_video_base: dict[str, list[MediaFile]] = {}
        for f in files:
            if not self._is_video(f):
                continue
            base = self._base_name(f.filename)
            if self._is_audio_file(base):
                video_base = base[:len(base) - len(self.audio_suffix)]
                audio_by_video_base.setdefault(video_base, []).append(f)

        pairs = []
        paired_audio_ids = set()
        for f in files:
            if not self._is_video(f):
                continue
            base = self._base_name(f.filename)
            if self._is_audio_file(base):
                continue  # audio side; only acted on through its video
            candidates = audio_by_video_base.get(base, [])
            if not candidates:
                continue
            audio = candidates[0]
            if audio.id in paired_audio_ids:
                continue
            pairs.append((f, audio))
            paired_audio_ids.add(audio.id)
            if len(candidates) > 1:
                self.warn(f'{f.filename}: {len(candidates) - 1} extra audio file(s) for base {base}; '
                          f'using {audio.filename}')
        return pairs

    def _plan_subtitle_pass(self, files: list[MediaFile]) -> list[MediaFile]:
        """
        Videos that have a <base>.srt or <base>.vtt companion in the folder.
        Dangling audio files are left alone.
        """
        names = {f.filename for f in files}
        planned = []
        for f in files:
            if not self._is_video(f):
                continue
            base = self._base_name(f.filename)
            if self._is_audio_file(base):
                continue  # dangling or paired audio: leave alone
            if (base + '.srt') in names or (base + '.vtt') in names:
                planned.append(f)
        return planned

    def _plan_encode_pass(self, files: list[MediaFile], skip_ids: set[str]) -> list[MediaFile]:
        """
        Videos without a preview.  Dangling audio files and videos whose
        subtitle burn succeeded (skip_ids) are left alone.
        """
        planned = []
        for f in files:
            if not self._is_video(f) or f.id in skip_ids:
                continue
            if self._is_audio_file(self._base_name(f.filename)):
                continue  # dangling audio: leave alone
            if f.preview:
                continue
            planned.append(f)
        return planned

    # -- passes -----------------------------------------------------------------

    def _mux_pass(self, db_session: Session) -> None:
        files = self._load_files(db_session)
        pairs = self._plan_mux_pass(files)
        if not pairs:
            self.info('Mux pass: no video + audio pairs to mux')
            return

        self.info(f'Mux pass: muxing {len(pairs)} pair(s)')
        task_ids = []
        for video, audio in pairs:
            # Only the file ids are fixed by the controller; dest / postfix come
            # from the mux plugin's effective defaults (honoring PLUGIN.DEFAULT.*).
            ids = self.issue_task(db_session, ACTION_MUX,
                                  {'file_id': video.id + ',' + audio.id})
            if ids:
                task_ids.extend(ids)
            else:
                self.warn(f'Could not issue mux for {video.filename} + {audio.filename}')

        if task_ids:
            self.wait_for_tasks(task_ids)

    def _subtitle_pass(self, db_session: Session) -> set[str]:
        """Returns the ids of videos whose subtitle burn succeeded."""
        files = self._load_files(db_session)
        planned = self._plan_subtitle_pass(files)
        if not planned:
            self.info('Subtitle pass: no video + subtitle pairs to burn')
            return set()

        self.info(f'Subtitle pass: burning subtitles into {len(planned)} file(s) (cleanup purge)')
        file_by_task: dict[int, str] = {}
        task_ids = []
        for video in planned:
            # cleanup purge: the raw source (no preview) is deleted after a
            # successful burn, leaving only the subtitled _sub file (which has
            # a preview) as the finished file for this episode.
            ids = self.issue_task(db_session, ACTION_SUBTITLE,
                                  {'file_id': video.id, 'cleanup': 'purge'})
            if ids:
                task_ids.extend(ids)
                for tid in ids:
                    file_by_task[tid] = video.id
            else:
                self.warn(f'Could not issue subtitle burn for {video.filename}')

        subtitled = set()
        if task_ids:
            self.wait_for_tasks(task_ids)
            for tid, file_id in file_by_task.items():
                record = self.get_sub_task(tid)
                if record is not None and record['state'] == 'worked':
                    subtitled.add(file_id)
        return subtitled

    def _encode_pass(self, db_session: Session, skip_ids: set[str]) -> None:
        files = self._load_files(db_session)
        planned = self._plan_encode_pass(files, skip_ids)
        if not planned:
            self.info('Encode pass: no preview-less videos to encode')
            return

        self.info(f'Encode pass: encoding {len(planned)} file(s) (cleanup purge)')
        task_ids = []
        for video in planned:
            ids = self.issue_task(db_session, ACTION_ENCODE,
                                  {'file_id': video.id, 'cleanup': 'purge'})
            if ids:
                task_ids.extend(ids)
            else:
                self.warn(f'Could not issue encode for {video.filename}')

        if task_ids:
            self.wait_for_tasks(task_ids)

    def _dangling_audio_files(self, db_session: Session) -> list[MediaFile]:
        files = self._load_files(db_session)
        return [f for f in files
                if self._is_video(f) and self._is_audio_file(self._base_name(f.filename))]

    def _normalize_pass(self, db_session: Session) -> None:
        self.info('Normalize pass: cleaning up file names')
        ids = self.issue_task(db_session, ACTION_NORMALIZE, {'folder_id': self.folder_id})
        if not ids:
            self.warn('Could not issue name normalization for the folder')
            return
        self.wait_for_tasks(ids)

    # -- main --------------------------------------------------------------------

    def run(self, db_session: Session):
        if is_blank(self.folder_id):
            self.set_failure()
            self.error('No folder to fix')
            return

        try:
            folder_row = get_folder_by_user(self.folder_id, self.user, db_session)
        except ValueError as ve:
            logging.exception(ve)
            self.error(str(ve))
            self.set_failure()
            return

        self.ref_folder_id = folder_row.id
        self.ref_folder_name = folder_row.name if hasattr(folder_row, 'name') else str(folder_row.id)
        self.ref_folder_preview = folder_row.preview == True

        # Pass 1: mux all <base>-A / <base> pairs, then refetch once.
        self.update_progress(10.0)
        self._mux_pass(db_session)
        if self.is_cancelled:
            self.info('Cancelled after mux pass')
            return

        # Pass 2: burn subtitles for every video with a .vtt/.srt companion.
        self.update_progress(45.0)
        subtitled = self._subtitle_pass(db_session)
        if self.is_cancelled:
            self.info('Cancelled after subtitle pass')
            return

        # Pass 3: encode every video that still has no preview.
        self.update_progress(80.0)
        self._encode_pass(db_session, subtitled)
        if self.is_cancelled:
            self.info('Cancelled after encode pass')
            return

        # Pass 4: normalize the file names, but only when everything else is
        # fine - no sub-task failed or was cancelled, and no audio file is
        # left dangling.  Renaming a half-fixed folder would hide the mess.
        self.update_progress(95.0)
        summary = self._summarize()
        dangling = self._dangling_audio_files(db_session)
        for f in dangling:
            self.warn(f'Dangling audio file without a video counterpart: {f.filename}')

        if summary['failed'] > 0 or summary['cancelled'] > 0 or dangling:
            self.info('Skipping name normalization: the folder is not fully fixed')
        else:
            self._normalize_pass(db_session)
            summary = self._summarize()

        self.update_progress(100.0)
        self.info(f'Fixer finished for {self.ref_folder_name}: {summary}')

        # A warning when any sub-task failed or was cancelled, or when a
        # dangling file was left behind (normalization was skipped).
        if summary['failed'] > 0 or summary['cancelled'] > 0 or dangling:
            self.set_warning()
        else:
            self.set_worked()
