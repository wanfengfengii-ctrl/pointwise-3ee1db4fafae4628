from tests.fixtures import sample_show
from tests.support import FestivalCase


LOAN_FIELDS = {'loan_id': 'loan-S', 'from_show_id': 'A',
               'to_show_id': 'B', 'screen_id': 'S'}


def _registration(show_id, screens):
    registration, _ = sample_show(show_id, screens)
    for spec in registration['screens']:
        if spec['screen_id'] == 'S':
            spec.update(columns=6, max_lines=3)
    return registration


def _prepare(api, show_id, screens):
    registration, edits = sample_show(show_id, screens)
    for spec in registration['screens']:
        if spec['screen_id'] == 'S':
            spec.update(columns=6, max_lines=3)
    api.post('/shows', **registration, shared_screen_id='S')
    previews = [api.post('/preview', show_id=show_id, **edit) for edit in edits]
    edition = api.post('/freeze', show_id=show_id,
                       revision_id=previews[-1]['revision_id'])
    for screen_id in screens:
        api.post('/install', show_id=show_id, screen_id=screen_id,
                 edition_id=edition['edition_id'])
    return edition


class TestSharedRegistration(FestivalCase):
    def test_two_open_shows_share_screen(self):
        self.api.post('/shows', **_registration('A', ('S', 'L')), shared_screen_id='S')
        second = self.api.post('/shows', **_registration('B', ('S', 'R')), shared_screen_id='S')
        self.assertTrue(second['is_open'])
        self.assertTrue(self.api.get('/shows', show_id='A')['is_open'])
        self.assertEqual(self.api.get('/shows', show_id='B')['shared_screen_id'], 'S')

    def test_shared_screen_must_be_registered(self):
        self.error(400, 'invalid_shared_screen', 'POST', '/shows',
                   **_registration('A', ('S', 'L')), shared_screen_id='Z')

    def test_shared_specs_must_match(self):
        self.api.post('/shows', **_registration('A', ('S', 'L')), shared_screen_id='S')
        mismatch = _registration('B', ('S', 'R'))
        for spec in mismatch['screens']:
            if spec['screen_id'] == 'S':
                spec['columns'] = 5
        self.error(409, 'shared_screen_spec_mismatch', 'POST', '/shows',
                   **mismatch, shared_screen_id='S')

    def test_shared_boundary_limited_to_two(self):
        for show_id, dedicated in (('A', 'L'), ('B', 'R')):
            self.api.post('/shows', **_registration(show_id, ('S', dedicated)),
                          shared_screen_id='S')
        self.error(409, 'shared_screen_boundary', 'POST', '/shows',
                   **_registration('C', ('S', 'T')), shared_screen_id='S')

    def test_unregistered_show_keeps_exclusive_rule(self):
        self.api.post('/shows', **_registration('A', ('S', 'L')))
        self.error(409, 'screen_in_use', 'POST', '/shows',
                   **_registration('B', ('S', 'R')))

    def test_dedicated_screens_remain_exclusive(self):
        self.api.post('/shows', **_registration('A', ('S', 'L')), shared_screen_id='S')
        collision = _registration('B', ('S', 'L'))
        self.error(409, 'screen_in_use', 'POST', '/shows', **collision,
                   shared_screen_id='S')


class TestScreenLoans(FestivalCase):
    def _pair(self):
        _prepare(self.api, 'A', ('S', 'L'))
        _prepare(self.api, 'B', ('S', 'R'))

    def test_register_and_query_states(self):
        self._pair()
        self.assertEqual(self.api.post('/screen-loans', **LOAN_FIELDS),
                         {'loan_id': 'loan-S'})
        # Idempotent same-binding re-submission.
        self.assertEqual(self.api.post('/screen-loans', **LOAN_FIELDS),
                         {'loan_id': 'loan-S'})
        registered = self.api.get('/screen-loans', loan_id='loan-S')
        self.assertEqual(registered,
                         {'loan_id': 'loan-S', 'state': 'registered',
                          'current_show_id': 'A'})

    def test_loan_conflicts(self):
        self._pair()
        self.api.post('/screen-loans', **LOAN_FIELDS)
        changed = {**LOAN_FIELDS, 'to_show_id': 'A'}
        self.error(409, 'loan_conflict', 'POST', '/screen-loans', **changed)
        second = {**LOAN_FIELDS, 'loan_id': 'loan-S-other'}
        self.error(409, 'loan_conflict', 'POST', '/screen-loans', **second)
        # A single one-way handoff per shared screen: reverse direction is refused.
        reverse = {**LOAN_FIELDS, 'loan_id': 'loan-reverse',
                   'from_show_id': 'B', 'to_show_id': 'A'}
        self.error(409, 'loan_conflict', 'POST', '/screen-loans', **reverse)
        self.error(404, 'unknown_loan', 'GET', '/screen-loans', loan_id='missing')

    def test_transfer_requires_both_installations(self):
        registration, edits = sample_show('A', ('S', 'L'))
        self.api.post('/shows', **registration, shared_screen_id='S')
        previews = [self.api.post('/preview', show_id='A', **edit) for edit in edits]
        edition = self.api.post('/freeze', show_id='A',
                                revision_id=previews[-1]['revision_id'])
        self.api.post('/install', show_id='A', screen_id='S',
                      edition_id=edition['edition_id'])
        self.api.post('/install', show_id='A', screen_id='L',
                      edition_id=edition['edition_id'])
        registration_b, _ = sample_show('B', ('S', 'R'))
        self.api.post('/shows', **registration_b, shared_screen_id='S')
        self.api.post('/screen-loans', **LOAN_FIELDS)
        self.error(409, 'loan_not_ready', 'POST', '/screen-loans/transfer',
                   loan_id='loan-S')
        self.assertEqual(self.api.get('/screen-loans', loan_id='loan-S')['state'],
                         'registered')

    def test_old_form_switch_blocked_for_controlled_screen(self):
        self._pair()
        edition_a = self.api.get('/shows', show_id='A')
        picture = self.sql(
            "SELECT picture_id FROM frozen_frames WHERE show_id = 'A' AND screen_id = 'S'"
        )[0][0]
        self.error(409, 'grant_required', 'POST', '/switch', screen_id='S',
                   picture_id=picture, operation_id='legacy-new-switch')
        # Dedicated screens keep using the ordinary switch endpoint.
        dedicated = self.sql(
            "SELECT picture_id FROM frozen_frames WHERE show_id = 'A' AND screen_id = 'L'"
        )[0][0]
        receipt = self.api.post('/switch', screen_id='L', picture_id=dedicated,
                                operation_id='dedicated-ok')
        self.assertEqual(receipt['screen_id'], 'L')

    def test_unknown_targets_are_404(self):
        self.error(404, 'unknown_loan', 'POST', '/screen-loans/transfer',
                   loan_id='never-registered')
        self.error(400, 'invalid_request', 'GET', '/screen-loans', loan_id='  ')
