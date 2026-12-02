from program.screens import get_screen_pair
from program.segments import list_segments
from program.store import ApiError, identifier, positive_id, write_transaction
from proof.drafts import load_draft_revision
from proof.frames import insert_frozen_frames, list_edition_frames
from proof.layout import layout_screen
from proof.validation import require_freezable_layouts


def initialize_edition_tables(db, screen_role=False):
    if screen_role:
        db.execute('''
            CREATE TABLE IF NOT EXISTS editions (
                edition_id INTEGER PRIMARY KEY,
                show_id TEXT NOT NULL,
                revision_id INTEGER NOT NULL
            )
        ''')
        return
    db.execute('''
        CREATE TABLE IF NOT EXISTS editions (
            edition_id INTEGER PRIMARY KEY,
            show_id TEXT NOT NULL REFERENCES shows(show_id),
            revision_id INTEGER NOT NULL REFERENCES draft_revisions(revision_id)
        )
    ''')


def freeze(db, show_id, revision_id):
    identifier(show_id, 'show_id')
    with write_transaction(db):
        draft = load_draft_revision(db, revision_id)
        if draft.show_id != show_id:
            raise ApiError('wrong_show', 'draft revision belongs to another show', 409)
        screens = get_screen_pair(db, show_id)
        frames = [
            (segment.segment_id, layout_screen(screen, draft.entries[segment.segment_id]))
            for segment in list_segments(db, show_id) if segment.segment_id in draft.entries
            for screen in screens
        ]
        require_freezable_layouts(frames)
        result = db.execute(
            'INSERT INTO editions (show_id, revision_id) VALUES (?, ?)', (show_id, revision_id)
        )
        edition_id = result.lastrowid
        insert_frozen_frames(db, edition_id, show_id, frames)
        return get_edition(db, edition_id)


def find_edition(db, edition_id):
    return db.execute('SELECT * FROM editions WHERE edition_id = ?', (edition_id,)).fetchone()


def get_edition(db, edition_id):
    positive_id(edition_id, 'edition_id')
    edition = find_edition(db, edition_id)
    if edition is None:
        raise ApiError('unknown_edition', 'frozen edition not found', 404)
    return {**dict(edition), 'frames': [frame.payload() for frame in list_edition_frames(db, edition_id)]}
