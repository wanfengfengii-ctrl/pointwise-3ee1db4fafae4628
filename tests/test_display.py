from tests.fixtures import live_show, prepare
from tests.support import FestivalCase


class TestDisplay(FestivalCase):
    def test_wrong_show_install(self):
        active = live_show(self.api)
        other = prepare(self.api, 'other', ('other-left', 'other-right'))
        original = active.current(self.api, 0)
        self.error(409, 'wrong_show', 'POST', '/install', show_id=active.show_id,
                   screen_id=active.screens[0], edition_id=other.edition['edition_id'])
        self.assertEqual(active.current(self.api, 0), original)
        active.switch(self.api, 0, 'film', 'valid-after-rejection')
        self.assertEqual(active.current(self.api, 0)['picture']['picture_id'], active.picture(0, 'film'))

    def test_reused_screen_wrong_show(self):
        previous = live_show(self.api)
        closed = self.api.post('/shows/close', show_id=previous.show_id)
        self.assertFalse(closed['is_open'])
        self.assertEqual(self.api.post('/shows/close', show_id=previous.show_id), closed)
        self.error(404, 'unknown_show', 'POST', '/shows/close', show_id='missing')
        self.error(409, 'screen_inactive', 'POST', '/switch', screen_id=previous.screens[0],
                   picture_id=previous.picture(0, 'film'), operation_id='after-close')
        current = live_show(self.api, 'second-evening', previous.screens)
        self.error(409, 'screen_in_use', 'POST', '/shows/open', show_id=previous.show_id)
        original = current.current(self.api, 1)
        self.error(409, 'wrong_show', 'POST', '/install', show_id=current.show_id,
                   screen_id=current.screens[1], edition_id=previous.edition['edition_id'])
        self.assertEqual(current.current(self.api, 1), original)
        current.switch(self.api, 1, 'film', 'second-show-film')
        self.assertEqual(current.current(self.api, 1)['picture']['show_id'], current.show_id)
        self.api.post('/shows/close', show_id=current.show_id)
        self.assertTrue(self.api.post('/shows/open', show_id=previous.show_id)['is_open'])
        self.assertIsNone(previous.current(self.api, 1)['picture'])
        self.assertEqual(previous.current(self.api, 1)['edition_id'], previous.edition['edition_id'])

    def test_install_replacement(self):
        show = prepare(self.api)
        self.assertIsNone(show.current(self.api, 0)['edition_id'])
        show.mount(self.api)
        self.assertIsNone(show.current(self.api, 0)['picture'])
        show.switch(self.api, 0, 'intro', 'old-picture')
        original = show.current(self.api, 0)
        show.mount(self.api)
        self.assertEqual(show.current(self.api, 0), original)
        revision = self.api.post('/preview', show_id=show.show_id, segment_id='intro', zh='新', en='New')
        edition = self.api.post('/freeze', show_id=show.show_id, revision_id=revision['revision_id'])
        changed = self.api.post('/install', show_id=show.show_id, screen_id=show.screens[0],
                                edition_id=edition['edition_id'])
        current = show.current(self.api, 0)
        self.assertEqual(current['edition_id'], edition['edition_id'])
        self.assertIsNone(current['picture'])
        self.error(409, 'picture_not_installed', 'POST', '/switch', screen_id=show.screens[0],
                   picture_id=show.picture(0, 'intro'), operation_id='wrong-picture')
        first = changed['picture_ids'][0]
        self.api.post('/switch', screen_id=show.screens[0], picture_id=first, operation_id='new-picture')
        self.assertEqual(show.current(self.api, 0)['picture']['picture_id'], first)
