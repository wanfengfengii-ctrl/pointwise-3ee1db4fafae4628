from dataclasses import asdict

from display.screen_sync import push_show
from program.role import ScreenLinkError, is_screen_role, screen_url
from program.screens import get_screen_pair, register_screen_pair, validate_screen_pair
from program.segments import insert_segments, list_segments, validate_segment_order
from program.session import close_session, open_session
from program.shared import (register_shared_link, shared_screen_of,
                            validate_shared_registration)
from program.store import ApiError, find_show_record, identifier, insert_show_record, write_transaction


def create_show(db, show_id, segments, screens, shared_screen_id=None):
    identifier(show_id, 'show_id')
    ordered = validate_segment_order(segments)
    pair = validate_screen_pair(screens)
    if shared_screen_id is not None and not isinstance(shared_screen_id, str):
        raise ApiError('invalid_request', 'shared_screen_id must be text')
    if shared_screen_id is not None:
        identifier(shared_screen_id, 'shared_screen_id')
    with write_transaction(db):
        if find_show_record(db, show_id) is not None:
            raise ApiError('show_exists', 'show already exists', 409)
        shared_position = None
        if shared_screen_id is not None:
            shared_position = validate_shared_registration(db, show_id, pair, shared_screen_id)
        insert_show_record(db, show_id)
        insert_segments(db, show_id, ordered)
        register_screen_pair(db, show_id, pair)
        if shared_screen_id is not None:
            register_shared_link(db, show_id, shared_screen_id, shared_position)
        open_session(db, show_id)
        result = get_show(db, show_id)
    if not is_screen_role() and screen_url() is not None:
        try:
            push_show(
                show_id, True,
                [segment.segment_id for segment in list_segments(db, show_id)],
                [asdict(spec) for spec in pair],
                shared_screen_id=shared_screen_id,
            )
        except ScreenLinkError as error:
            raise ApiError(error.code, str(error), error.status)
    return result


def get_show(db, show_id):
    identifier(show_id, 'show_id')
    show = find_show_record(db, show_id)
    if show is None:
        raise ApiError('unknown_show', 'show not found', 404)
    result = {
        'show_id': show_id,
        'is_open': bool(show['is_open']),
        'segments': [segment.segment_id for segment in list_segments(db, show_id)],
        'screens': [asdict(screen) for screen in get_screen_pair(db, show_id)],
    }
    shared = shared_screen_of(db, show_id)
    if shared is not None:
        result['shared_screen_id'] = shared
    return result


def reopen_show(db, show_id):
    identifier(show_id, 'show_id')
    with write_transaction(db):
        open_session(db, show_id)
        result = get_show(db, show_id)
    _push_session(db, show_id, True)
    return result


def end_show(db, show_id):
    identifier(show_id, 'show_id')
    with write_transaction(db):
        close_session(db, show_id)
        result = get_show(db, show_id)
    _push_session(db, show_id, False)
    return result


def _push_session(db, show_id, is_open):
    if is_screen_role() or screen_url() is None:
        return
    from display.screen_sync import push_session
    from program.role import ScreenLinkError
    try:
        push_session(show_id, is_open)
    except ScreenLinkError as error:
        raise ApiError(error.code, str(error), error.status)
