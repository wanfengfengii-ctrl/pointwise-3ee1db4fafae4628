from release.certificate import read_certificate
from trial.lookup import lookup_reading


def lookup(db, trial_id):
    result = lookup_reading(db, trial_id).payload()
    if 'certificate_id' in result:
        result['certificate'] = read_certificate(db, result['certificate_id'])
    return result
