from dataclasses import dataclass

from program.store import ApiError, identifier


@dataclass(frozen=True)
class ProgramSegment:
    segment_id: str
    position: int


def initialize_segment_tables(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS program_segments (
            show_id TEXT NOT NULL REFERENCES shows(show_id),
            segment_id TEXT NOT NULL,
            position INTEGER NOT NULL CHECK (position >= 0),
            PRIMARY KEY (show_id, segment_id),
            UNIQUE (show_id, position)
        )
    ''')


def validate_segment_order(segments):
    if not isinstance(segments, list) or not segments:
        raise ApiError('invalid_segments', 'segments must be a nonempty ordered array')
    ordered = tuple(
        ProgramSegment(identifier(value, 'segment_id'), position)
        for position, value in enumerate(segments)
    )
    if len({segment.segment_id for segment in ordered}) != len(ordered):
        raise ApiError('invalid_segments', 'segment identifiers must be unique')
    return ordered


def insert_segments(db, show_id, ordered):
    db.executemany(
        'INSERT INTO program_segments VALUES (?, ?, ?)',
        [(show_id, segment.segment_id, segment.position) for segment in ordered],
    )


def list_segments(db, show_id):
    rows = db.execute(
        'SELECT segment_id, position FROM program_segments WHERE show_id = ? ORDER BY position',
        (show_id,),
    )
    return [ProgramSegment(**row) for row in rows]


def find_segment(db, show_id, segment_id):
    row = db.execute(
        'SELECT segment_id, position FROM program_segments WHERE show_id = ? AND segment_id = ?',
        (show_id, segment_id),
    ).fetchone()
    return ProgramSegment(**row) if row is not None else None
