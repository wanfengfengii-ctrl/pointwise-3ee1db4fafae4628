from program.shows import get_show
from program.store import ApiError, positive_id
from release.certificate import get_certificate


def require_eligible_certificate(db, show_id, certificate_id):
    get_show(db, show_id)
    positive_id(certificate_id, 'certificate_id')
    certificate = get_certificate(db, certificate_id)
    if certificate is None:
        raise ApiError('unknown_certificate', 'certificate not found', 404)
    if certificate.show_id != show_id:
        raise ApiError('wrong_show', 'certificate belongs to another show', 409)
    return certificate
