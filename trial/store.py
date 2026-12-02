import json
from dataclasses import dataclass

from trial.observation import PairObservation


@dataclass(frozen=True)
class Reading:
    trial_id: str
    show_id: str
    screen_ids: tuple[str, str]
    status: str
    start: PairObservation | None = None
    finish: PairObservation | None = None
    certificate_id: int | None = None


def initialize_trial_tables(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS trial_readings (
            trial_id TEXT PRIMARY KEY,
            show_id TEXT NOT NULL REFERENCES shows(show_id),
            first_screen TEXT NOT NULL,
            second_screen TEXT NOT NULL,
            status TEXT NOT NULL CHECK (
                status IN ('pending_open', 'in_progress', 'pending_close', 'passed', 'invalidated')
            ),
            start_json TEXT,
            finish_json TEXT,
            certificate_id INTEGER REFERENCES certificates(certificate_id),
            FOREIGN KEY (show_id, first_screen) REFERENCES screen_specs(show_id, screen_id),
            FOREIGN KEY (show_id, second_screen) REFERENCES screen_specs(show_id, screen_id),
            CHECK (first_screen <> second_screen),
            CHECK ((start_json IS NULL) = (status = 'pending_open')),
            CHECK ((finish_json IS NOT NULL) = (status IN ('passed', 'invalidated'))),
            CHECK ((certificate_id IS NOT NULL) = (status = 'passed'))
        )
    ''')


def _decode(value):
    return None if value is None else PairObservation.restore(json.loads(value))


def _encode(observation):
    return None if observation is None else json.dumps(observation.storage(), ensure_ascii=False)


def find_reading(db, trial_id):
    row = db.execute('SELECT * FROM trial_readings WHERE trial_id = ?', (trial_id,)).fetchone()
    if row is None:
        return None
    return Reading(row['trial_id'], row['show_id'], (row['first_screen'], row['second_screen']),
                   row['status'], _decode(row['start_json']), _decode(row['finish_json']), row['certificate_id'])


def insert_reading(db, reading):
    db.execute('INSERT INTO trial_readings VALUES (?, ?, ?, ?, ?, ?, ?, ?)', (
        reading.trial_id, reading.show_id, *reading.screen_ids, reading.status,
        _encode(reading.start), _encode(reading.finish), reading.certificate_id,
    ))


def update_reading(db, reading):
    db.execute('''
        UPDATE trial_readings SET status = ?, start_json = ?, finish_json = ?, certificate_id = ?
        WHERE trial_id = ?
    ''', (reading.status, _encode(reading.start), _encode(reading.finish),
          reading.certificate_id, reading.trial_id))
