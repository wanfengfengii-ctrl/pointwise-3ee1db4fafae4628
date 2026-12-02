def initialize_display_tables(db, screen_role=False):
    db.execute('''
        CREATE TABLE IF NOT EXISTS installations (
            show_id TEXT NOT NULL,
            screen_id TEXT NOT NULL,
            edition_id INTEGER NOT NULL REFERENCES editions(edition_id),
            PRIMARY KEY (show_id, screen_id),
            FOREIGN KEY (show_id, screen_id) REFERENCES screen_specs(show_id, screen_id)
        )
    ''')
    db.execute('''
        CREATE TABLE IF NOT EXISTS display_actual (
            show_id TEXT NOT NULL,
            screen_id TEXT NOT NULL,
            picture_id INTEGER REFERENCES frozen_frames(picture_id),
            occurrence INTEGER NOT NULL CHECK (occurrence >= 0),
            PRIMARY KEY (show_id, screen_id),
            FOREIGN KEY (show_id, screen_id) REFERENCES installations(show_id, screen_id)
        )
    ''')
    if not screen_role:
        db.execute('''
            CREATE TRIGGER IF NOT EXISTS withdraw_actual_on_close
            AFTER UPDATE OF is_open ON shows
            WHEN OLD.is_open = 1 AND NEW.is_open = 0
            BEGIN
                UPDATE display_actual SET picture_id = NULL, occurrence = occurrence + 1
                WHERE show_id = NEW.show_id AND picture_id IS NOT NULL;
            END
        ''')


def load_installation(db, show_id, screen_id):
    return db.execute(
        'SELECT * FROM installations WHERE show_id = ? AND screen_id = ?', (show_id, screen_id)
    ).fetchone()


def write_installation(db, show_id, screen_id, edition_id):
    db.execute('''
        INSERT INTO installations VALUES (?, ?, ?)
        ON CONFLICT (show_id, screen_id) DO UPDATE SET edition_id = excluded.edition_id
    ''', (show_id, screen_id, edition_id))


def load_actual(db, show_id, screen_id):
    return db.execute('''
        SELECT i.edition_id, a.picture_id, COALESCE(a.occurrence, 0) AS occurrence
        FROM installations AS i
        JOIN shows AS s ON s.show_id = i.show_id
        LEFT JOIN display_actual AS a USING (show_id, screen_id)
        WHERE i.show_id = ? AND i.screen_id = ? AND s.is_open = 1
    ''', (show_id, screen_id)).fetchone()


def write_actual(db, show_id, screen_id, picture_id):
    db.execute('''
        INSERT INTO display_actual VALUES (?, ?, ?, (? IS NOT NULL))
        ON CONFLICT (show_id, screen_id) DO UPDATE
        SET picture_id = excluded.picture_id, occurrence = display_actual.occurrence + 1
        WHERE display_actual.picture_id IS NOT excluded.picture_id
    ''', (show_id, screen_id, picture_id, picture_id))
