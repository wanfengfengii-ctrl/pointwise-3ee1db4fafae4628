import json
from dataclasses import dataclass
from pathlib import Path


_SAMPLE_PATH = Path(__file__).resolve().parents[1] / 'examples' / 'evening.json'


def sample_show(show_id='quartz-evening', screens=('left', 'right')):
    source = json.loads(_SAMPLE_PATH.read_text(encoding='utf-8'))
    registration = source['show']
    registration['show_id'] = show_id
    for spec, name in zip(registration['screens'], screens):
        spec['screen_id'] = name
    return registration, source['edits']


@dataclass(frozen=True)
class PreparedShow:
    show_id: str
    screens: tuple
    first_preview: dict
    last_preview: dict
    edition: dict

    def picture(self, screen_index, segment):
        return next(frame['picture_id'] for frame in self.edition['frames']
                    if frame['screen_id'] == self.screens[screen_index] and frame['segment_id'] == segment)

    def mount(self, api):
        for screen_id in self.screens:
            api.post('/install', show_id=self.show_id, screen_id=screen_id, edition_id=self.edition['edition_id'])

    def switch(self, api, screen_index, segment, operation_id):
        return api.post('/switch', screen_id=self.screens[screen_index],
                        picture_id=self.picture(screen_index, segment), operation_id=operation_id)

    def current(self, api, screen_index):
        return api.get('/current', show_id=self.show_id, screen_id=self.screens[screen_index])

    def open(self, api, trial_id):
        return api.post('/trials/open', show_id=self.show_id, trial_id=trial_id, screen_ids=list(self.screens))


def prepare(api, show_id='quartz-evening', screens=('left', 'right')):
    registration, edits = sample_show(show_id, screens)
    api.post('/shows', **registration)
    first, last = [api.post('/preview', show_id=show_id, **edit) for edit in edits]
    edition = api.post('/freeze', show_id=show_id, revision_id=last['revision_id'])
    return PreparedShow(show_id, screens, first, last, edition)


def live_show(api, show_id='quartz-evening', screens=('left', 'right')):
    show = prepare(api, show_id, screens)
    show.mount(api)
    show.switch(api, 0, 'intro', f'{show_id}-first-left')
    show.switch(api, 1, 'intro', f'{show_id}-first-right')
    return show


def picture_ids(pictures):
    return [picture['picture_id'] for picture in pictures]


def cell_rows(layout):
    return [line['cells'] for slot in layout['slots'] for line in slot['lines']]
