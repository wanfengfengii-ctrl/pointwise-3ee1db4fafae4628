from dataclasses import asdict, dataclass

from program.store import ApiError, identifier


@dataclass(frozen=True)
class SwitchReceipt:
    receipt_id: int
    operation_id: str
    show_id: str
    screen_id: str
    picture_id: int

    def matches(self, screen_id, picture_id):
        return (self.screen_id, self.picture_id) == (screen_id, picture_id)

    def payload(self):
        return asdict(self)


def initialize_receipt_tables(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS switch_receipts (
            receipt_id INTEGER PRIMARY KEY,
            operation_id TEXT NOT NULL UNIQUE,
            show_id TEXT NOT NULL REFERENCES shows(show_id),
            screen_id TEXT NOT NULL,
            picture_id INTEGER NOT NULL REFERENCES frozen_frames(picture_id),
            FOREIGN KEY (show_id, screen_id) REFERENCES screen_specs(show_id, screen_id)
        )
    ''')


def find_receipt(db, operation_id):
    row = db.execute('SELECT * FROM switch_receipts WHERE operation_id = ?', (operation_id,)).fetchone()
    return SwitchReceipt(**row) if row is not None else None


def record_receipt(db, operation_id, show_id, screen_id, picture_id):
    result = db.execute('''
        INSERT INTO switch_receipts (operation_id, show_id, screen_id, picture_id)
        VALUES (?, ?, ?, ?)
    ''', (operation_id, show_id, screen_id, picture_id))
    return SwitchReceipt(result.lastrowid, operation_id, show_id, screen_id, picture_id)


def get_receipt(db, operation_id):
    identifier(operation_id, 'operation_id')
    receipt = find_receipt(db, operation_id)
    if receipt is None:
        raise ApiError('unknown_operation', 'no successful switch for this operation', 404)
    return receipt.payload()
