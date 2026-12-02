from dataclasses import replace
from functools import partial

from program.store import write_transaction
from release.certificate import issue_certificate
from trial.lookup import ReadingResult, lookup_reading
from trial.observation import classify_continuity, observe_pair
from trial.store import update_reading


_TERMINAL = {'passed', 'invalidated'}


def close_trial(db, trial_id, *, observation_hook=None):
    original = lookup_reading(db, trial_id)
    reading = original.reading
    if reading.start is None or reading.status in _TERMINAL:
        return original.payload()
    hook = partial(observation_hook, 'close', trial_id) if observation_hook is not None else None
    finish = observe_pair(db, reading.show_id, reading.screen_ids, after_first_read=hook)
    with write_transaction(db):
        latest = lookup_reading(db, trial_id)
        reading = latest.reading
        if reading.status in _TERMINAL:
            return latest.payload()
        status = classify_continuity(reading.start, finish)
        certificate_id = None
        if status == 'passed':
            certificate = issue_certificate(db, reading)
            certificate_id = certificate.certificate_id
        decided = replace(reading, status=status, finish=finish, certificate_id=certificate_id)
        update_reading(db, decided)
        return ReadingResult(decided).payload()
