import sqlite3
import unicodedata
from contextlib import contextmanager


class ApiError(Exception):
    def __init__(self, code, message, status=400):
        super().__init__(message)
        self.code = code
        self.status = status


def identifier(value, field):
    if (
        not isinstance(value, str)
        or not value.strip()
        or any(unicodedata.category(char).startswith('C') for char in value)
    ):
        raise ApiError('invalid_request', f'{field} must be a nonempty text identifier')
    return value


def positive_id(value, field):
    if type(value) is not int or not 0 < value <= 2**63 - 1:
        raise ApiError('invalid_request', f'{field} must be a positive integer')
    return value


def open_database(path):
    db = sqlite3.connect(path, timeout=5, isolation_level=None)
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA foreign_keys = ON')
    return db


@contextmanager
def write_transaction(db):
    with db:
        db.execute('BEGIN IMMEDIATE')
        yield


def initialize_program_tables(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS shows (
            show_id TEXT PRIMARY KEY,
            is_open INTEGER NOT NULL CHECK (is_open IN (0, 1))
        )
    ''')


def find_show_record(db, show_id):
    return db.execute('SELECT * FROM shows WHERE show_id = ?', (show_id,)).fetchone()


def insert_show_record(db, show_id):
    db.execute('INSERT INTO shows (show_id, is_open) VALUES (?, 0)', (show_id,))


def update_show_session(db, show_id, is_open):
    db.execute('UPDATE shows SET is_open = ? WHERE show_id = ?', (is_open, show_id))
