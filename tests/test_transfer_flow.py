import json
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path

from borrow_lab import fault_link, running_node
from tests.fixtures import PreparedShow, sample_show


LOAN = {'loan_id': 'loan-S', 'from_show_id': 'A', 'to_show_id': 'B', 'screen_id': 'S'}


def _prepare(central, show_id, screens):
    registration, edits = sample_show(show_id, screens)
    for spec in registration['screens']:
        if spec['screen_id'] == 'S':
            spec.update(columns=6, max_lines=3)
    central.post('/shows', **registration, shared_screen_id='S')
    previews = [central.post('/preview', show_id=show_id, **edit) for edit in edits]
    edition = central.post('/freeze', show_id=show_id,
                           revision_id=previews[-1]['revision_id'])
    show = PreparedShow(show_id, screens, previews[0], previews[-1], edition)
    show.mount(central)
    return show


class TransferVerificationCase(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.central_db = Path(self.directory.name) / 'central.sqlite3'
        self.screen_db = Path(self.directory.name) / 'screen.sqlite3'

    def test_pending_then_verified_across_link_faults(self):
        with ExitStack() as stack:
            screen = stack.enter_context(running_node(self.screen_db, 'screen'))
            link = stack.enter_context(fault_link(screen.base_url))
            central = stack.enter_context(
                running_node(self.central_db, 'control', peer=link.url))
            a = _prepare(central, 'A', ('S', 'L'))
            b = _prepare(central, 'B', ('S', 'R'))
            central.post('/screen-loans', **LOAN)
            a_grant = screen.get('/screen-grant', show_id='A', screen_id='S')['grant']
            screen.post('/switch', show_id='A', screen_id='S', grant=a_grant,
                        picture_id=a.picture(0, 'intro'), operation_id='A-S-first')

            # Cut the link: transfer is accepted as pending but cannot verify.
            link.cut()
            status, body = central.request('POST', '/screen-loans/transfer',
                                           loan_id=LOAN['loan_id'])
            self.assertEqual(status, 202)
            self.assertEqual(body, {'loan_id': 'loan-S', 'state': 'pending'})
            status, body = central.request('GET', '/screen-loans',
                                           loan_id=LOAN['loan_id'])
            self.assertEqual(status, 202)
            self.assertEqual(body['state'], 'pending')
            self.assertNotIn('current_show_id', body)
            # Nothing changed on the screen while the link was down.
            self.assertEqual(screen.get('/current', show_id='A', screen_id='S')
                             ['picture']['picture_id'], a.picture(0, 'intro'))
            self.assertEqual(screen.request('GET', '/screen-grant',
                                            show_id='B', screen_id='S')[0], 409)
            link.restore()

            # Retry after restoration: the loan verifies and reports B as holder.
            confirmed = central.post('/screen-loans/transfer', loan_id=LOAN['loan_id'])
            self.assertEqual(confirmed['state'], 'transferred')
            self.assertEqual(confirmed['current_show_id'], 'B')
            self.assertEqual(confirmed['receipt'], LOAN)
            queried = central.get('/screen-loans', loan_id=LOAN['loan_id'])
            self.assertEqual(queried, confirmed)
            # Repeated transfer calls return the same original receipt.
            self.assertEqual(
                central.post('/screen-loans/transfer', loan_id=LOAN['loan_id']),
                confirmed)

            # A has lost S on the screen side; B now holds the grant.
            self.assertIsNone(screen.get('/current', show_id='A',
                                         screen_id='S')['picture'])
            b_grant = screen.get('/screen-grant', show_id='B', screen_id='S')['grant']
            b_receipt = screen.post('/switch', show_id='B', screen_id='S',
                                    grant=b_grant, picture_id=b.picture(0, 'intro'),
                                    operation_id='B-S-first')
            self.assertEqual(b_receipt['show_id'], 'B')

        # Central restart: the verified outcome and original receipt survive.
        with running_node(self.central_db, 'control') as restarted:
            recalled = restarted.get('/screen-loans', loan_id=LOAN['loan_id'])
            self.assertEqual(recalled['state'], 'transferred')
            self.assertEqual(recalled['receipt'], LOAN)

    def test_dropped_reply_leaves_durable_pending(self):
        with ExitStack() as stack:
            screen = stack.enter_context(running_node(self.screen_db, 'screen'))
            link = stack.enter_context(fault_link(screen.base_url))
            central = stack.enter_context(
                running_node(self.central_db, 'control', peer=link.url))
            _prepare(central, 'A', ('S', 'L'))
            _prepare(central, 'B', ('S', 'R'))
            central.post('/screen-loans', **LOAN)

            def grant_visible(method, path, status):
                if not 200 <= status < 300:
                    return False
                observed, _ = screen.request('GET', '/screen-grant',
                                             show_id='B', screen_id='S')
                return observed == 200

            link.lose_reply_when(grant_visible)
            status, body = central.request('POST', '/screen-loans/transfer',
                                           loan_id=LOAN['loan_id'])
            self.assertEqual((status, body['state']), (202, 'pending'))
            self.assertEqual(link.dropped, 1)
            # The handoff actually landed on the screen controller.
            self.assertEqual(screen.request('GET', '/screen-grant',
                                            show_id='B', screen_id='S')[0], 200)

        # A fresh central process still reports pending until it re-verifies.
        with ExitStack() as stack:
            screen = stack.enter_context(running_node(self.screen_db, 'screen'))
            link = stack.enter_context(fault_link(screen.base_url))
            central = stack.enter_context(
                running_node(self.central_db, 'control', peer=link.url))
            status, body = central.request('GET', '/screen-loans',
                                           loan_id=LOAN['loan_id'])
            self.assertEqual((status, body['state']), (202, 'pending'))
            confirmed = central.post('/screen-loans/transfer', loan_id=LOAN['loan_id'])
            self.assertEqual(confirmed['state'], 'transferred')
            self.assertEqual(confirmed['receipt'], LOAN)
            self.assertEqual(json.loads(json.dumps(confirmed))['current_show_id'], 'B')


if __name__ == '__main__':
    unittest.main()
