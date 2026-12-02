from program.store import ApiError
from program.screens import get_screen_spec


def initialize_shared_tables(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS shared_screen_links (
            shared_screen_id TEXT NOT NULL,
            show_id TEXT NOT NULL,
            screen_position INTEGER NOT NULL CHECK (screen_position IN (0, 1)),
            PRIMARY KEY (shared_screen_id, show_id)
        )
    ''')


def find_shared_links(db, shared_screen_id):
    return db.execute('''
        SELECT * FROM shared_screen_links WHERE shared_screen_id = ? ORDER BY show_id
    ''', (shared_screen_id,)).fetchall()


def shared_screen_of(db, show_id):
    row = db.execute(
        'SELECT shared_screen_id FROM shared_screen_links WHERE show_id = ?', (show_id,)
    ).fetchone()
    return row['shared_screen_id'] if row is not None else None


def is_controlled_screen(db, screen_id):
    return db.execute(
        'SELECT 1 FROM shared_screen_links WHERE shared_screen_id = ? LIMIT 1', (screen_id,)
    ).fetchone() is not None


def register_shared_link(db, show_id, shared_screen_id, position):
    db.execute('INSERT INTO shared_screen_links VALUES (?, ?, ?)',
               (shared_screen_id, show_id, position))


def validate_shared_registration(db, show_id, pair, shared_screen_id):
    """Validate a show that explicitly registers the shared screen S."""
    position = next(
        (index for index, spec in enumerate(pair) if spec.screen_id == shared_screen_id), None
    )
    if position is None:
        raise ApiError('invalid_shared_screen',
                       'shared_screen_id must identify one of the two registered screens')
    existing = find_shared_links(db, shared_screen_id)
    if len(existing) >= 2:
        raise ApiError('shared_screen_boundary',
                       'a shared screen is limited to two registered shows', 409)
    if any(row['show_id'] == show_id for row in existing):
        raise ApiError('show_exists', 'show already exists', 409)
    for row in existing:
        other = get_screen_spec(db, row['show_id'], shared_screen_id)
        mine = pair[position]
        if (other['columns'], other['max_lines']) != (mine.columns, mine.max_lines):
            raise ApiError('shared_screen_spec_mismatch',
                           'both shows must register the shared screen with identical specs', 409)
    return position
