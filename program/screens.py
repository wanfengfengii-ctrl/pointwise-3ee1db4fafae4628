from dataclasses import dataclass

from program.store import ApiError, identifier, positive_id


@dataclass(frozen=True)
class ScreenSpec:
    screen_id: str
    columns: int
    max_lines: int


def initialize_screen_tables(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS screen_specs (
            show_id TEXT NOT NULL REFERENCES shows(show_id),
            screen_id TEXT NOT NULL,
            position INTEGER NOT NULL CHECK (position IN (0, 1)),
            columns INTEGER NOT NULL CHECK (columns > 0),
            max_lines INTEGER NOT NULL CHECK (max_lines > 0),
            PRIMARY KEY (show_id, screen_id),
            UNIQUE (show_id, position)
        )
    ''')
    db.execute('CREATE INDEX IF NOT EXISTS screen_by_id ON screen_specs(screen_id)')


def validate_screen_pair(screens):
    if not isinstance(screens, list) or len(screens) != 2:
        raise ApiError('invalid_screen_pair', 'exactly two screen specifications are required')
    pair = []
    for spec in screens:
        if not isinstance(spec, dict) or spec.keys() != {'screen_id', 'columns', 'max_lines'}:
            raise ApiError('invalid_screen_pair', 'each screen requires screen_id, columns and max_lines')
        pair.append(ScreenSpec(
            identifier(spec['screen_id'], 'screen_id'),
            positive_id(spec['columns'], 'columns'),
            positive_id(spec['max_lines'], 'max_lines'),
        ))
    if pair[0].screen_id == pair[1].screen_id:
        raise ApiError('invalid_screen_pair', 'the screen identifiers must differ')
    return tuple(pair)


def register_screen_pair(db, show_id, pair):
    db.executemany(
        'INSERT INTO screen_specs VALUES (?, ?, ?, ?, ?)',
        [(show_id, spec.screen_id, position, spec.columns, spec.max_lines)
         for position, spec in enumerate(pair)],
    )


def get_screen_pair(db, show_id):
    rows = db.execute(
        'SELECT screen_id, columns, max_lines FROM screen_specs WHERE show_id = ? ORDER BY position',
        (show_id,),
    )
    return tuple(ScreenSpec(**row) for row in rows)


def get_screen_spec(db, show_id, screen_id):
    return db.execute('''
        SELECT screen_id, columns, max_lines FROM screen_specs
        WHERE show_id = ? AND screen_id = ?
    ''', (show_id, screen_id)).fetchone()


def screen_spec_exists(db, show_id, screen_id):
    return get_screen_spec(db, show_id, screen_id) is not None


def find_screen_registrations(db, screen_id):
    return db.execute('''
        SELECT screen_specs.show_id, shows.is_open
        FROM screen_specs JOIN shows USING (show_id)
        WHERE screen_specs.screen_id = ? ORDER BY screen_specs.show_id
    ''', (screen_id,)).fetchall()
