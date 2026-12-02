"""Central registration, transfer and query of shared-screen loans."""
from dataclasses import dataclass

from display.store import load_installation
from program.role import PendingApiError
from program.shared import find_shared_links, shared_screen_of
from program.store import ApiError, identifier, write_transaction
from proof.frames import list_edition_frames


STATE_REGISTERED = 'registered'
STATE_PENDING = 'pending'
STATE_TRANSFERRED = 'transferred'


@dataclass(frozen=True)
class Loan:
    loan_id: str
    from_show_id: str
    to_show_id: str
    screen_id: str
    state: str

    def receipt(self):
        return {
            'loan_id': self.loan_id,
            'screen_id': self.screen_id,
            'from_show_id': self.from_show_id,
            'to_show_id': self.to_show_id,
        }


def initialize_loan_tables(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS screen_loans (
            loan_id TEXT PRIMARY KEY,
            from_show_id TEXT NOT NULL,
            to_show_id TEXT NOT NULL,
            screen_id TEXT NOT NULL,
            state TEXT NOT NULL CHECK (state IN ('registered', 'pending', 'transferred')),
            UNIQUE (from_show_id, to_show_id, screen_id)
        )
    ''')
    db.execute('''
        CREATE UNIQUE INDEX IF NOT EXISTS one_open_loan_per_pair
        ON screen_loans (from_show_id, to_show_id, screen_id)
    ''')


def find_loan(db, loan_id):
    row = db.execute('SELECT * FROM screen_loans WHERE loan_id = ?', (loan_id,)).fetchone()
    return Loan(**row) if row is not None else None


def _same_binding(loan, fields):
    return (loan.from_show_id, loan.to_show_id, loan.screen_id) == (
        fields['from_show_id'], fields['to_show_id'], fields['screen_id'])


def _require_known_share(db, from_show_id, to_show_id, screen_id):
    links = find_shared_links(db, screen_id)
    shows = {row['show_id'] for row in links}
    if shows != {from_show_id, to_show_id}:
        raise ApiError('unknown_loan_target',
                       'both shows must explicitly register the shared screen', 404)
    if shared_screen_of(db, from_show_id) != screen_id or shared_screen_of(db, to_show_id) != screen_id:
        raise ApiError('unknown_loan_target', 'screen is not the registered shared screen', 404)


def register_loan(db, loan_id, from_show_id, to_show_id, screen_id):
    for field, value in (('loan_id', loan_id), ('from_show_id', from_show_id),
                         ('to_show_id', to_show_id), ('screen_id', screen_id)):
        identifier(value, field)
    binding = {'from_show_id': from_show_id, 'to_show_id': to_show_id,
               'screen_id': screen_id}
    with write_transaction(db):
        existing = find_loan(db, loan_id)
        if existing is not None:
            if not _same_binding(existing, binding):
                raise ApiError('loan_conflict',
                               'loan already exists with different parameters', 409)
            return {'loan_id': loan_id}
        if from_show_id == to_show_id:
            raise ApiError('invalid_loan', 'the two shows must differ')
        _require_known_share(db, from_show_id, to_show_id, screen_id)
        other = db.execute('''
            SELECT loan_id FROM screen_loans
            WHERE from_show_id = ? AND to_show_id = ? AND screen_id = ?
        ''', (from_show_id, to_show_id, screen_id)).fetchone()
        if other is not None:
            raise ApiError('loan_conflict', 'a loan already exists for this screen pair', 409)
        # The shared boundary permits a single one-way A -> B handoff.
        on_screen = db.execute(
            'SELECT loan_id FROM screen_loans WHERE screen_id = ?', (screen_id,)
        ).fetchone()
        if on_screen is not None:
            raise ApiError('loan_conflict',
                           'the shared screen already has a registered loan', 409)
        db.execute('INSERT INTO screen_loans VALUES (?, ?, ?, ?, ?)',
                   (loan_id, from_show_id, to_show_id, screen_id, STATE_REGISTERED))
        return {'loan_id': loan_id}


def _payload(db, loan):
    if loan.state == STATE_TRANSFERRED:
        return {'loan_id': loan.loan_id, 'state': STATE_TRANSFERRED,
                'current_show_id': loan.to_show_id, 'receipt': loan.receipt()}
    if loan.state == STATE_PENDING:
        return {'loan_id': loan.loan_id, 'state': STATE_PENDING}
    return {'loan_id': loan.loan_id, 'state': STATE_REGISTERED,
            'current_show_id': loan.from_show_id}


def query_loan(db, loan_id):
    identifier(loan_id, 'loan_id')
    loan = find_loan(db, loan_id)
    if loan is None:
        raise ApiError('unknown_loan', 'loan not found', 404)
    payload = _payload(db, loan)
    if loan.state == STATE_PENDING:
        raise PendingApiError(payload)
    return payload


def _both_installed(db, loan):
    for show_id in (loan.from_show_id, loan.to_show_id):
        installation = load_installation(db, show_id, loan.screen_id)
        if installation is None:
            return False
        if not list_edition_frames(db, installation['edition_id'], loan.screen_id):
            return False
    return True


def _handoff(db, loan):
    # Imported lazily so the screen-side package can avoid importing link machinery.
    from display.screen_sync import reconcile_loan, request_handoff
    from program.link import ScreenRejected
    from program.role import PendingApiError, ScreenLinkError
    try:
        # Reconcile first: an earlier show/install push may have been lost to a
        # link outage. Sync endpoints are idempotent, so this is safe to replay.
        reconcile_loan(db, loan)
        request_handoff(loan)
    except ScreenRejected as error:
        # An explicit business rejection means the handoff did not happen and
        # retrying unchanged cannot help; surface the conflict to the operator.
        status = 409 if 400 <= error.status_code < 500 else 503
        raise ApiError(error.code, str(error), status)
    except ScreenLinkError:
        # The screen controller could not be reached or did not confirm; the
        # loan stays pending until a later transfer verifies the actual state.
        raise PendingApiError(_payload(db, loan))


def transfer_loan(db, loan_id):
    identifier(loan_id, 'loan_id')
    with write_transaction(db):
        loan = find_loan(db, loan_id)
        if loan is None:
            raise ApiError('unknown_loan', 'loan not found', 404)
        if loan.state == STATE_TRANSFERRED:
            return _payload(db, loan)
        if not _both_installed(db, loan):
            raise ApiError('loan_not_ready',
                           'both shows must install their edition on the shared screen', 409)
        if loan.state == STATE_REGISTERED:
            db.execute("UPDATE screen_loans SET state = ? WHERE loan_id = ?",
                       (STATE_PENDING, loan_id))
        loan = find_loan(db, loan_id)
    # The handoff is the only point at which the screen controller changes
    # holders. It runs after the pending marker has been committed, so a lost
    # reply or central outage leaves a durable pending state for later retries.
    try:
        _handoff(db, loan)
    except PendingApiError:
        raise PendingApiError(_payload(db, find_loan(db, loan_id)))
    with write_transaction(db):
        latest = find_loan(db, loan_id)
        if latest.state != STATE_TRANSFERRED:
            db.execute("UPDATE screen_loans SET state = ? WHERE loan_id = ?",
                       (STATE_TRANSFERRED, loan_id))
        return _payload(db, find_loan(db, loan_id))
