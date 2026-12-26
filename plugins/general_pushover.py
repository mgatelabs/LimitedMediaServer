import time

import controller_utils
import pushover_utils
from app_properties import AppPropertyDefinition
from feature_flags import MANAGE_APP
from constants import PUSHOVER_SOUNDS, PUSHOVER_SOUND_PUSHOVER
from plugin_methods import plugin_select_arg, plugin_string_arg
from plugin_system import ActionPlugin
from thread_utils import TaskWrapper


class SendPushover(ActionPlugin):
    AI_QUICK_DESCRIPTION = 'Send a Pushover notification to the server administrator.'
    AI_LONG_DESCRIPTION = (
        'Each run sends one message with an optional title and sound to the administrator via Pushover. '
        'The server properties supply the application token and recipient key.')

    def get_sort(self):
        return {'id': 'send_pushover', 'sequence': 0}

    def add_args(self, parser):
        pass

    def use_args(self, args):
        pass

    def get_action_name(self):
        return 'Send Pushover Notification'

    def get_action_id(self):
        return 'action.send.pushover'

    def get_action_icon(self):
        return 'notifications'

    def get_category(self):
        return 'utility'

    def get_feature_flags(self):
        return MANAGE_APP

    def get_properties(self):
        return super().get_properties() + [
            AppPropertyDefinition(pushover_utils.APP_TOKEN, '',
                                  'Pushover application API token. Restart server if changed.'),
            AppPropertyDefinition(pushover_utils.USER_KEY, '',
                                  'Server administrator Pushover user key. Restart server if changed.'),
        ]

    def absorb_config(self, config):
        pushover_utils.configure_pushover(config)

    def is_ready(self):
        return pushover_utils.is_configured()

    def get_action_args(self):
        return [plugin_string_arg('Message', 'message'),
                plugin_string_arg('Title', 'title', 'Optional notification title.'),
                plugin_select_arg('Sound', 'sound', PUSHOVER_SOUND_PUSHOVER,
                                  [{'id': key, 'name': label} for key, label in PUSHOVER_SOUNDS.items()])]

    def process_action_args(self, args):
        error = pushover_utils.validate_notification(args.get('message'), args.get('title'), args.get('sound'))
        return [error] if error else None

    def create_task(self, db_session, args):
        return PushoverTask(args['message'], args.get('title'), args.get('sound'))


class PushoverTask(TaskWrapper):
    def __init__(self, message, title, sound=None):
        super().__init__('Pushover', 'Send Pushover notification')
        self.message = message
        self.title = title
        self.sound = sound

    def run(self, db_session):
        if not pushover_utils.send_pushover(self.message, self.title, self.sound):
            self.error('Pushover notification failed. Check server logs and Pushover settings.')
            self.set_failure()
            return False
        self.info('Pushover accepted the notification.')
        self.set_worked()
        return True


class NotifyQueueOver(controller_utils.ActionControllerPlugin):
    AI_QUICK_DESCRIPTION = 'Notify the administrator via Pushover when the server queue is empty.'
    AI_LONG_DESCRIPTION = (
        'Waits for queued and running jobs, including new work added while waiting. Sends one '
        'Queue Over notification even if some jobs failed. Stops without notifying if another '
        'controller or a full-capacity job is queued.')

    def get_sort(self):
        return {'id': 'send_pushover', 'sequence': 1}

    def add_args(self, parser):
        pass

    def use_args(self, args):
        pass

    def get_action_name(self):
        return 'Notify When Queue Is Empty'

    def get_action_id(self):
        return 'action.notify.queue.over'

    def get_action_icon(self):
        return 'notifications_active'

    def get_category(self):
        return 'utility'

    def get_feature_flags(self):
        return MANAGE_APP

    def is_ready(self):
        return pushover_utils.is_configured()

    def process_action_args(self, args):
        return None

    def create_task(self, db_session, args):
        return QueueOverTask('QueueOver', 'Notify when queue is empty')


class QueueOverTask(controller_utils.ControllerJob):
    def run(self, db_session):
        from process_routes import task_manager

        self.info('Waiting for the server queue to finish.')
        while not self.is_cancelled:
            queued, running = task_manager.get_active_tasks()
            for task in queued:
                if (isinstance(task, controller_utils.ControllerJob)
                        or task.get_locking_key() == self.get_locking_key()
                        or task.weight >= task_manager.max_capacity):
                    self.warn(f'Skipping notification so queued task {task.task_id} can run '
                              '(controller or full-capacity job).')
                    self.set_warning()
                    return False

            if not queued and running == [self]:
                break
            time.sleep(self.poll_seconds)

        if self.is_cancelled:
            return False
        if not pushover_utils.send_pushover('Queue Over', title='Media Server'):
            self.error('Queue completion notification failed. Check server logs and Pushover settings.')
            self.set_failure()
            return False
        self.info('Pushover accepted the queue completion notification.')
        self.set_worked()
        return True
