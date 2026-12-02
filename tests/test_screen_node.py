import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path

from borrow_lab import running_node
from tests.fixtures import PreparedShow, sample_show


def _shared_registration(show_id, screens):
    registration, edits = sample_show(show_id, screens)
    for spec in registration['screens']:
        if spec['screen_id'] == 'S':
            spec.update(columns=6, max_lines=3)
    return registration, edits


def _prepare(central, show_id, screens):
    registration, edits = _shared_registration(show_id, screens)
    central.post('/shows', **registration, shared_screen_id='S')
    previews = [central.post('/preview', show_id=show_id, **edit) for edit in edits]
    edition = central.post('/freeze', show_id=show_id,
                           revision_id=previews[-1]['revision_id'])
    show = PreparedShow(show_id, screens, previews[0], previews[-1], edition)
    show.mount(central)
    return show


class ScreenNodeCase(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.central_db = Path(self.directory.name) / 'central.sqlite3'
        self.screen_db = Path(self.directory.name) / 'screen.sqlite3'

    def _nodes(self, stack, port=0):
        screen = stack.enter_context(running_node(self.screen_db, 'screen', port=port))
        central = stack.enter_context(
            running_node(self.central_db, 'control', peer=screen.base_url))
        return central, screen

    def test_grant_lifecycle_and_offline_switch(self):
        with ExitStack() as stack:
            central, screen = self._nodes(stack)
            screen_port = int(screen.base_url.rsplit(':', 1)[1])
            a = _prepare(central, 'A', ('S', 'L'))
            b = _prepare(central, 'B', ('S', 'R'))
            central.post('/screen-loans', loan_id='loan-S', from_show_id='A',
                         to_show_id='B', screen_id='S')

            # A holds S from the start; B is known but unqualified.
            a_grant = screen.get('/screen-grant', show_id='A', screen_id='S')['grant']
            status, body = screen.request('GET', '/screen-grant', show_id='B', screen_id='S')
            self.assertEqual((status, body['error']['code']), (409, 'grant_unavailable'))

            a_picture = a.picture(0, 'intro')
            a_receipt = screen.post('/switch', show_id='A', screen_id='S', grant=a_grant,
                                    picture_id=a_picture, operation_id='A-S-first')
            self.assertEqual(a_receipt['show_id'], 'A')
            # Replay with the same operation and parameters returns the original.
            self.assertEqual(screen.post('/switch', show_id='A', screen_id='S', grant=a_grant,
                                         picture_id=a_picture, operation_id='A-S-first'),
                             a_receipt)
            # Same operation with changed parameters conflicts.
            status, body = screen.request('POST', '/switch', show_id='A', screen_id='S',
                                          grant=a_grant, picture_id=a.picture(0, 'film'),
                                          operation_id='A-S-first')
            self.assertEqual((status, body['error']['code']), (409, 'operation_conflict'))
            # A grant cannot drive B's screen.
            status, body = screen.request('POST', '/switch', show_id='B', screen_id='S',
                                          grant=a_grant, picture_id=b.picture(0, 'intro'),
                                          operation_id='B-pretend')
            self.assertEqual((status, body['error']['code']), (409, 'grant_invalid'))
            # Unknown show/screen references are 404.
            status, _ = screen.request('GET', '/screen-grant', show_id='A', screen_id='X')
            self.assertEqual(status, 404)
            status, _ = screen.request('POST', '/switch', show_id='C', screen_id='S',
                                       grant=a_grant, picture_id=a_picture,
                                       operation_id='unknown-show')
            self.assertEqual(status, 404)
            # Empty grant is a malformed field.
            status, _ = screen.request('POST', '/switch', show_id='A', screen_id='S',
                                       grant='', picture_id=a_picture,
                                       operation_id='empty-grant')
            self.assertEqual(status, 400)

            # B still has no grant before the handoff.
            self.assertEqual(screen.request('GET', '/screen-grant',
                                            show_id='B', screen_id='S')[0], 409)

            # Apply the handoff directly through the internal endpoint.
            screen.post('/internal/handoff', loan_id='loan-S', from_show_id='A',
                        to_show_id='B', screen_id='S')
            # Idempotent replay.
            screen.post('/internal/handoff', loan_id='loan-S', from_show_id='A',
                        to_show_id='B', screen_id='S')
            status, body = screen.request('GET', '/screen-grant', show_id='A', screen_id='S')
            self.assertEqual((status, body['error']['code']), (409, 'grant_unavailable'))
            b_grant = screen.get('/screen-grant', show_id='B', screen_id='S')['grant']
            self.assertTrue(b_grant)

            # A's picture is withdrawn; the physical screen is dark for A.
            self.assertIsNone(screen.get('/current', show_id='A', screen_id='S')['picture'])
            # A's old grant is now rejected even with A's own installed picture.
            status, body = screen.request('POST', '/switch', show_id='A', screen_id='S',
                                          grant=a_grant, picture_id=a_picture,
                                          operation_id='A-too-late')
            self.assertEqual((status, body['error']['code']), (409, 'grant_invalid'))

            # B performs the first display entirely on the screen node.
            b_picture = b.picture(0, 'intro')
            b_receipt = screen.post('/switch', show_id='B', screen_id='S', grant=b_grant,
                                    picture_id=b_picture, operation_id='B-S-first')
            self.assertEqual(b_receipt['picture_id'], b_picture)
            self.assertEqual(screen.get('/current', show_id='B', screen_id='S')
                             ['picture']['picture_id'], b_picture)
            # A's frame is not part of B's installed edition.
            status, body = screen.request('POST', '/switch', show_id='B', screen_id='S',
                                          grant=b_grant, picture_id=a_picture,
                                          operation_id='wrong-source')
            self.assertEqual((status, body['error']['code']), (409, 'picture_not_installed'))

        # Persistence: reopen the screen database in a fresh process.
        with running_node(self.screen_db, 'screen', port=screen_port) as reopened:
            self.assertEqual(reopened.get('/receipts', operation_id='A-S-first'), a_receipt)
            self.assertEqual(reopened.get('/receipts', operation_id='B-S-first'), b_receipt)
            self.assertEqual(reopened.post('/switch', show_id='B', screen_id='S',
                                           grant=b_grant, picture_id=b_picture,
                                           operation_id='B-S-first'), b_receipt)
            self.assertIsNone(
                reopened.get('/current', show_id='A', screen_id='S')['picture'])

    def test_internal_endpoints_rejected_on_central(self):
        with ExitStack() as stack:
            central, _ = self._nodes(stack)
            status, body = central.request('POST', '/internal/handoff',
                                           loan_id='loan-S', from_show_id='A',
                                           to_show_id='B', screen_id='S')
            self.assertEqual((status, body['error']['code']), (404, 'unknown_route'))
            status, body = central.request('GET', '/screen-grant',
                                           show_id='A', screen_id='S')
            self.assertEqual((status, body['error']['code']), (404, 'unknown_route'))


if __name__ == '__main__':
    unittest.main()
