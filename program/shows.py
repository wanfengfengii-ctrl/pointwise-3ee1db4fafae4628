from dataclasses import asdict

from program.screens import get_screen_pair, register_screen_pair, validate_screen_pair
from program.segments import insert_segments, list_segments, validate_segment_order
from program.session import close_session, open_session
from program.store import ApiError, find_show_record, identifier, insert_show_record, write_transaction


def create_show(db, show_id, segments, screens):
    identifier(show_id, 'show_id')
    ordered = validate_segment_order(segments)
    pair = validate_screen_pair(screens)
    with write_transaction(db):
        if find_show_record(db, show_id) is not None:
            raise ApiError('show_exists', 'show already exists', 409)
        insert_show_record(db, show_id)
        insert_segments(db, show_id, ordered)
        register_screen_pair(db, show_id, pair)
        open_session(db, show_id)
        return get_show(db, show_id)


def get_show(db, show_id):
    identifier(show_id, 'show_id')
    show = find_show_record(db, show_id)
    if show is None:
        raise ApiError('unknown_show', 'show not found', 404)
    return {
        'show_id': show_id,
        'is_open': bool(show['is_open']),
        'segments': [segment.segment_id for segment in list_segments(db, show_id)],
        'screens': [asdict(screen) for screen in get_screen_pair(db, show_id)],
    }


def reopen_show(db, show_id):
    identifier(show_id, 'show_id')
    with write_transaction(db):
        open_session(db, show_id)
        return get_show(db, show_id)


def end_show(db, show_id):
    identifier(show_id, 'show_id')
    with write_transaction(db):
        close_session(db, show_id)
        return get_show(db, show_id)
