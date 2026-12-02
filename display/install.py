from display.store import load_installation, write_actual, write_installation
from program.session import require_operating_screen
from program.store import ApiError, identifier, positive_id, write_transaction
from proof.frames import list_edition_frames
from proof.freeze import find_edition


def install(db, show_id, screen_id, edition_id):
    identifier(show_id, 'show_id')
    identifier(screen_id, 'screen_id')
    positive_id(edition_id, 'edition_id')
    with write_transaction(db):
        require_operating_screen(db, show_id, screen_id)
        edition = find_edition(db, edition_id)
        if edition is None:
            raise ApiError('unknown_edition', 'frozen edition not found', 404)
        if edition['show_id'] != show_id:
            raise ApiError('wrong_show', 'edition belongs to another show', 409)
        pictures = list_edition_frames(db, edition_id, screen_id)
        if not pictures:
            raise ApiError('no_screen_frames', 'edition has no pictures for this screen', 409)
        old = load_installation(db, show_id, screen_id)
        write_installation(db, show_id, screen_id, edition_id)
        if old is not None and old['edition_id'] != edition_id:
            write_actual(db, show_id, screen_id, None)
        return {'show_id': show_id, 'screen_id': screen_id, 'edition_id': edition_id,
                'picture_ids': [picture.picture_id for picture in pictures]}
