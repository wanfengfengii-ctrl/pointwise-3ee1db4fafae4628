from program.screens import find_screen_registrations, get_screen_pair
from program.store import ApiError, find_show_record, update_show_session


def _require_show(db, show_id):
    show = find_show_record(db, show_id)
    if show is None:
        raise ApiError('unknown_show', 'show not found', 404)
    return show


def open_session(db, show_id):
    show = _require_show(db, show_id)
    if show['is_open']:
        return
    for spec in get_screen_pair(db, show_id):
        if any(row['is_open'] for row in find_screen_registrations(db, spec.screen_id)):
            raise ApiError('screen_in_use', 'screen is active in another show', 409)
    update_show_session(db, show_id, True)


def close_session(db, show_id):
    show = _require_show(db, show_id)
    if show['is_open']:
        update_show_session(db, show_id, False)


def require_open_show(db, show_id):
    if not _require_show(db, show_id)['is_open']:
        raise ApiError('show_closed', 'the show is closed', 409)


def resolve_active_screen(db, screen_id):
    registrations = find_screen_registrations(db, screen_id)
    if not registrations:
        raise ApiError('unknown_screen', 'screen not found', 404)
    for registration in registrations:
        if registration['is_open']:
            return registration['show_id']
    raise ApiError('screen_inactive', 'screen has no active show', 409)


def require_operating_screen(db, show_id, screen_id):
    require_open_show(db, show_id)
    if not any(spec.screen_id == screen_id for spec in get_screen_pair(db, show_id)):
        raise ApiError('wrong_screen', 'screen is not registered in this show', 409)
