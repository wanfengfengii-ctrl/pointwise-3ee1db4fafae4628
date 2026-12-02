"""Exercise the published screen loan HTTP behavior after implementation."""
import json
import tempfile
import time
from contextlib import ExitStack
from pathlib import Path
from urllib.parse import urlsplit

from borrow_lab import fault_link, running_node
from tests.fixtures import PreparedShow, live_show, sample_show


LOAN = {'loan_id': 'loan-S', 'from_show_id': 'A', 'to_show_id': 'B', 'screen_id': 'S'}
REFERENCE = {'loan_id': LOAN['loan_id']}


def request(api, status, method, path, **fields):
    actual, body = api.request(method, path, **fields)
    if actual != status:
        raise AssertionError(f'{method} {path}: expected {status}, got {actual}: {body}')
    return body


def prepare_shared(central, show_id, screens):
    registration, edits = sample_show(show_id, screens)
    for spec in registration['screens']:
        if spec['screen_id'] == 'S':
            spec.update(columns=6, max_lines=3)
    assert central.post('/shows', **registration, shared_screen_id='S')['is_open']
    first, last = [central.post('/preview', show_id=show_id, **edit) for edit in edits]
    edition = central.post('/freeze', show_id=show_id, revision_id=last['revision_id'])
    show = PreparedShow(show_id, screens, first, last, edition)
    show.mount(central)
    return show


def draw(show, piece, operation_id, grant):
    return {'show_id': show.show_id, 'screen_id': 'S', 'grant': grant,
            'picture_id': show.picture(0, piece), 'operation_id': operation_id}


def pending(api, method, path):
    body = request(api, 202, method, path, **REFERENCE)
    assert body['state'] == 'pending' and body['loan_id'] == LOAN['loan_id'], body
    assert body.get('current_show_id') != 'B', body


def transfer(api, *, loss=None):
    deadline = time.monotonic() + 8
    while time.monotonic() < deadline:
        status, body = api.request('POST', '/screen-loans/transfer', **REFERENCE)
        if loss is not None and loss.dropped:
            assert status == 202 and body['state'] == 'pending', body
            return body
        if status == 200:
            if loss is not None:
                raise AssertionError('central confirmed before the fixture observed a local handoff')
            return body
        assert status == 202 and body['state'] == 'pending', (status, body)
        time.sleep(0.03)
    raise AssertionError('transfer did not reach the expected observation')


def check_dedicated(central, a, b):
    assert central.get('/shows', show_id='A')['is_open']
    assert central.get('/shows', show_id='B')['is_open']
    for show in (a, b):
        assert show.current(central, 1)['picture']['picture_id'] == show.picture(1, 'intro')


def scenario():
    with tempfile.TemporaryDirectory() as folder, ExitStack() as screen_scope:
        central_db = Path(folder) / 'central.sqlite3'
        screen_db = Path(folder) / 'screen.sqlite3'
        screen = screen_scope.enter_context(running_node(screen_db, 'screen'))
        screen_port = urlsplit(screen.base_url).port
        with fault_link(screen.base_url) as link:
            with running_node(central_db, 'control', peer=link.url) as central:
                legacy = live_show(central, 'legacy', ('S', 'X'))
                legacy_receipt = central.get('/receipts', operation_id='legacy-first-left')
                legacy.open(central, 'legacy-trial')
                close = central.post('/trials/close', trial_id='legacy-trial')
                certificate = central.get('/certificates', certificate_id=close['certificate_id'])
                central.post('/shows/close', show_id='legacy')

                a = prepare_shared(central, 'A', ('S', 'L'))
                a.switch(central, 1, 'intro', 'A-L')
                a_grant = screen.get('/screen-grant', show_id='A', screen_id='S')['grant']
                first_a = draw(a, 'intro', 'A-S-first', a_grant)
                a_receipt = screen.post('/switch', **first_a)

                b = prepare_shared(central, 'B', ('S', 'R'))
                b.switch(central, 1, 'intro', 'B-R')
                assert central.post('/screen-loans', **LOAN)['loan_id'] == LOAN['loan_id']
                assert central.get('/screen-loans', **REFERENCE)['current_show_id'] == 'A'
                assert a.current(screen, 0)['picture']['picture_id'] == a.picture(0, 'intro')
                request(screen, 409, 'GET', '/screen-grant', show_id='B', screen_id='S')
                b_unqualified = draw(b, 'intro', 'B-too-early', a_grant)
                request(screen, 409, 'POST', '/switch', **b_unqualified)
                for api in (central, screen):
                    request(api, 409, 'POST', '/switch', screen_id='S',
                            picture_id=a.picture(0, 'film'), operation_id='old-form-new')
                check_dedicated(central, a, b)

                link.cut()
                pending(central, 'POST', '/screen-loans/transfer')
                pending(central, 'GET', '/screen-loans')
                request(screen, 409, 'POST', '/switch', **b_unqualified)
                assert a.current(screen, 0)['picture']['picture_id'] == a.picture(0, 'intro')
                link.restore()

                def local_grant_visible(method, path, status):
                    if not 200 <= status < 300:
                        return False
                    observed, _ = screen.request('GET', '/screen-grant', show_id='B', screen_id='S')
                    return observed == 200

                link.lose_reply_when(local_grant_visible)
                transfer(central, loss=link)
                assert link.dropped == 1 and not link.connected
                pending(central, 'GET', '/screen-loans')
                check_dedicated(central, a, b)

            late_a = draw(a, 'film', 'A-late', a_grant)
            request(screen, 409, 'POST', '/switch', **late_a)
            request(screen, 404, 'GET', '/receipts', operation_id='A-late')
            assert a.current(screen, 0)['picture'] is None
            b_grant = screen.get('/screen-grant', show_id='B', screen_id='S')['grant']
            first_b = draw(b, 'intro', 'B-S-first', b_grant)
            wrong_source = dict(first_b, picture_id=a.picture(0, 'intro'), operation_id='wrong-source')
            request(screen, 409, 'POST', '/switch', **wrong_source)
            b_receipt = screen.post('/switch', **first_b)
            assert b_receipt['show_id'] == 'B' and b_receipt['picture_id'] == b.picture(0, 'intro')

            screen_scope.close()
            with running_node(screen_db, 'screen', port=screen_port) as reopened_screen:
                assert reopened_screen.post('/switch', **first_a) == a_receipt
                assert reopened_screen.get('/receipts', operation_id=first_a['operation_id']) == a_receipt
                assert reopened_screen.post('/switch', **first_b) == b_receipt
                request(reopened_screen, 409, 'POST', '/switch', **dict(first_b, picture_id=b.picture(0, 'film')))
                assert b.current(reopened_screen, 0)['picture']['picture_id'] == b.picture(0, 'intro')
                assert a.current(reopened_screen, 0)['picture'] is None

                link.restore()
                with running_node(central_db, 'control', peer=link.url) as central:
                    confirmed = transfer(central)
                    assert confirmed['state'] == 'transferred' and confirmed['current_show_id'] == 'B'
                    receipt = confirmed['receipt']
                    assert all(receipt[key] == value for key, value in LOAN.items()), receipt
                    assert central.get('/screen-loans', **REFERENCE)['receipt'] == receipt
                    assert central.post('/screen-loans/transfer', **REFERENCE)['receipt'] == receipt
                    request(central, 409, 'POST', '/screen-loans', **dict(LOAN, to_show_id='A'))
                    check_dedicated(central, a, b)
                    for show in (a, b):
                        switched = show.switch(central, 1, 'film', f'{show.show_id}-dedicated-next')
                        assert switched['picture_id'] == show.picture(1, 'film')
                    assert legacy.switch(central, 0, 'intro', 'legacy-first-left') == legacy_receipt
                    assert central.get('/certificates', certificate_id=close['certificate_id']) == certificate

        return {'scenario': 'shared_screen_loan', 'dropped_replies': link.dropped,
                'confirmed_show': confirmed['current_show_id'], 'handoff_receipt': receipt,
                'original_a_receipt': a_receipt, 'offline_b_receipt': b_receipt}


def main():
    # Keep the original regression as part of the single verify entry point,
    # then exercise the implemented shared-screen loan chain end to end.
    import unittest
    suite = unittest.defaultTestLoader.discover('tests', top_level_dir='.')
    result = unittest.TextTestRunner(verbosity=1).run(suite)
    if not result.wasSuccessful():
        return 1
    outcome = scenario()
    print('POINTWISE_SCENARIO ' + json.dumps(outcome, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
