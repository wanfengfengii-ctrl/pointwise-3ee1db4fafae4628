from program.screens import find_screen_registrations, get_screen_pair
from program.shared import find_shared_links
from program.store import ApiError, find_show_record, update_show_session


def _require_show(db, show_id):
    show = find_show_record(db, show_id)
    if show is None:
        raise ApiError('unknown_show', 'show not found', 404)
    return show


def _screen_open_for_other_show(db, show_id, screen_id):
    """Whether screen_id is active in a show other than show_id, honoring shared boundaries."""
    for registration in find_screen_registrations(db, screen_id):
        if registration['show_id'] == show_id or not registration['is_open']:
            continue
        shared = find_shared_links(db, screen_id)
        shared_shows = {row['show_id'] for row in shared}
        if shared_shows and {show_id, registration['show_id']} <= shared_shows and len(shared_shows) <= 2:
            # The two shows explicitly share this screen; they may be open together.
            continue
        return True
    return False


def open_session(db, show_id):
    show = _require_show(db, show_id)
    if show['is_open']:
        return
    for spec in get_screen_pair(db, show_id):
        if _screen_open_for_other_show(db, show_id, spec.screen_id):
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
    active = [registration for registration in registrations if registration['is_open']]
    if not active:
        raise ApiError('screen_inactive', 'screen has no active show', 409)
    if len(active) == 1:
        return active[0]['show_id']
    raise ApiError('screen_shared', 'shared screen is active in more than one show', 409)


def require_operating_screen(db, show_id, screen_id):
    require_open_show(db, show_id)
    if not any(spec.screen_id == screen_id for spec in get_screen_pair(db, show_id)):
        raise ApiError('wrong_screen', 'screen is not registered in this show', 409)
