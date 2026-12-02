import json
from dataclasses import asdict, dataclass

from program.screens import get_screen_pair
from program.store import ApiError, positive_id, write_transaction
from proof.layout import layout_screen
from proof.validation import require_show_segment, validate_subtitle_slots


@dataclass(frozen=True)
class DraftRevision:
    revision_id: int
    show_id: str
    entries: dict


def initialize_draft_tables(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS draft_revisions (
            revision_id INTEGER PRIMARY KEY,
            show_id TEXT NOT NULL REFERENCES shows(show_id),
            entries_json TEXT NOT NULL
        )
    ''')
    db.execute('CREATE INDEX IF NOT EXISTS draft_by_show ON draft_revisions(show_id, revision_id)')


def preview(db, show_id, segment_id, zh, en):
    subtitles = validate_subtitle_slots(zh, en)
    with write_transaction(db):
        require_show_segment(db, show_id, segment_id)
        latest = db.execute('''
            SELECT entries_json FROM draft_revisions WHERE show_id = ?
            ORDER BY revision_id DESC LIMIT 1
        ''', (show_id,)).fetchone()
        entries = json.loads(latest['entries_json']) if latest is not None else {}
        entries[segment_id] = subtitles
        layouts = [layout_screen(spec, subtitles).payload() for spec in get_screen_pair(db, show_id)]
        result = db.execute(
            'INSERT INTO draft_revisions (show_id, entries_json) VALUES (?, ?)',
            (show_id, json.dumps(entries, ensure_ascii=False)),
        )
        return {'show_id': show_id, 'segment_id': segment_id,
                'revision_id': result.lastrowid, 'layouts': layouts}


def load_draft_revision(db, revision_id):
    positive_id(revision_id, 'revision_id')
    row = db.execute('SELECT * FROM draft_revisions WHERE revision_id = ?', (revision_id,)).fetchone()
    if row is None:
        raise ApiError('unknown_revision', 'draft revision not found', 404)
    return DraftRevision(row['revision_id'], row['show_id'], json.loads(row['entries_json']))


def get_draft(db, revision_id):
    return asdict(load_draft_revision(db, revision_id))
