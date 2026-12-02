from dataclasses import dataclass

from display.store import load_actual
from program.session import require_operating_screen
from program.store import identifier
from proof.frames import get_frozen_frame


@dataclass(frozen=True)
class CurrentPicture:
    show_id: str
    screen_id: str
    edition_id: int | None
    picture_id: int | None
    occurrence: int

    def reference(self):
        return {'screen_id': self.screen_id, 'picture_id': self.picture_id}


def read_current(db, show_id, screen_id):
    row = load_actual(db, show_id, screen_id)
    if row is None:
        return CurrentPicture(show_id, screen_id, None, None, 0)
    return CurrentPicture(show_id, screen_id, **row)


def current_payload(db, show_id, screen_id):
    identifier(show_id, 'show_id')
    identifier(screen_id, 'screen_id')
    require_operating_screen(db, show_id, screen_id)
    current = read_current(db, show_id, screen_id)
    picture = get_frozen_frame(db, current.picture_id) if current.picture_id is not None else None
    return {'show_id': show_id, 'screen_id': screen_id, 'edition_id': current.edition_id,
            'picture': picture.payload() if picture is not None else None}
