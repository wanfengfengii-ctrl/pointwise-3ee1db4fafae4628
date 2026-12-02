import unicodedata
from dataclasses import dataclass


@dataclass(frozen=True)
class ScreenLayout:
    screen_id: str
    columns: int
    max_lines: int
    slots: list
    line_count: int
    horizontal_overflow: bool
    vertical_overflow: bool

    @property
    def overflow(self):
        return self.horizontal_overflow or self.vertical_overflow

    def payload(self):
        return {
            'screen_id': self.screen_id,
            'columns': self.columns,
            'max_lines': self.max_lines,
            'slots': self.slots,
            'line_count': self.line_count,
            'horizontal_overflow': self.horizontal_overflow,
            'vertical_overflow': self.vertical_overflow,
            'overflow': self.overflow,
        }


def cell_width(char):
    if unicodedata.category(char).startswith('M'):
        return 1
    return 2 if unicodedata.east_asian_width(char) in {'W', 'F'} else 1


def _units(paragraph):
    parts = []
    width = 0
    for char in paragraph:
        if parts and unicodedata.category(char).startswith('M'):
            parts.append(char)
            continue
        if parts:
            yield ''.join(parts), width
        parts = [char]
        width = cell_width(char)
    if parts:
        yield ''.join(parts), width


def wrap_slot(text, columns):
    normalized = text.replace('\r\n', '\n').replace('\r', '\n').replace('\t', ' ')
    rows = []
    for paragraph in normalized.split('\n'):
        chunks = []
        used = 0
        for unit, width in _units(paragraph):
            if chunks and used + width > columns:
                rows.append({'text': ''.join(chunks), 'cells': used})
                chunks = []
                used = 0
            chunks.append(unit)
            used += width
        rows.append({'text': ''.join(chunks), 'cells': used})
    return rows


def layout_screen(spec, subtitles):
    slots = [
        {'language': language, 'lines': wrap_slot(subtitles[language], spec.columns)}
        for language in ('zh', 'en')
    ]
    lines = [line for slot in slots for line in slot['lines']]
    return ScreenLayout(
        spec.screen_id, spec.columns, spec.max_lines, slots, len(lines),
        any(line['cells'] > spec.columns for line in lines), len(lines) > spec.max_lines,
    )
