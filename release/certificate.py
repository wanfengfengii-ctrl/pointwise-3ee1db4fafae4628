from dataclasses import dataclass

from program.store import ApiError, positive_id
from proof.frames import get_frozen_frame


@dataclass(frozen=True)
class Certificate:
    certificate_id: int
    trial_id: str
    show_id: str
    first_picture: int
    second_picture: int


def initialize_certificate_tables(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS certificates (
            certificate_id INTEGER PRIMARY KEY,
            trial_id TEXT NOT NULL UNIQUE REFERENCES trial_readings(trial_id),
            show_id TEXT NOT NULL REFERENCES shows(show_id),
            first_picture INTEGER NOT NULL REFERENCES frozen_frames(picture_id),
            second_picture INTEGER NOT NULL REFERENCES frozen_frames(picture_id)
        )
    ''')


def issue_certificate(db, reading):
    first, second = reading.start.pictures
    args = (reading.trial_id, reading.show_id, first.picture_id, second.picture_id)
    result = db.execute('''
        INSERT INTO certificates (trial_id, show_id, first_picture, second_picture)
        VALUES (?, ?, ?, ?)
    ''', args)
    return Certificate(result.lastrowid, *args)


def get_certificate(db, certificate_id):
    row = db.execute('SELECT * FROM certificates WHERE certificate_id = ?', (certificate_id,)).fetchone()
    return Certificate(**row) if row is not None else None


def read_signed_pictures(db, certificate):
    return [get_frozen_frame(db, picture_id).payload()
            for picture_id in (certificate.first_picture, certificate.second_picture)]


def certificate_payload(db, certificate):
    return {'certificate_id': certificate.certificate_id, 'trial_id': certificate.trial_id,
            'show_id': certificate.show_id, 'pictures': read_signed_pictures(db, certificate)}


def read_certificate(db, certificate_id):
    positive_id(certificate_id, 'certificate_id')
    certificate = get_certificate(db, certificate_id)
    if certificate is None:
        raise ApiError('unknown_certificate', 'certificate not found', 404)
    return certificate_payload(db, certificate)
