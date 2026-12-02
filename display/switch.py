from display.receipts import find_receipt, record_receipt
from display.store import load_installation, write_actual
from program.session import resolve_active_screen
from program.shared import is_controlled_screen
from program.store import ApiError, identifier, positive_id, write_transaction
from proof.frames import get_frozen_frame


def switch(db, screen_id, picture_id, operation_id):
    identifier(screen_id, 'screen_id')
    identifier(operation_id, 'operation_id')
    positive_id(picture_id, 'picture_id')
    with write_transaction(db):
        original = find_receipt(db, operation_id)
        if original is not None:
            if not original.matches(screen_id, picture_id):
                raise ApiError('operation_conflict', 'operation already has different parameters', 409)
            return original.payload()
        if is_controlled_screen(db, screen_id):
            # New first displays on a controlled shared screen require a grant
            # through the screen-controller endpoint; legacy receipts still replay.
            raise ApiError('grant_required',
                           'controlled shared screen needs an effective grant', 409)
        show_id = resolve_active_screen(db, screen_id)
        installation = load_installation(db, show_id, screen_id)
        if installation is None:
            raise ApiError('screen_uninstalled', 'screen has no installed edition', 409)
        frame = get_frozen_frame(db, picture_id)
        if frame is None or (frame.show_id, frame.screen_id, frame.edition_id) != (
            show_id, screen_id, installation['edition_id']
        ):
            raise ApiError('picture_not_installed', 'picture is outside this screen installation', 409)
        write_actual(db, show_id, screen_id, picture_id)
        return record_receipt(db, operation_id, show_id, screen_id, picture_id).payload()
