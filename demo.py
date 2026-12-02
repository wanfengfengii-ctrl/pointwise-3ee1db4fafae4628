import json
import tempfile
import unicodedata
from pathlib import Path

from tests.fixtures import cell_rows, live_show, picture_ids, sample_show
from tests.support import running_service


def main():
    registration, edits = sample_show()
    with tempfile.TemporaryDirectory() as directory:
        db_path = Path(directory) / 'demo.sqlite3'
        with running_service(db_path) as api:
            show = live_show(api)
            started = show.open(api, 'opening-read')
            ended = api.post('/trials/close', trial_id='opening-read')
            assert ended['status'] == 'passed', ended
            assert started['pictures'] == ended['end_pictures'], ended
            certificate = ended['certificate_id']
            first_history = api.get('/trials', trial_id='opening-read')
            returned = show.open(api, 'return-read')
            show.switch(api, 1, 'film', 'demo-right-film')
            assert show.current(api, 1)['picture']['picture_id'] == show.picture(1, 'film')
            show.switch(api, 1, 'intro', 'demo-right-return')
            rejected = api.post('/trials/close', trial_id='return-read')
            assert rejected['status'] == 'invalidated' and 'certificate_id' not in rejected, rejected
            assert rejected['end_pictures'] == returned['pictures'], rejected
        with running_service(db_path) as api:
            assert api.get('/trials', trial_id='opening-read') == first_history
            given = api.post('/handout', show_id=show.show_id, certificate_id=certificate)
            assert given['pictures'] == first_history['certificate']['pictures'], given
            assert picture_ids(given['pictures']) == picture_ids(started['pictures']), given
    expected = [[5, 0], [3, 2, 0]]
    widths = [cell_rows(layout) for layout in show.first_preview['layouts']]
    held_widths = [cell_rows(frame['layout']) for frame in given['pictures']]
    held_text = [[line['text'] for slot in frame['layout']['slots'] for line in slot['lines']]
                 for frame in given['pictures']]
    expected_text = [['甲A乙', ''], ['甲A', '乙', '']]
    assert widths == expected, widths
    assert held_widths == expected and held_text == expected_text, given
    scenario = {
        'case_id': 'v1.mixed_cell_width',
        'input': {'screens': registration['screens'], 'edit': edits[0], 'unicode': unicodedata.unidata_version},
        'expected': expected,
        'actual': widths,
        'downstream_expected': {'lines': expected_text, 'cells': expected},
        'downstream_actual': {'lines': held_text, 'cells': held_widths},
        'code_paths': ['proof/layout.py', 'proof/freeze.py', 'display/switch.py',
                       'trial/closing.py', 'release/handout.py'],
        'oracle': '甲和乙各两格，A 一格；六格屏放在一行，四格屏在乙之前折行；英文空槽占一行。',
    }
    print('POINTWISE_SCENARIO ' + json.dumps(scenario, ensure_ascii=False, separators=(',', ':')))
    print(json.dumps({'stable_trial': ended, 'return_trial': rejected, 'handout': given}, ensure_ascii=False))


if __name__ == '__main__':
    main()
