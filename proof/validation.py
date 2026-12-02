import unicodedata

from program.segments import find_segment
from program.store import ApiError, identifier


def require_show_segment(db, show_id, segment_id):
    identifier(show_id, 'show_id')
    identifier(segment_id, 'segment_id')
    segment = find_segment(db, show_id, segment_id)
    if segment is None:
        raise ApiError('unknown_segment', 'segment not found in this show', 404)
    return segment


def validate_subtitle_slots(zh, en):
    subtitles = {'zh': zh, 'en': en}
    for language, text in subtitles.items():
        if not isinstance(text, str):
            raise ApiError('invalid_subtitle', f'{language} must be text')
        if any(char not in '\r\n\t' and unicodedata.category(char).startswith('C') for char in text):
            raise ApiError('invalid_subtitle', f'{language} contains an unsupported character')
    return subtitles


def require_freezable_layouts(planned_frames):
    if not planned_frames:
        raise ApiError('empty_revision', 'revision contains no edited segments', 422)
    for segment_id, layout in planned_frames:
        if layout.overflow:
            raise ApiError('layout_overflow', f'{segment_id} overflows screen {layout.screen_id}', 422)
