from program.store import write_transaction
from release.certificate import certificate_payload
from release.eligibility import require_eligible_certificate


def initialize_handout_tables(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS handouts (
            handout_id INTEGER PRIMARY KEY,
            show_id TEXT NOT NULL REFERENCES shows(show_id),
            certificate_id INTEGER NOT NULL REFERENCES certificates(certificate_id)
        )
    ''')


def handout(db, show_id, certificate_id):
    with write_transaction(db):
        certificate = require_eligible_certificate(db, show_id, certificate_id)
        payload = certificate_payload(db, certificate)
        result = db.execute(
            'INSERT INTO handouts (show_id, certificate_id) VALUES (?, ?)', (show_id, certificate_id)
        )
        return {**payload, 'handout_id': result.lastrowid}
