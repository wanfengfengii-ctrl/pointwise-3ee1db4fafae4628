from tests.fixtures import cell_rows, prepare, sample_show
from tests.support import FestivalCase


class TestProof(FestivalCase):
    def test_show_registration(self):
        registration, _ = sample_show()
        bad_pair = [dict(spec) for spec in registration['screens']]
        bad_pair[1]['screen_id'] = bad_pair[0]['screen_id']
        self.error(400, 'invalid_screen_pair', 'POST', '/shows', **{**registration, 'screens': bad_pair})
        bad_pair[1].update(screen_id='right', columns=True)
        self.error(400, 'invalid_request', 'POST', '/shows', **{**registration, 'screens': bad_pair})
        self.error(400, 'invalid_segments', 'POST', '/shows', **{**registration, 'segments': ['intro', 'intro']})
        for table in ('shows', 'program_segments', 'screen_specs'):
            self.assertEqual(self.count(table), 0)
        created = self.api.post('/shows', **registration)
        self.assertEqual(created['segments'], ['intro', 'film'])
        self.assertEqual(created['screens'], registration['screens'])
        self.assertTrue(created['is_open'])
        conflict = {**registration, 'show_id': 'other'}
        self.error(409, 'screen_in_use', 'POST', '/shows', **conflict)
        self.assertEqual(self.count('shows'), 1)
        self.assertEqual(self.count('program_segments'), 2)
        self.assertEqual(self.count('screen_specs'), 2)

    def test_freeze_layout(self):
        show = prepare(self.api)
        preview = show.first_preview['layouts']
        self.assertEqual([cell_rows(layout) for layout in preview], [[5, 0], [3, 2, 0]])
        self.assertEqual(preview[0]['slots'][0]['lines'], [{'text': '甲A乙', 'cells': 5}])
        self.assertEqual(preview[1]['slots'][0]['lines'], [{'text': '甲A', 'cells': 3}, {'text': '乙', 'cells': 2}])
        self.assertEqual(preview[1]['slots'][1]['lines'], [{'text': '', 'cells': 0}])
        frames = show.edition['frames']
        self.assertEqual([(f['segment_id'], f['screen_id']) for f in frames],
                         [('intro', 'left'), ('intro', 'right'), ('film', 'left'), ('film', 'right')])
        self.assertEqual([frame['layout'] for frame in frames[:2]], preview)
        show.mount(self.api)
        show.switch(self.api, 1, 'intro', 'narrow-preview')
        self.assertEqual(show.current(self.api, 1)['picture']['layout'], preview[1])

    def test_mixed_cell_width(self):
        registration, _ = sample_show()
        self.api.post('/shows', **registration)
        result = self.api.post('/preview', show_id=registration['show_id'], segment_id='intro',
                               zh='A\u0301甲\r\n\tB', en='')
        for layout in result['layouts']:
            self.assertEqual(layout['slots'][0]['lines'], [{'text': 'A\u0301甲', 'cells': 3}, {'text': ' B', 'cells': 2}])
            self.assertEqual(cell_rows(layout), [3, 2, 0])
            self.assertFalse(layout['overflow'])

    def test_draft_revision_isolation(self):
        show = prepare(self.api)
        edited = self.api.post('/preview', show_id=show.show_id, segment_id='intro', zh='新', en='New')
        old = self.api.get('/drafts', revision_id=show.last_preview['revision_id'])
        new = self.api.get('/drafts', revision_id=edited['revision_id'])
        first = self.api.get('/drafts', revision_id=show.first_preview['revision_id'])
        self.assertEqual(set(first['entries']), {'intro'})
        self.assertEqual(old['entries']['intro'], {'zh': '甲A乙', 'en': ''})
        self.assertEqual(new['entries']['film'], old['entries']['film'])
        self.assertEqual(new['entries']['intro'], {'zh': '新', 'en': 'New'})
        new_edition = self.api.post('/freeze', show_id=show.show_id, revision_id=edited['revision_id'])
        self.assertNotEqual(show.edition['edition_id'], new_edition['edition_id'])
        self.assertEqual(self.api.get('/editions', edition_id=show.edition['edition_id']), show.edition)
        before = self.count('draft_revisions')
        self.error(404, 'unknown_segment', 'POST', '/preview', show_id=show.show_id,
                   segment_id='missing', zh='', en='')
        self.error(400, 'invalid_subtitle', 'POST', '/preview', show_id=show.show_id,
                   segment_id='intro', zh=None, en='')
        self.assertEqual(self.count('draft_revisions'), before)

    def test_overflow_rejects_freeze(self):
        registration, _ = sample_show()
        self.api.post('/shows', **registration)
        show_id = registration['show_id']
        revised = self.api.post('/preview', show_id=show_id, segment_id='intro', zh='甲A乙字B', en='')
        self.assertEqual([cell_rows(layout) for layout in revised['layouts']], [[5, 3, 0], [3, 4, 1, 0]])
        self.assertEqual([layout['overflow'] for layout in revised['layouts']], [False, True])
        self.error(422, 'layout_overflow', 'POST', '/freeze', show_id=show_id, revision_id=revised['revision_id'])
        self.error(404, 'unknown_revision', 'POST', '/freeze', show_id=show_id, revision_id=999)
        self.assertEqual(self.count('editions'), 0)
        self.assertEqual(self.count('frozen_frames'), 0)
        self.assertEqual(self.api.get('/drafts', revision_id=revised['revision_id'])['entries']['intro']['zh'], '甲A乙字B')

    def test_single_screen_overflow(self):
        show = prepare(self.api)
        bad = self.api.post('/preview', show_id=show.show_id, segment_id='film', zh='ABCDEFGHI', en='')
        left, right = bad['layouts']
        self.assertEqual((left['line_count'], right['line_count']), (3, 4))
        self.assertFalse(left['overflow'])
        self.assertTrue(right['vertical_overflow'])
        self.assertFalse(right['horizontal_overflow'])
        self.error(422, 'layout_overflow', 'POST', '/freeze', show_id=show.show_id, revision_id=bad['revision_id'])
        self.error(409, 'wrong_show', 'POST', '/freeze', show_id='other', revision_id=show.last_preview['revision_id'])
        self.assertEqual(self.count('editions'), 1)
        self.assertEqual(self.count('frozen_frames'), 4)

    def test_single_unit_too_wide(self):
        registration, _ = sample_show()
        registration['screens'][1]['columns'] = 1
        self.api.post('/shows', **registration)
        revised = self.api.post('/preview', show_id=registration['show_id'], segment_id='intro', zh='甲', en='')
        narrow = revised['layouts'][1]
        self.assertTrue(narrow['horizontal_overflow'])
        self.assertFalse(narrow['vertical_overflow'])
        self.assertEqual(cell_rows(narrow), [2, 0])
        self.error(422, 'layout_overflow', 'POST', '/freeze', show_id=registration['show_id'],
                   revision_id=revised['revision_id'])
