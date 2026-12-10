"""
Controller task support.

A *controller* is a plugin/task that orchestrates other plugins: it issues
sub-tasks (built from a plugin's effective default arguments plus explicit
overrides), validates them through the plugin's own process_action_args,
queues them through the TaskManager, waits for them, and mirrors their
important log lines back into its own log.

Mutual exclusion: every controller task holds the shared lock key
(CONTROLLER_LOCK_KEY) for the duration of its run.  The TaskManager's
KeyLockManager allows only one holder per key, and get_task_queue() skips
lock-blocked tasks, so while one controller is executing no other controller
may execute - but sub-tasks and ordinary tasks keep running normally.

Usage example (a "correct video folder" controller):

    class CorrectVideoPlugin(ActionMediaFolderPlugin, ActionControllerPlugin):
        ...
        def create_task(self, db_session, args):
            # weight 1: a controller only orchestrates; it never hogs capacity,
            # so its sub-tasks (heavy encode jobs) run on the other workers.
            return CorrectVideoJob("CorrectVideo", f'Correct: {args["folder_id"]}',
                                   args['folder_id'])

    class CorrectVideoJob(ControllerJob):
        def run(self, db_session):
            for video in self._videos_to_fix():
                # mux the -A variant first
                mux_ids = self.issue_task(db_session, 'action.files.mux',
                                          {'file_id': f'{video.id},{video.audio_id}',
                                           'dest': 'primary'})
                self.wait_for_tasks(mux_ids)
                # then burn subtitles, etc.
                ...

Note: sub-tasks run on the worker pool, so while a controller waits on a heavy
sub-task the other workers stay free for ordinary tasks.  Cancellation of a
controller removes queued sub-tasks and cancels running ones, then the
controller finishes as a warning.
"""
import time
from collections.abc import Iterable

from flask import current_app
from flask_sqlalchemy.session import Session

from plugin_system import ActionPlugin, ActionMediaPlugin, ActionMediaFolderPlugin, \
    ActionBookGeneralPlugin, ActionBookSpecificPlugin, effective_arg_default
from thread_utils import TaskWrapper

CONTROLLER_LOCK_KEY = 'controller'
DEFAULT_POLL_SECONDS = 1.5


class ActionControllerPlugin(ActionPlugin):
    """
    Base class for controller plugins.

    A controller plugin is a normal action plugin whose task is allowed to
    issue and wait for sub-tasks of other plugins.  While a controller task
    is executing, no other controller task may execute.
    """
    IS_CONTROLLER = True

    def get_controller_lock_key(self) -> str:
        """
        Lock key shared by the controller tasks.  While one task holds this
        key no other task with the same key may run.  Defaults to a single
        global key so only one controller of any kind executes at a time;
        override per family if parallel controller families are wanted.
        """
        return CONTROLLER_LOCK_KEY


# Domain-specific controller bases.
#
# Each combines a domain base (which supplies its action args, config
# absorption, category and standalone-ness) with the controller marker
# (IS_CONTROLLER + get_controller_lock_key).  A concrete controller
# therefore inherits everything it needs from the domain base and the
# sub-task machinery from ActionControllerPlugin:
#
#     class MyController(ActionMediaFolderControllerPlugin):
#         ...


class ActionMediaControllerPlugin(ActionMediaPlugin, ActionControllerPlugin):
    """
    Controller base for whole-media-library actions (category "media").
    Inherits the media primary/archive/temp paths from ActionMediaPlugin.
    """


class ActionMediaFolderControllerPlugin(ActionMediaFolderPlugin, ActionControllerPlugin):
    """
    Controller base for a single media folder (category "media_folder").
    Inherits the folder_id argument and media paths from ActionMediaFolderPlugin.
    """


class ActionVolumeControllerPlugin(ActionBookGeneralPlugin, ActionControllerPlugin):
    """
    Controller base for whole-volume (library-wide) book/volume actions
    (category "book").  Inherits the volume folder/format config and
    standalone-ness from ActionBookGeneralPlugin.
    """


class ActionBookControllerPlugin(ActionBookSpecificPlugin, ActionControllerPlugin):
    """
    Controller base for a single book (category "book").
    Inherits the book_id argument and volume config from ActionBookSpecificPlugin.
    """


class ControllerJob(TaskWrapper):
    """
    Base class for controller task wrappers.

    Adds the ability to issue sub-tasks to other plugins, queue them through
    the TaskManager, wait for their completion, and mirror their warnings and
    errors into this task's log.  Sub-task state is tracked on the parent
    (TaskWrapper.sub_tasks) and exposed through the task status endpoints.
    """

    def __init__(self, name, description, lock_key: str = CONTROLLER_LOCK_KEY,
                 poll_seconds: float = DEFAULT_POLL_SECONDS):
        super().__init__(name, description)
        self.set_locking_key(lock_key)
        self.poll_seconds = poll_seconds

    def get_sub_task(self, task_id: int) -> dict | None:
        for record in self.sub_tasks:
            if record['task_id'] == task_id:
                return record
        return None

    # -- Issuing -----------------------------------------------------------

    def issue_task(self, db_session: Session, action_id: str, overrides: dict = None,
                   priority: int | None = None, logging_level: int | None = None) -> list[int]:
        """
        Build, validate, and queue a sub-task for the given plugin action.

        The argument dict is started from the plugin's effective defaults
        (its declared defaults plus any PLUGIN.DEFAULT.* user overrides) and
        then updated with `overrides`.  Validation runs through the plugin's
        own process_action_args, so the same rules apply as when the user
        runs the plugin from the UI.

        :param db_session: The session of this (controller) task.
        :param action_id: The plugin action id, e.g. 'action.file.encode'.
        :param overrides: Explicit argument values, e.g. {'file_id': '123'}.
        :param priority: Optional queue priority for the sub-task (lower runs first).
        :param logging_level: Optional logging level; defaults to this task's level.
        :return: List of new task ids (empty on failure).
        """
        # Imported lazily to avoid a circular import at module load time
        # (process_routes imports thread_utils, which this module also imports).
        from process_routes import task_manager

        config = current_app.config
        plugin = None
        for candidate in config.get('PLUGINS', {}).get('all', []):
            if candidate.get_action_id() == action_id:
                plugin = candidate
                break

        if plugin is None:
            self.error(f'Unknown plugin action: {action_id}')
            return []

        if isinstance(plugin, ActionControllerPlugin):
            self.error(f'Cannot nest a controller inside a controller: {action_id}')
            return []

        user = self.user or {}
        features = user.get('features', 0)
        if (plugin.get_feature_flags() & features) != plugin.get_feature_flags():
            self.error(f'Not allowed to run {action_id} for user {user.get("username", "?")}')
            return []

        # Effective defaults: declared defaults plus any PLUGIN.DEFAULT.* user override.
        # The '_*' args (logging level, duplicate checking) are synthetic UI args
        # added by add_logging_arg, not real arguments, so they are not seeded here.
        args = {arg['id']: effective_arg_default(action_id, arg, config)
                for arg in plugin.get_action_args() if not arg['id'].startswith('_')}
        if overrides:
            args.update(overrides)
        args['_user_details'] = user

        errors = plugin.process_action_args(args)
        if errors:
            self.error(f'Argument validation failed for {action_id}: {errors}')
            return []

        created = plugin.create_task(db_session, args)
        if created is None:
            self.error(f'Plugin {action_id} did not create a task')
            return []
        if not isinstance(created, Iterable):
            created = [created]

        task_ids = []
        for task in created:
            task.update_user(user)
            task.update_logging_level(logging_level if logging_level is not None else self.logging_level)
            if priority is not None:
                task.priority = priority
            if task.get_locking_key() == self.get_locking_key():
                # A sub-task must never hold the controller lock (would deadlock)
                task.set_locking_key(None)
            task_manager.add_task(task)
            task_ids.append(task.task_id)
            record = {'task_id': task.task_id, 'action': action_id, 'name': task.name,
                      'description': task.description, 'state': 'queued', 'progress': 0.0,
                      'finished': False, '_last_log_index': 0}
            self.sub_tasks.append(record)
            self.info(f'Issued sub-task {task.task_id}: {task.name} - {task.description}')

        return task_ids

    # -- Waiting / tracking --------------------------------------------------

    def wait_for_tasks(self, task_ids: list[int], max_wait_seconds: float | None = None) -> dict:
        """
        Poll the TaskManager until every given sub-task has finished (or this
        task is cancelled / the timeout elapses).  Tracks each sub-task's
        state and progress on the parent, mirrors its warnings and errors
        into this task's log, and returns a summary dict with keys:
        total, worked, failed, warning, cancelled, missing, pending.
        """
        from process_routes import task_manager

        outstanding = {tid: self.get_sub_task(tid) for tid in task_ids}
        outstanding = {tid: rec for tid, rec in outstanding.items() if rec is not None}

        started = time.time()

        while outstanding:
            if self.is_cancelled:
                self._cancel_outstanding(outstanding)
                self.set_warning()
                self.info('Controller cancelled; outstanding sub-tasks were removed or cancelled')
                return self._summarize()

            if max_wait_seconds is not None and (time.time() - started) > max_wait_seconds:
                self.set_failure()
                self.error(f'Sub-tasks did not finish within {max_wait_seconds} seconds')
                self._cancel_outstanding(outstanding)
                return self._summarize()

            for tid in list(outstanding.keys()):
                task = task_manager.get_task_by_id(tid)
                record = outstanding[tid]

                if task is None:
                    record['state'] = 'missing'
                    record['finished'] = True
                    self.warn(f'Sub-task {tid} disappeared from the task manager')
                    del outstanding[tid]
                    continue

                record['progress'] = task.get_progress()

                if not task.is_finished:
                    record['state'] = 'running' if task.start_time is not None else 'queued'
                    continue

                if task.is_cancelled:
                    record['state'] = 'cancelled'
                elif task.is_failure:
                    record['state'] = 'failed'
                elif task.is_worked:
                    record['state'] = 'worked'
                elif task.is_warning:
                    record['state'] = 'warning'
                else:
                    record['state'] = 'finished'
                record['finished'] = True
                self._mirror_logs(record, task)
                self.info(f'Sub-task {tid} ({task.name}) finished: {record["state"]}')
                del outstanding[tid]

            total = len(self.sub_tasks)
            done = total - len(outstanding)
            if total:
                self.update_percent((done / total) * 100.0)

            time.sleep(self.poll_seconds)

        summary = self._summarize()
        self.info(f'Sub-task summary: {summary}')
        return summary

    def _summarize(self) -> dict:
        summary = {'total': len(self.sub_tasks), 'worked': 0, 'failed': 0, 'warning': 0,
                   'cancelled': 0, 'missing': 0, 'pending': 0}
        for record in self.sub_tasks:
            if not record['finished']:
                summary['pending'] += 1
                continue
            state = record['state']
            if state in ('worked', 'failed', 'warning', 'cancelled', 'missing'):
                summary[state] += 1
            else:
                summary['pending'] += 1
        return summary

    def _mirror_logs(self, record: dict, task: 'TaskWrapper'):
        """
        Copy the sub-task's warnings and errors into this task's log,
        prefixed with the sub-task id, so the parent log tells the story.
        """
        entries = task.log_entries
        for entry in entries[record['_last_log_index']:]:
            if entry.get('s', 20) >= TaskWrapper.WARNING:
                self.warn(f'[sub {record["task_id"]}] {entry.get("text", "")}')
        record['_last_log_index'] = len(entries)

    def _cancel_outstanding(self, outstanding: dict):
        from process_routes import task_manager

        for tid, record in outstanding.items():
            task = task_manager.get_task_by_id(tid)
            if task is None:
                record['state'] = 'missing'
                record['finished'] = True
                continue
            if task.is_finished:
                continue
            if task.start_time is None:
                # Still queued: remove it so it never runs
                task_manager.purge_task(tid)
                record['state'] = 'cancelled'
                record['finished'] = True
                self.info(f'Removed queued sub-task {tid} ({task.name})')
            else:
                task.cancel()
                record['state'] = 'cancelled'
                self.info(f'Cancelled running sub-task {tid} ({task.name})')
