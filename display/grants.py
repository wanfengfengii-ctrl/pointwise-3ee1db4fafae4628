"""Screen-controller tables: shared-screen holders, grants and local handoff records."""
import secrets

from program.store import ApiError, identifier, write_transaction


def initialize_grant_tables(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS shared_screen_holders (
            screen_id TEXT PRIMARY KEY,
            current_show_id TEXT NOT NULL
        )
    ''')
    db.execute('''
        CREATE TABLE IF NOT EXISTS screen_grants (
            screen_id TEXT NOT NULL,
            show_id TEXT NOT NULL,
            grant_token TEXT NOT NULL UNIQUE,
            is_active INTEGER NOT NULL CHECK (is_active IN (0, 1)),
            PRIMARY KEY (screen_id, show_id)
        )
    ''')


def _new_token():
    return 'grant-' + secrets.token_hex(16)


def current_holder(db, screen_id):
    row = db.execute(
        'SELECT current_show_id FROM shared_screen_holders WHERE screen_id = ?', (screen_id,)
    ).fetchone()
    return row['current_show_id'] if row is not None else None


def known_show(db, screen_id, show_id):
    return db.execute('''
        SELECT 1 FROM screen_specs WHERE show_id = ? AND screen_id = ?
    ''', (show_id, screen_id)).fetchone() is not None


def bootstrap_holder(db, screen_id, show_id):
    """First explicit registrant becomes the initial holder; later ones wait.

    Only the current holder receives an active grant row. Other registered
    shows keep an inactive row so handoff can activate them without minting a
    duplicate identity.
    """
    holder = current_holder(db, screen_id)
    if holder is None:
        db.execute('INSERT INTO shared_screen_holders VALUES (?, ?)', (screen_id, show_id))
        holder = show_id
    existing = db.execute(
        'SELECT 1 FROM screen_grants WHERE screen_id = ? AND show_id = ?',
        (screen_id, show_id),
    ).fetchone()
    if existing is None:
        db.execute('INSERT INTO screen_grants VALUES (?, ?, ?, ?)',
                   (screen_id, show_id, _new_token(), 1 if show_id == holder else 0))


def grant_for(db, screen_id, show_id):
    identifier(show_id, 'show_id')
    identifier(screen_id, 'screen_id')
    if not known_show(db, screen_id, show_id):
        raise ApiError('unknown_screen_show', 'show or screen is not registered here', 404)
    row = db.execute('''
        SELECT grant_token FROM screen_grants
        WHERE screen_id = ? AND show_id = ? AND is_active = 1
    ''', (screen_id, show_id)).fetchone()
    if row is None:
        raise ApiError('grant_unavailable',
                       'show does not currently hold display rights for this screen', 409)
    return {'grant': row['grant_token']}


def verify_grant(db, screen_id, show_id, grant):
    if not isinstance(grant, str) or not grant.strip():
        raise ApiError('invalid_request', 'grant must be a nonempty string', 400)
    if not known_show(db, screen_id, show_id):
        raise ApiError('unknown_screen_show', 'show or screen is not registered here', 404)
    row = db.execute('''
        SELECT grant_token, is_active FROM screen_grants
        WHERE screen_id = ? AND show_id = ?
    ''', (screen_id, show_id)).fetchone()
    if row is None or not row['is_active'] or row['grant_token'] != grant:
        raise ApiError('grant_invalid', 'grant is not effective on this screen', 409)


def handoff(db, loan):
    """Revoke the source show's grant, make the target show holder and grant it S."""
    with write_transaction(db):
        holder = current_holder(db, loan['screen_id'])
        if holder == loan['to_show_id']:
            # Idempotent replay of an already applied handoff.
            existing = db.execute('''
                SELECT is_active FROM screen_grants
                WHERE screen_id = ? AND show_id = ?
            ''', (loan['screen_id'], loan['to_show_id'])).fetchone()
            if existing is not None and existing['is_active']:
                return {'loan_id': loan['loan_id'], 'current_show_id': holder}
        if holder != loan['from_show_id']:
            raise ApiError('handoff_state', 'source show is not the current holder', 409)
        if not known_show(db, loan['screen_id'], loan['to_show_id']) or \
                not known_show(db, loan['screen_id'], loan['from_show_id']):
            raise ApiError('unknown_screen_show', 'show or screen is not registered here', 404)
        installation_check = db.execute('''
            SELECT 1 FROM installations WHERE show_id = ? AND screen_id = ?
        ''', (loan['to_show_id'], loan['screen_id'])).fetchone()
        if installation_check is None:
            raise ApiError('loan_not_ready', 'target show has not installed the shared screen', 409)
        db.execute('''
            UPDATE screen_grants SET is_active = 0
            WHERE screen_id = ? AND show_id = ? AND is_active = 1
        ''', (loan['screen_id'], loan['from_show_id']))
        target = db.execute('''
            SELECT grant_token FROM screen_grants
            WHERE screen_id = ? AND show_id = ?
        ''', (loan['screen_id'], loan['to_show_id'])).fetchone()
        if target is None:
            db.execute('INSERT INTO screen_grants VALUES (?, ?, ?, ?)',
                       (loan['screen_id'], loan['to_show_id'], _new_token(), 1))
        else:
            db.execute('''
                UPDATE screen_grants SET is_active = 1
                WHERE screen_id = ? AND show_id = ?
            ''', (loan['screen_id'], loan['to_show_id']))
        # The single physical picture goes dark while the new holder takes over.
        db.execute('''
            INSERT INTO display_actual (show_id, screen_id, picture_id, occurrence)
            VALUES (?, ?, NULL, 0)
            ON CONFLICT (show_id, screen_id) DO UPDATE
            SET picture_id = NULL, occurrence = display_actual.occurrence + 1
            WHERE display_actual.picture_id IS NOT NULL
        ''', (loan['from_show_id'], loan['screen_id']))
        db.execute('UPDATE shared_screen_holders SET current_show_id = ? WHERE screen_id = ?',
                   (loan['to_show_id'], loan['screen_id']))
        return {'loan_id': loan['loan_id'], 'current_show_id': loan['to_show_id']}
