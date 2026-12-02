"""Screen-controller first-display logic for a controlled shared screen."""
from display.grants import verify_grant
from display.receipts import find_receipt, record_receipt
from display.store import load_installation, write_actual
from program.store import ApiError, identifier, positive_id, write_transaction
from proof.frames import get_frozen_frame


def shared_switch(db, show_id, screen_id, grant, picture_id, operation_id):
    identifier(show_id, 'show_id')
    identifier(screen_id, 'screen_id')
    identifier(operation_id, 'operation_id')
    positive_id(picture_id, 'picture_id')
    with write_transaction(db):
        original = find_receipt(db, operation_id)
        if original is not None:
            if (original.screen_id, original.picture_id, original.show_id) != (
                screen_id, picture_id, show_id
            ):
                raise ApiError('operation_conflict',
                               'operation already has different parameters', 409)
            return original.payload()
        verify_grant(db, screen_id, show_id, grant)
        show = db.execute('SELECT is_open FROM shows WHERE show_id = ?', (show_id,)).fetchone()
        if show is None:
            raise ApiError('unknown_show', 'show not found', 404)
        if not show['is_open']:
            raise ApiError('show_closed', 'the show is closed', 409)
        installation = load_installation(db, show_id, screen_id)
        if installation is None:
            raise ApiError('screen_uninstalled', 'screen has no installed edition', 409)
        frame = get_frozen_frame(db, picture_id)
        if frame is None or (frame.show_id, frame.screen_id, frame.edition_id) != (
            show_id, screen_id, installation['edition_id']
        ):
            raise ApiError('picture_not_installed',
                           'picture is outside this screen installation', 409)
        write_actual(db, show_id, screen_id, picture_id)
        return record_receipt(db, operation_id, show_id, screen_id, picture_id).payload()
