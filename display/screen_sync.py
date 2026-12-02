"""Internal synchronization between the central service and the screen controller.

Sync endpoints live only on screen-controller processes and accept replicated
business state with idempotent upserts. ``request_handoff`` is the central-side
call that asks the screen controller to rotate a shared screen's holder.
"""
from display.grants import bootstrap_holder, handoff
from program.role import is_screen_role
from program.store import ApiError, identifier, positive_id, write_transaction
from proof.frames import FrozenFrame


def require_screen_role():
    if not is_screen_role():
        raise ApiError('unknown_route', 'route not found', 404)


def sync_show(db, show_id, is_open, segments, screens, shared_screen_id=None):
    require_screen_role()
    identifier(show_id, 'show_id')
    if not isinstance(segments, list) or not segments:
        raise ApiError('invalid_segments', 'segments must be a nonempty ordered array')
    if not isinstance(screens, list) or len(screens) != 2:
        raise ApiError('invalid_screen_pair', 'exactly two screen specifications are required')
    shared_position = None
    if shared_screen_id is not None:
        identifier(shared_screen_id, 'shared_screen_id')
    with write_transaction(db):
        db.execute('''
            INSERT INTO shows (show_id, is_open) VALUES (?, ?)
            ON CONFLICT (show_id) DO UPDATE SET is_open = excluded.is_open
        ''', (show_id, 1 if is_open else 0))
        for position, segment_id in enumerate(segments):
            identifier(segment_id, 'segment_id')
            db.execute('''
                INSERT INTO program_segments VALUES (?, ?, ?)
                ON CONFLICT (show_id, segment_id) DO UPDATE SET position = excluded.position
            ''', (show_id, segment_id, position))
        for position, spec in enumerate(screens):
            if not isinstance(spec, dict) or spec.keys() != {'screen_id', 'columns', 'max_lines'}:
                raise ApiError('invalid_screen_pair',
                               'each screen requires screen_id, columns and max_lines')
            screen_id = identifier(spec['screen_id'], 'screen_id')
            columns = positive_id(spec['columns'], 'columns')
            max_lines = positive_id(spec['max_lines'], 'max_lines')
            db.execute('''
                INSERT INTO screen_specs VALUES (?, ?, ?, ?, ?)
                ON CONFLICT (show_id, screen_id) DO UPDATE SET
                    position = excluded.position,
                    columns = excluded.columns,
                    max_lines = excluded.max_lines
            ''', (show_id, screen_id, position, columns, max_lines))
            if shared_screen_id is not None and screen_id == shared_screen_id:
                shared_position = position
        if shared_screen_id is not None:
            if shared_position is None:
                raise ApiError('invalid_shared_screen',
                               'shared_screen_id must identify one of the two screens')
            db.execute('''
                INSERT INTO shared_screen_links VALUES (?, ?, ?)
                ON CONFLICT (shared_screen_id, show_id) DO UPDATE SET
                    screen_position = excluded.screen_position
            ''', (shared_screen_id, show_id, shared_position))
            bootstrap_holder(db, shared_screen_id, show_id)
    return {'synced': 'show', 'show_id': show_id}


def sync_frame(db, picture_id, edition_id, show_id, screen_id, segment_id, layout):
    require_screen_role()
    positive_id(picture_id, 'picture_id')
    positive_id(edition_id, 'edition_id')
    identifier(show_id, 'show_id')
    identifier(screen_id, 'screen_id')
    identifier(segment_id, 'segment_id')
    if not isinstance(layout, dict):
        raise ApiError('invalid_request', 'layout must be an object')
    import json
    with write_transaction(db):
        db.execute('''
            INSERT INTO editions (edition_id, show_id, revision_id)
            VALUES (?, ?, 0)
            ON CONFLICT (edition_id) DO NOTHING
        ''', (edition_id, show_id))
        db.execute('''
            INSERT INTO frozen_frames
                (picture_id, edition_id, show_id, screen_id, segment_id, layout_json)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT (picture_id) DO NOTHING
        ''', (picture_id, edition_id, show_id, screen_id, segment_id,
              json.dumps(layout, ensure_ascii=False)))
    return {'synced': 'frame', 'picture_id': picture_id}


def sync_installation(db, show_id, screen_id, edition_id):
    require_screen_role()
    identifier(show_id, 'show_id')
    identifier(screen_id, 'screen_id')
    positive_id(edition_id, 'edition_id')
    with write_transaction(db):
        db.execute('''
            INSERT INTO installations VALUES (?, ?, ?)
            ON CONFLICT (show_id, screen_id) DO UPDATE SET edition_id = excluded.edition_id
        ''', (show_id, screen_id, edition_id))
        db.execute('''
            INSERT INTO display_actual (show_id, screen_id, picture_id, occurrence)
            VALUES (?, ?, NULL, 0)
            ON CONFLICT (show_id, screen_id) DO NOTHING
        ''', (show_id, screen_id))
    return {'synced': 'installation', 'show_id': show_id, 'screen_id': screen_id}


def sync_session(db, show_id, is_open):
    require_screen_role()
    identifier(show_id, 'show_id')
    with write_transaction(db):
        result = db.execute('SELECT 1 FROM shows WHERE show_id = ?', (show_id,)).fetchone()
        if result is None:
            raise ApiError('unknown_show', 'show not found', 404)
        db.execute('UPDATE shows SET is_open = ? WHERE show_id = ?',
                   (1 if is_open else 0, show_id))
    return {'synced': 'session', 'show_id': show_id, 'is_open': bool(is_open)}


def receive_handoff(db, loan_id, from_show_id, to_show_id, screen_id):
    require_screen_role()
    for field, value in (('loan_id', loan_id), ('from_show_id', from_show_id),
                         ('to_show_id', to_show_id), ('screen_id', screen_id)):
        identifier(value, field)
    return handoff(db, {
        'loan_id': loan_id,
        'from_show_id': from_show_id,
        'to_show_id': to_show_id,
        'screen_id': screen_id,
    })


def request_handoff(loan):
    from program.link import post
    return post('/internal/handoff', {
        'loan_id': loan.loan_id,
        'from_show_id': loan.from_show_id,
        'to_show_id': loan.to_show_id,
        'screen_id': loan.screen_id,
    })


def push_show(show_id, is_open, segments, screens, shared_screen_id=None):
    from program.link import post
    return post('/internal/sync/show', {
        'show_id': show_id,
        'is_open': bool(is_open),
        'segments': segments,
        'screens': screens,
        'shared_screen_id': shared_screen_id,
    })


def push_session(show_id, is_open):
    from program.link import post
    return post('/internal/sync/session', {
        'show_id': show_id, 'is_open': bool(is_open),
    })


def push_installation(show_id, screen_id, edition_id, frames):
    from program.link import post
    for frame in frames:
        if isinstance(frame, FrozenFrame):
            payload = frame.payload()
        else:
            payload = frame
        post('/internal/sync/frame', {
            'picture_id': payload['picture_id'],
            'edition_id': payload['edition_id'],
            'show_id': payload['show_id'],
            'screen_id': payload['screen_id'],
            'segment_id': payload['segment_id'],
            'layout': payload['layout'],
        })
    return post('/internal/sync/installation', {
        'show_id': show_id,
        'screen_id': screen_id,
        'edition_id': edition_id,
    })


def reconcile_loan(db, loan):
    """Re-push every piece of shared-screen state a handoff depends on.

    Idempotent by construction, so calling it before each handoff heals any
    show/frame/installation push lost to an earlier link outage.
    """
    from dataclasses import asdict

    from program.screens import get_screen_pair
    from program.segments import list_segments
    from program.shared import shared_screen_of
    from proof.frames import list_edition_frames
    from display.store import load_installation

    for show_id in (loan.from_show_id, loan.to_show_id):
        show = db.execute('SELECT is_open FROM shows WHERE show_id = ?',
                          (show_id,)).fetchone()
        if show is None:
            raise ApiError('unknown_show', 'show not found', 404)
        pair = get_screen_pair(db, show_id)
        push_show(
            show_id, bool(show['is_open']),
            [segment.segment_id for segment in list_segments(db, show_id)],
            [asdict(spec) for spec in pair],
            shared_screen_id=shared_screen_of(db, show_id),
        )
        for spec in pair:
            installation = load_installation(db, show_id, spec.screen_id)
            if installation is None:
                continue
            frames = list_edition_frames(db, installation['edition_id'], spec.screen_id)
            push_installation(show_id, spec.screen_id,
                              installation['edition_id'],
                              [asdict(frame) for frame in frames])
