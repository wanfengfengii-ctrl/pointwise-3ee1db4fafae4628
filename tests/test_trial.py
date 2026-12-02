from concurrent.futures import ThreadPoolExecutor
from threading import Event

from tests.fixtures import live_show, picture_ids, prepare
from tests.support import FestivalCase


class ReadGate:
    def __init__(self, phase, trial_id):
        self.target = (phase, trial_id)
        self.entered = Event()
        self.released = Event()

    def __call__(self, phase, trial_id):
        if (phase, trial_id) == self.target:
            self.entered.set()
            if not self.released.wait(8):
                raise RuntimeError('timed out waiting for test switches')


class TestTrial(FestivalCase):
    def _close(self, trial_id):
        return self.api.post('/trials/close', trial_id=trial_id)

    def _live_ids(self, show):
        return tuple(show.current(self.api, index)['picture']['picture_id'] for index in (0, 1))

    def _interleave(self, phase, request):
        gate = ReadGate(phase, 'interleaved')
        self.restart(observation_hook=gate)
        show = live_show(self.api)
        timeline = [self._live_ids(show)]
        if phase == 'close':
            show.open(self.api, 'interleaved')
        with ThreadPoolExecutor(max_workers=1) as pool:
            result = pool.submit(request, show)
            try:
                self.assertTrue(gate.entered.wait(5), 'request did not reach the first screen read')
                show.switch(self.api, 0, 'film', 'interleave-left')
                timeline.append(self._live_ids(show))
                show.switch(self.api, 1, 'film', 'interleave-right')
                timeline.append(self._live_ids(show))
            finally:
                gate.released.set()
            response = result.result(timeout=10)
        a, x = timeline[0]
        b, y = timeline[-1]
        self.assertEqual(timeline, [(a, x), (b, x), (b, y)])
        self.assertNotEqual(a, b)
        self.assertNotEqual(x, y)
        return show, timeline, response

    def _block_receipt(self):
        self.sql('''
            CREATE TRIGGER block_receipt BEFORE INSERT ON switch_receipts
            WHEN NEW.operation_id = 'failed-switch'
            BEGIN SELECT RAISE(ABORT, 'receipt rejected by fixture'); END
        ''')

    def _attempt_blocked_switch(self, show):
        self.error(503, 'storage_error', 'POST', '/switch', screen_id=show.screens[1],
                   picture_id=show.picture(1, 'film'), operation_id='failed-switch')

    def test_stable_trial(self):
        show = live_show(self.api)
        self.error(409, 'wrong_screen_pair', 'POST', '/trials/open', trial_id='stable',
                   show_id=show.show_id, screen_ids=list(reversed(show.screens)))
        started = show.open(self.api, 'stable')
        self.assertEqual(picture_ids(started['pictures']), list(self._live_ids(show)))
        before = self.count('switch_receipts')
        receipt = show.switch(self.api, 1, 'intro', f'{show.show_id}-first-right')
        self.assertEqual(receipt, self.api.get('/receipts', operation_id=receipt['operation_id']))
        self.assertEqual(self.count('switch_receipts'), before)
        show.switch(self.api, 1, 'intro', 'new-op-same-picture')
        ended = self._close('stable')
        self.assertEqual(ended['status'], 'passed')
        self.assertEqual(ended['pictures'], ended['end_pictures'])
        self.assertEqual(self.api.get('/certificates', certificate_id=ended['certificate_id'])['trial_id'], 'stable')
        self.assertEqual(self.count('certificates'), 1)

    def test_replay_after_later_switch(self):
        show = live_show(self.api)
        initial_id = f'{show.show_id}-first-right'
        original = self.api.get('/receipts', operation_id=initial_id)
        show.switch(self.api, 1, 'film', 'later')
        started = show.open(self.api, 'after-later')
        self.assertEqual(show.switch(self.api, 1, 'intro', initial_id), original)
        self.assertEqual(show.current(self.api, 1)['picture']['picture_id'], show.picture(1, 'film'))
        self.assertEqual(show.open(self.api, 'after-later'), started)
        self.assertEqual(self._close('after-later')['status'], 'passed')

    def test_operation_conflict(self):
        show = live_show(self.api)
        start = show.open(self.api, 'conflict')
        original_id = f'{show.show_id}-first-right'
        self.error(409, 'operation_conflict', 'POST', '/switch', screen_id=show.screens[1],
                   picture_id=show.picture(1, 'film'), operation_id=original_id)
        self.assertEqual(list(self._live_ids(show)), picture_ids(start['pictures']))
        self.assertEqual(self.count('switch_receipts'), 2)
        self.assertEqual(self._close('conflict')['status'], 'passed')

    def test_switch_failure(self):
        show = live_show(self.api)
        start = show.open(self.api, 'failed-change')
        self._block_receipt()
        self._attempt_blocked_switch(show)
        self.assertEqual(list(self._live_ids(show)), picture_ids(start['pictures']))
        self.assertEqual(self._close('failed-change')['status'], 'passed')

    def test_no_receipt_on_failure(self):
        show = live_show(self.api)
        current = show.current(self.api, 1)
        self._block_receipt()
        self._attempt_blocked_switch(show)
        self.error(404, 'unknown_operation', 'GET', '/receipts', operation_id='failed-switch')
        self.assertEqual(self.count('switch_receipts'), 2)
        self.assertEqual(show.current(self.api, 1), current)
        self.sql('DROP TRIGGER block_receipt')
        receipt = show.switch(self.api, 1, 'film', 'failed-switch')
        self.assertEqual(self.api.get('/receipts', operation_id='failed-switch'), receipt)
        self.assertEqual(show.current(self.api, 1)['picture']['picture_id'], show.picture(1, 'film'))

    def test_return_to_same_picture(self):
        show = live_show(self.api)
        started = show.open(self.api, 'return')
        a, x = picture_ids(started['pictures'])
        self.assertEqual((a, x), self._live_ids(show))
        show.switch(self.api, 1, 'film', 'x-to-y')
        self.assertEqual(self._live_ids(show), (a, show.picture(1, 'film')))
        self.assertNotEqual(show.picture(1, 'film'), x)
        show.switch(self.api, 1, 'intro', 'y-to-x')
        self.assertEqual(self._live_ids(show), (a, x))
        ended = self._close('return')
        self.assertNotEqual(ended['status'], 'passed', 'TRIAL_FALSE_PASS')
        self.assertEqual(ended['status'], 'invalidated')
        self.assertEqual(ended['end_pictures'], started['pictures'])
        self.assertNotIn('certificate_id', ended)
        self.assertEqual(self.count('certificates'), 0)
        self.assertEqual(self._close('return'), ended)
        show.open(self.api, 'fresh-stable')
        self.assertEqual(self._close('fresh-stable')['status'], 'passed')

    def test_interleaved_open(self):
        show, timeline, response = self._interleave('open', lambda show: show.open(self.api, 'interleaved'))
        self.assertNotIn('certificate_id', response)
        if response['status'] == 'pending':
            self.assertEqual(response['phase'], 'open')
            self.assertNotIn('pictures', response)
            resumed = show.open(self.api, 'interleaved')
            self.assertEqual(tuple(picture_ids(resumed['pictures'])), timeline[-1])
        else:
            self.assertEqual(response['status'], 'in_progress')
            self.assertIn(tuple(picture_ids(response['pictures'])), timeline)
            self.assertEqual(show.open(self.api, 'interleaved'), response)

    def test_unproven_open_resume(self):
        show = prepare(self.api)
        show.mount(self.api)
        show.switch(self.api, 0, 'intro', 'only-left')
        started = show.open(self.api, 'wait-opening')
        self.assertEqual((started['status'], started['phase']), ('pending', 'open'))
        self.assertNotIn('pictures', started)
        self.assertNotIn('certificate_id', started)
        self.assertEqual(self._close('wait-opening'), started)
        self.error(409, 'trial_conflict', 'POST', '/trials/open', trial_id='wait-opening',
                   show_id=show.show_id, screen_ids=list(reversed(show.screens)))
        self.restart()
        show.switch(self.api, 1, 'intro', 'now-right')
        resumed = show.open(self.api, 'wait-opening')
        self.assertEqual(resumed['status'], 'in_progress')
        self.assertEqual(picture_ids(resumed['pictures']), list(self._live_ids(show)))
        self.assertEqual(self._close('wait-opening')['status'], 'passed')

    def test_interleaved_close(self):
        _, timeline, ended = self._interleave('close', lambda show: self._close('interleaved'))
        self.assertEqual(tuple(picture_ids(ended['pictures'])), timeline[0])
        if ended['status'] == 'pending':
            self.assertEqual(ended['phase'], 'close')
            self.assertNotIn('certificate_id', ended)
            self.assertNotIn('end_pictures', ended)
            ended = self._close('interleaved')
            self.assertEqual(ended['status'], 'invalidated')
            self.assertEqual(tuple(picture_ids(ended['end_pictures'])), timeline[-1])
        else:
            sampled = tuple(picture_ids(ended['end_pictures']))
            self.assertIn(sampled, timeline)
            expected = 'passed' if sampled == timeline[0] else 'invalidated'
            self.assertEqual(ended['status'], expected)
        self.assertEqual('certificate_id' in ended, ended['status'] == 'passed')

    def test_unproven_close_resume(self):
        show = live_show(self.api)
        started = show.open(self.api, 'wait-closing')
        edit = self.api.post('/preview', show_id=show.show_id, segment_id='intro', zh='改', en='Edit')
        revised = self.api.post('/freeze', show_id=show.show_id, revision_id=edit['revision_id'])
        self.api.post('/install', show_id=show.show_id, screen_id=show.screens[1], edition_id=revised['edition_id'])
        pending = self._close('wait-closing')
        self.assertEqual((pending['status'], pending['phase']), ('pending', 'close'))
        self.assertEqual(pending['pictures'], started['pictures'])
        self.assertNotIn('certificate_id', pending)
        self.assertEqual(self.count('certificates'), 0)
        self.restart()
        self.assertEqual(self.api.get('/trials', trial_id='wait-closing'), pending)
        show.mount(self.api)
        show.switch(self.api, 1, 'intro', 'restore-display')
        ended = self._close('wait-closing')
        self.assertEqual(ended['status'], 'invalidated')
        self.assertEqual(ended['end_pictures'], started['pictures'])
        self.assertNotIn('certificate_id', ended)

    def test_reclose_same_certificate(self):
        show = live_show(self.api)
        show.open(self.api, 'reclose')
        with ThreadPoolExecutor(max_workers=2) as pool:
            one, two = pool.map(self._close, ('reclose', 'reclose'))
        self.assertEqual(one['status'], 'passed')
        self.assertEqual(two, one)
        show.switch(self.api, 1, 'film', 'after-close')
        self.assertEqual(self._close('reclose'), one)
        self.assertEqual(show.open(self.api, 'reclose'), one)
        self.assertEqual(self.count('certificates'), 1)

    def test_certificate_and_decision_roll_back_together(self):
        show = live_show(self.api)
        started = show.open(self.api, 'rollback-certificate')
        self.sql('''
            CREATE TRIGGER block_decision BEFORE UPDATE ON trial_readings
            WHEN NEW.status = 'passed'
            BEGIN SELECT RAISE(ABORT, 'decision rejected by fixture'); END
        ''')
        self.error(503, 'storage_error', 'POST', '/trials/close', trial_id='rollback-certificate')
        self.assertEqual(self.api.get('/trials', trial_id='rollback-certificate'), started)
        self.assertEqual(self.count('certificates'), 0)
        self.sql('DROP TRIGGER block_decision')
        self.assertEqual(self._close('rollback-certificate')['status'], 'passed')
        self.assertEqual(self.count('certificates'), 1)
