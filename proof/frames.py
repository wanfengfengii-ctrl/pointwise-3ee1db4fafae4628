import json
from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class FrozenFrame:
    picture_id: int
    edition_id: int
    show_id: str
    screen_id: str
    segment_id: str
    layout: dict

    def payload(self):
        return asdict(self)


def initialize_frame_tables(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS frozen_frames (
            picture_id INTEGER PRIMARY KEY,
            edition_id INTEGER NOT NULL REFERENCES editions(edition_id),
            show_id TEXT NOT NULL REFERENCES shows(show_id),
            screen_id TEXT NOT NULL,
            segment_id TEXT NOT NULL,
            layout_json TEXT NOT NULL,
            FOREIGN KEY (show_id, screen_id) REFERENCES screen_specs(show_id, screen_id),
            FOREIGN KEY (show_id, segment_id) REFERENCES program_segments(show_id, segment_id),
            UNIQUE (edition_id, screen_id, segment_id)
        )
    ''')


def insert_frozen_frames(db, edition_id, show_id, planned_frames):
    db.executemany('''
        INSERT INTO frozen_frames (edition_id, show_id, screen_id, segment_id, layout_json)
        VALUES (?, ?, ?, ?, ?)
    ''', [(edition_id, show_id, layout.screen_id, segment_id,
           json.dumps(layout.payload(), ensure_ascii=False)) for segment_id, layout in planned_frames])


def _frame(row):
    values = dict(row)
    values['layout'] = json.loads(values.pop('layout_json'))
    return FrozenFrame(**values)


def get_frozen_frame(db, picture_id):
    row = db.execute('SELECT * FROM frozen_frames WHERE picture_id = ?', (picture_id,)).fetchone()
    return _frame(row) if row is not None else None


def list_edition_frames(db, edition_id, screen_id=None):
    sql = '''
        SELECT frozen_frames.* FROM frozen_frames
        WHERE edition_id = ?
    '''
    args = [edition_id]
    if screen_id is not None:
        sql += ' AND screen_id = ?'
        args.append(screen_id)
    return [_frame(row) for row in db.execute(sql + ' ORDER BY picture_id', args)]
