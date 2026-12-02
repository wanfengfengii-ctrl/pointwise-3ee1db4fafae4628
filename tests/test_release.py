from program.http import initialize_service
from tests.fixtures import cell_rows, live_show, picture_ids, prepare
from tests.support import FestivalCase


class TestRelease(FestivalCase):
    def _sign(self, show, trial_id):
        started = show.open(self.api, trial_id)
        self.assertEqual(started['status'], 'in_progress')
        ended = self.api.post('/trials/close', trial_id=trial_id)
        self.assertEqual(ended['status'], 'passed')
        return ended

    def test_reopen_keeps_original(self):
        show = live_show(self.api)
        ended = self._sign(show, 'original')
        certificate_id = ended['certificate_id']
        before = self.api.get('/trials', trial_id='original')
        show.switch(self.api, 0, 'film', 'later-left')
        self.api.post('/shows/close', show_id=show.show_id)
        self.restart()
        self.assertFalse(self.api.get('/shows', show_id=show.show_id)['is_open'])
        self.assertEqual(self.api.get('/trials', trial_id='original'), before)
        self.assertEqual(self.api.post('/trials/close', trial_id='original'), ended)
        given = self.api.post('/handout', show_id=show.show_id, certificate_id=certificate_id)
        self.assertEqual(given['pictures'], before['certificate']['pictures'])
        self.assertEqual([cell_rows(frame['layout']) for frame in given['pictures']], [[5, 0], [3, 2, 0]])
        self.assertEqual(self.count('handouts'), 1)

    def test_old_trial_after_second_certificate(self):
        show = live_show(self.api)
        first = self._sign(show, 'first')
        original = self.api.get('/trials', trial_id='first')
        edit = self.api.post('/preview', show_id=show.show_id, segment_id='intro', zh='新', en='New')
        revised = self.api.post('/freeze', show_id=show.show_id, revision_id=edit['revision_id'])
        for screen_id in show.screens:
            result = self.api.post('/install', show_id=show.show_id, screen_id=screen_id,
                                   edition_id=revised['edition_id'])
            self.api.post('/switch', screen_id=screen_id, picture_id=result['picture_ids'][0],
                          operation_id=f'new-{screen_id}')
        second = self._sign(show, 'second')
        self.assertNotEqual(first['certificate_id'], second['certificate_id'])
        self.restart()
        recalled = self.api.get('/trials', trial_id='first')
        self.assertEqual(recalled, original)
        later = self.api.get('/trials', trial_id='second')
        self.assertEqual(later['certificate_id'], second['certificate_id'])
        handed = self.api.post('/handout', show_id=show.show_id, certificate_id=first['certificate_id'])
        self.assertEqual(handed['pictures'], recalled['certificate']['pictures'])
        self.assertNotEqual(picture_ids(handed['pictures']), picture_ids(later['certificate']['pictures']))
        self.assertEqual(handed['pictures'][0]['layout']['slots'][0]['lines'][0]['text'], '甲A乙')
        self.assertEqual(later['certificate']['pictures'][0]['layout']['slots'][0]['lines'][0]['text'], '新')

    def test_unknown_trial(self):
        self.error(404, 'unknown_trial', 'GET', '/trials', trial_id='missing')
        self.error(404, 'unknown_trial', 'POST', '/trials/close', trial_id='missing')
        self.assertEqual(self.count('trial_readings'), 0)
        self.assertEqual(self.count('certificates'), 0)

    def test_init_idempotent(self):
        show = live_show(self.api)
        revised = self.api.post('/preview', show_id=show.show_id, segment_id='intro', zh='留稿', en='Keep')
        ended = self._sign(show, 'before-init')
        recorded = self.api.get('/trials', trial_id='before-init')
        receipt = self.api.get('/receipts', operation_id=f'{show.show_id}-first-right')
        self.services.close()
        initialize_service(self.db_path)
        initialize_service(self.db_path)
        self.restart()
        self.assertEqual(self.api.get('/drafts', revision_id=revised['revision_id'])['entries']['intro'],
                         {'zh': '留稿', 'en': 'Keep'})
        next_edit = self.api.post('/preview', show_id=show.show_id, segment_id='film', zh='', en='OK')
        inherited = self.api.get('/drafts', revision_id=next_edit['revision_id'])
        self.assertEqual(inherited['entries']['intro'], {'zh': '留稿', 'en': 'Keep'})
        self.assertEqual(self.api.get('/editions', edition_id=show.edition['edition_id']), show.edition)
        self.assertEqual(self.api.get('/trials', trial_id='before-init'), recorded)
        self.assertEqual(self.api.get('/certificates', certificate_id=ended['certificate_id']), recorded['certificate'])
        self.assertEqual(self.api.get('/receipts', operation_id=receipt['operation_id']), receipt)
        self.assertTrue(self.api.get('/shows', show_id=show.show_id)['is_open'])

    def test_wrong_show_handout(self):
        show = live_show(self.api)
        other = prepare(self.api, 'other', ('side-a', 'side-b'))
        certificate = self._sign(show, 'signed')['certificate_id']
        self.error(409, 'wrong_show', 'POST', '/handout', show_id=other.show_id, certificate_id=certificate)
        self.assertEqual(self.count('handouts'), 0)
        given = self.api.post('/handout', show_id=show.show_id, certificate_id=certificate)
        self.assertEqual(given['certificate_id'], certificate)
        rows = self.sql('SELECT show_id, certificate_id FROM handouts')
        self.assertEqual([tuple(row) for row in rows], [(show.show_id, certificate)])

    def test_rejection_without_handout(self):
        show = live_show(self.api)
        certificate = self._sign(show, 'signed')['certificate_id']
        self.api.post('/handout', show_id=show.show_id, certificate_id=certificate)
        self.error(404, 'unknown_certificate', 'POST', '/handout', show_id=show.show_id, certificate_id=certificate + 50)
        self.error(404, 'unknown_show', 'POST', '/handout', show_id='missing', certificate_id=certificate)
        self.assertEqual(self.count('handouts'), 1)
