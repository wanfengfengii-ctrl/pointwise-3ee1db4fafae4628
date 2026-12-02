from functools import partial

from program.screens import get_screen_pair
from program.session import require_open_show
from program.store import ApiError, identifier, write_transaction
from trial.lookup import ReadingResult
from trial.observation import observe_pair
from trial.store import Reading, find_reading, insert_reading, update_reading


def _check_request(db, show_id, trial_id, screen_ids):
    original = find_reading(db, trial_id)
    if original is not None and (original.show_id, original.screen_ids) != (show_id, screen_ids):
        raise ApiError('trial_conflict', 'trial already has different parameters', 409)
    if original is not None and original.start is not None:
        return original
    require_open_show(db, show_id)
    if screen_ids != tuple(screen.screen_id for screen in get_screen_pair(db, show_id)):
        raise ApiError('wrong_screen_pair', 'use the registered screen pair in order', 409)
    return original


def open_trial(db, show_id, trial_id, screen_ids, *, observation_hook=None):
    identifier(show_id, 'show_id')
    identifier(trial_id, 'trial_id')
    if not isinstance(screen_ids, list) or len(screen_ids) != 2:
        raise ApiError('wrong_screen_pair', 'screen_ids must contain two ordered screen identifiers')
    pair = tuple(identifier(screen_id, 'screen_id') for screen_id in screen_ids)
    original = _check_request(db, show_id, trial_id, pair)
    if original is not None and original.start is not None:
        return ReadingResult(original).payload()
    hook = partial(observation_hook, 'open', trial_id) if observation_hook is not None else None
    start = observe_pair(db, show_id, pair, after_first_read=hook)
    with write_transaction(db):
        original = _check_request(db, show_id, trial_id, pair)
        if original is not None and original.start is not None:
            return ReadingResult(original).payload()
        reading = Reading(trial_id, show_id, pair, 'pending_open' if start is None else 'in_progress', start)
        if original is None:
            insert_reading(db, reading)
        elif start is not None:
            update_reading(db, reading)
        return ReadingResult(reading).payload()
