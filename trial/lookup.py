from dataclasses import dataclass

from program.store import ApiError, identifier
from trial.store import Reading, find_reading


@dataclass(frozen=True)
class ReadingResult:
    reading: Reading

    def payload(self):
        reading = self.reading
        result = {'trial_id': reading.trial_id, 'show_id': reading.show_id,
                  'screen_ids': list(reading.screen_ids), 'status': reading.status}
        if reading.status in {'pending_open', 'pending_close'}:
            result['status'] = 'pending'
            result['phase'] = 'open' if reading.status == 'pending_open' else 'close'
        if reading.start is not None:
            result['pictures'] = reading.start.references()
        if reading.finish is not None:
            result['end_pictures'] = reading.finish.references()
        if reading.certificate_id is not None:
            result['certificate_id'] = reading.certificate_id
        return result


def lookup_reading(db, trial_id):
    identifier(trial_id, 'trial_id')
    reading = find_reading(db, trial_id)
    if reading is None:
        raise ApiError('unknown_trial', 'trial not found', 404)
    return ReadingResult(reading)
