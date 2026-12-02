from dataclasses import asdict, dataclass

from display.current import CurrentPicture, read_current


@dataclass(frozen=True)
class PairObservation:
    pictures: tuple[CurrentPicture, CurrentPicture]

    def references(self):
        return [picture.reference() for picture in self.pictures]

    def storage(self):
        return [asdict(picture) for picture in self.pictures]

    @classmethod
    def restore(cls, values):
        first, second = values
        return cls((CurrentPicture(**first), CurrentPicture(**second)))


def observe_pair(db, show_id, screen_ids, *, after_first_read=None):
    first = read_current(db, show_id, screen_ids[0])
    if after_first_read is not None:
        after_first_read()
    second = read_current(db, show_id, screen_ids[1])
    checked_first = read_current(db, show_id, screen_ids[0])
    if first.picture_id is None or second.picture_id is None or first != checked_first:
        return None
    # The first screen held one occurrence across both reads, including the second screen's read.
    return PairObservation((first, second))


def classify_continuity(start, finish):
    if finish is None:
        return 'pending_close'
    return 'passed' if start.pictures == finish.pictures else 'invalidated'
