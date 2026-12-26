from unittest import TestCase, mock

import requests

import pushover_utils as pushover
from key_lock_manager import KeyLockManager
from plugins.general_pushover import NotifyQueueOver, SendPushover
from thread_utils import TaskManager, TaskWrapper


class SampleJob(TaskWrapper):
    def run(self, db_session):
        return True


class TestPushover(TestCase):
    def setUp(self):
        self.plugin = SendPushover()
        credentials = mock.patch.object(pushover, '_credentials', ('', ''))
        credentials.start()
        self.addCleanup(credentials.stop)
        post = mock.patch('pushover_utils.requests.post')
        self.post = post.start()
        self.addCleanup(post.stop)
        self.plugin.absorb_config({pushover.APP_TOKEN: 'token', pushover.USER_KEY: 'admin'})

    def test_configuration(self):
        self.assertEqual({p.id for p in self.plugin.get_properties()},
                         {'PLUGIN.PUSHOVER.APP_TOKEN', 'PLUGIN.PUSHOVER.USER_KEY',
                          'PLUGIN.DEFAULT.action.send.pushover_sound'})
        self.assertTrue(self.plugin.is_ready())
        self.plugin.absorb_config({pushover.USER_KEY: 'admin'})
        self.assertFalse(self.plugin.is_ready())
        self.assertFalse(pushover.send_pushover('Hello'))
        self.post.assert_not_called()

    def start_notice(self):
        queue = TaskManager(KeyLockManager())
        manager = mock.patch('process_routes.task_manager', queue)
        manager.start()
        self.addCleanup(manager.stop)
        clock = mock.patch('plugins.general_pushover.time')
        timer = clock.start()
        self.addCleanup(clock.stop)
        notice = NotifyQueueOver().create_task(None, {})
        queue.add_task(notice)
        self.assertIs(queue.get_task_queue(), notice)
        self.assertEqual(queue.get_weight(), 1)
        return queue, notice, timer.sleep

    def test_queue_notification_waits_for_late_work(self):
        queue, notice, sleep = self.start_notice()
        first = SampleJob('first', 'first')
        queue.add_task(first)
        self.assertIs(queue.get_task_queue(), first)
        last = SampleJob('last', 'last')

        def advance(seconds):
            self.post.assert_not_called()
            self.assertEqual(seconds, notice.poll_seconds)
            if sleep.call_count == 1:
                queue.add_task(last)
                queue.task_done_queue(first, None)
            elif sleep.call_count == 2:
                self.assertIs(queue.get_task_queue(), last)
            elif sleep.call_count == 3:
                queue.task_done_queue(last, None)
            else:
                self.fail('Controller kept waiting after queue drained')

        sleep.side_effect = advance
        self.post.return_value.status_code = 200
        self.post.return_value.json.return_value = {'status': 1}
        self.assertTrue(notice.run(None))
        self.assertEqual(sleep.call_count, 3)
        self.post.assert_called_once()
        self.assertEqual(self.post.call_args.kwargs['data']['message'], 'Queue Over')

    def test_queued_controller_releases_waiter(self):
        queue, notice, sleep = self.start_notice()
        other = NotifyQueueOver().create_task(None, {})
        for i in range(400):
            queue.add_task(SampleJob('pending', str(i), priority=9))

        def add_controller(seconds):
            self.assertEqual(sleep.call_count, 1)
            queue.add_task(other)

        sleep.side_effect = add_controller
        self.assertFalse(notice.run(None))
        self.assertTrue(notice.is_warning)
        self.post.assert_not_called()
        queue.task_done_queue(notice, None)
        self.assertIs(queue.get_task_queue(), other)

    def test_full_capacity_job_releases_waiter(self):
        queue, notice, sleep = self.start_notice()
        heavy = SampleJob('heavy', 'heavy', weight=100)
        queue.add_task(heavy)
        self.assertFalse(notice.run(None))
        sleep.assert_not_called()
        self.post.assert_not_called()
        queue.task_done_queue(notice, None)
        self.assertIs(queue.get_task_queue(), heavy)

    def test_cancel_while_waiting(self):
        queue, notice, sleep = self.start_notice()
        queue.add_task(SampleJob('pending', 'pending'))
        sleep.side_effect = lambda seconds: notice.cancel()
        self.assertFalse(notice.run(None))
        self.post.assert_not_called()

    def test_sound_dropdown(self):
        sound = next(arg for arg in self.plugin.to_json()['args'] if arg['id'] == 'sound')
        self.assertEqual(sound['type'], 'select')
        self.assertEqual(sound['default'], 'pushover')
        self.assertEqual(len({item['id'] for item in sound['values']}), 23)
        self.post.return_value.status_code = 200
        self.post.return_value.json.return_value = {'status': 1}
        for item in sound['values']:
            args = {'message': 'Done', 'sound': item['id']}
            self.assertIsNone(self.plugin.process_action_args(args))
            self.assertTrue(self.plugin.create_task(None, args).run(None))
            self.assertEqual(self.post.call_args.kwargs['data']['sound'], item['id'])

    def test_unknown_sound(self):
        self.assertTrue(self.plugin.process_action_args({'message': 'Hello', 'sound': 'invalid'}))
        self.assertFalse(pushover.send_pushover('Hello', sound='invalid'))
        self.post.assert_not_called()

    def test_blank_message(self):
        self.assertTrue(self.plugin.process_action_args({}))
        self.assertTrue(self.plugin.process_action_args({'message': '  '}))
        self.assertFalse(pushover.send_pushover(' '))
        self.post.assert_not_called()

    def test_action(self):
        self.post.return_value.status_code = 200
        self.post.return_value.json.return_value = {'status': 1}
        args = {'message': 'Done', 'title': 'Sync'}
        self.assertIsNone(self.plugin.process_action_args(args))
        task = self.plugin.create_task(None, args)
        self.assertTrue(task.run(None))
        self.assertTrue(task.is_worked)
        self.post.assert_called_once_with(pushover.PUSHOVER_URL, timeout=10, allow_redirects=False,
                                          data=dict(args, token='token', user='admin'))

    def test_rejection(self):
        self.post.return_value.status_code = 200
        self.post.return_value.json.return_value = {'status': 0}
        task = self.plugin.create_task(None, {'message': 'Hello'})
        self.assertFalse(task.run(None))
        self.assertTrue(task.is_failure)
        self.assertNotIn('title', self.post.call_args.kwargs['data'])

    def test_request_failures(self):
        self.post.return_value.status_code = 429
        self.assertFalse(pushover.send_pushover('Hello'))
        self.post.side_effect = requests.Timeout()
        self.assertFalse(pushover.send_pushover('Hello'))
