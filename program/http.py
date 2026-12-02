import argparse
import json
import os
import sqlite3
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

from display.current import current_payload
from display.grants import grant_for, initialize_grant_tables
from display.install import install
from display.receipts import get_receipt, initialize_receipt_tables
from display.screen_sync import (receive_handoff, sync_frame, sync_installation,
                                 sync_session, sync_show)
from display.shared_switch import shared_switch
from display.store import initialize_display_tables
from display.switch import switch
from program.loans import (initialize_loan_tables, query_loan, register_loan,
                           transfer_loan)
from program.role import PendingApiError, ROLE_SCREEN, current_role
from program.screens import initialize_screen_tables
from program.segments import initialize_segment_tables
from program.shows import create_show, end_show, get_show, reopen_show
from program.shared import initialize_shared_tables
from program.store import ApiError, initialize_program_tables, open_database, write_transaction
from proof.drafts import get_draft, initialize_draft_tables, preview
from proof.frames import initialize_frame_tables
from proof.freeze import freeze, get_edition, initialize_edition_tables
from release.certificate import initialize_certificate_tables, read_certificate
from release.handout import handout, initialize_handout_tables
from release.history import lookup
from trial.closing import close_trial
from trial.opening import open_trial
from trial.store import initialize_trial_tables


_MAX_BODY = 128 * 1024

# Ordinary festival endpoints are served by both processes against their own
# databases. The central service additionally owns the loan orchestration,
# while the screen controller owns grants, controlled switches and sync/handoff.
_SHARED_ROUTES = {
    ('POST', '/shows'): (create_show, ('show_id', 'segments', 'screens')),
    ('GET', '/shows'): (get_show, ('show_id',)),
    ('POST', '/shows/open'): (reopen_show, ('show_id',)),
    ('POST', '/shows/close'): (end_show, ('show_id',)),
    ('POST', '/preview'): (preview, ('show_id', 'segment_id', 'zh', 'en')),
    ('GET', '/drafts'): (get_draft, ('revision_id',)),
    ('POST', '/freeze'): (freeze, ('show_id', 'revision_id')),
    ('GET', '/editions'): (get_edition, ('edition_id',)),
    ('POST', '/install'): (install, ('show_id', 'screen_id', 'edition_id')),
    ('GET', '/current'): (current_payload, ('show_id', 'screen_id')),
    ('GET', '/receipts'): (get_receipt, ('operation_id',)),
    ('POST', '/trials/open'): (open_trial, ('show_id', 'trial_id', 'screen_ids')),
    ('POST', '/trials/close'): (close_trial, ('trial_id',)),
    ('GET', '/trials'): (lookup, ('trial_id',)),
    ('GET', '/certificates'): (read_certificate, ('certificate_id',)),
    ('POST', '/handout'): (handout, ('show_id', 'certificate_id')),
}
_CONTROL_ROUTES = {
    **_SHARED_ROUTES,
    ('POST', '/switch'): (switch, ('screen_id', 'picture_id', 'operation_id')),
    ('POST', '/screen-loans'): (
        register_loan, ('loan_id', 'from_show_id', 'to_show_id', 'screen_id')),
    ('POST', '/screen-loans/transfer'): (transfer_loan, ('loan_id',)),
    ('GET', '/screen-loans'): (query_loan, ('loan_id',)),
}
_SCREEN_ROUTES = {
    **_SHARED_ROUTES,
    ('POST', '/switch'): (
        shared_switch,
        ('show_id', 'screen_id', 'grant', 'picture_id', 'operation_id'),
    ),
    ('GET', '/screen-grant'): (grant_for, ('show_id', 'screen_id')),
    ('POST', '/internal/sync/show'): (
        sync_show, ('show_id', 'is_open', 'segments', 'screens')),
    ('POST', '/internal/sync/frame'): (
        sync_frame,
        ('picture_id', 'edition_id', 'show_id', 'screen_id', 'segment_id', 'layout')),
    ('POST', '/internal/sync/installation'): (
        sync_installation, ('show_id', 'screen_id', 'edition_id')),
    ('POST', '/internal/sync/session'): (sync_session, ('show_id', 'is_open')),
    ('POST', '/internal/handoff'): (
        receive_handoff, ('loan_id', 'from_show_id', 'to_show_id', 'screen_id')),
}
_ROUTES = {
    'control': _CONTROL_ROUTES,
    'screen': _SCREEN_ROUTES,
}
_OPTIONAL_FIELDS = {
    ('POST', '/shows'): {'shared_screen_id'},
    ('POST', '/internal/sync/show'): {'shared_screen_id'},
}


def _initializers(screen_role):
    # The screen process still serves the ordinary festival API for its own
    # database (e.g. fixtures creating shows directly), so every table exists.
    # Role-specific changes: no close-withdrawal trigger, editions without the
    # drafts foreign key, plus the grant/loan tables.
    return (
        initialize_program_tables, initialize_segment_tables, initialize_screen_tables,
        initialize_draft_tables, initialize_edition_tables, initialize_frame_tables,
        initialize_display_tables, initialize_receipt_tables, initialize_trial_tables,
        initialize_certificate_tables, initialize_handout_tables,
        initialize_shared_tables, initialize_loan_tables, initialize_grant_tables,
    )


def initialize_service(db_path):
    screen_role = current_role() == ROLE_SCREEN
    with closing(open_database(db_path)) as db:
        db.execute('PRAGMA journal_mode = WAL').fetchone()
        with write_transaction(db):
            for initialize in _initializers(screen_role):
                if initialize in (initialize_display_tables, initialize_edition_tables):
                    initialize(db, screen_role=screen_role)
                else:
                    initialize(db)


def dispatch_request(db, method, path, fields, *, observation_hook=None):
    role = current_role()
    routes = _ROUTES.get(role)
    if routes is None:
        raise ApiError('invalid_role', f'unknown service role: {role}', 500)
    route = routes.get((method, path))
    if route is None:
        raise ApiError('unknown_route', 'route not found', 404)
    action, keys = route
    if not isinstance(fields, dict):
        raise ApiError('invalid_request', 'request fields must be an object')
    optional = _OPTIONAL_FIELDS.get((method, path), set())
    required = set(keys)
    if not required.issubset(fields.keys()) or not fields.keys() <= required | optional:
        if role == 'screen' and (method, path) == ('POST', '/switch'):
            # A legacy unqualified switch for a controlled screen is a business
            # rejection rather than a malformed-request error.
            from program.shared import is_controlled_screen
            legacy = {'screen_id', 'picture_id', 'operation_id'}
            if legacy <= fields.keys():
                screen_id = fields.get('screen_id')
                if isinstance(screen_id, str) and screen_id.strip() and \
                        is_controlled_screen(db, screen_id):
                    raise ApiError('grant_required',
                                   'controlled shared screen needs an effective grant', 409)
        raise ApiError('invalid_request', f'expected fields: {", ".join(keys)}')
    kwargs = {key: fields[key] for key in keys}
    for key in optional & fields.keys():
        kwargs[key] = fields[key]
    if action in (open_trial, close_trial):
        return action(db, **kwargs, observation_hook=observation_hook)
    return action(db, **kwargs)


def _query_fields(query):
    try:
        encoded = parse_qs(query, keep_blank_values=True, strict_parsing=True,
                           errors='strict', max_num_fields=16)
    except ValueError as error:
        raise ApiError('invalid_request', 'invalid query string') from error
    fields = {}
    for key, values in encoded.items():
        if len(values) != 1:
            raise ApiError('invalid_request', 'query fields must occur once')
        value = values[0]
        if key in {'edition_id', 'revision_id', 'certificate_id'}:
            if not value.isascii() or not value.isdecimal() or len(value) > 19:
                raise ApiError('invalid_request', f'{key} must be a positive integer')
            value = int(value)
        fields[key] = value
    return fields


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('duplicate JSON key')
        result[key] = value
    return result


class FestivalRequestHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self._serve_request()

    def do_POST(self):
        self._serve_request()

    def log_message(self, format, *args):
        if getattr(self.server, 'log_requests', False):
            super().log_message(format, *args)

    def _read_body(self):
        if self.headers.get_content_type() != 'application/json':
            raise ApiError('invalid_content_type', 'use application/json', 415)
        length = self.headers.get('Content-Length', '')
        if not length.isascii() or not length.isdecimal() or len(length) > 9:
            raise ApiError('invalid_request', 'a valid Content-Length is required')
        size = int(length)
        if size > _MAX_BODY:
            raise ApiError('request_too_large', 'JSON request exceeds 128 KiB', 413)
        try:
            return json.loads(self.rfile.read(size).decode('utf-8'), object_pairs_hook=_unique_object)
        except (ValueError, RecursionError) as error:
            raise ApiError('invalid_json', 'body must be valid UTF-8 JSON') from error

    def _serve_request(self):
        try:
            try:
                target = urlsplit(self.path)
            except ValueError as error:
                raise ApiError('invalid_request', 'invalid request target') from error
            if self.command == 'POST' and target.query:
                raise ApiError('invalid_request', 'POST fields belong in the JSON object')
            fields = self._read_body() if self.command == 'POST' else _query_fields(target.query)
            with closing(open_database(self.server.db_path)) as db:
                result = dispatch_request(db, self.command, target.path, fields,
                                          observation_hook=self.server.observation_hook)
            self._send_json(200, result)
        except PendingApiError as error:
            self._send_json(error.status, error.payload)
        except ApiError as error:
            self._send_json(error.status, {'error': {'code': error.code, 'message': str(error)}})
        except sqlite3.DatabaseError:
            self._send_json(503, {'error': {'code': 'storage_error', 'message': 'storage operation failed'}})
        except (BrokenPipeError, ConnectionResetError):
            return

    def _send_json(self, status, payload):
        encoded = json.dumps(payload, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)


def make_server(db_path, port=8765, *, observation_hook=None, log_requests=False, role=None):
    if role is not None:
        os.environ['FESTIVAL_ROLE'] = role
    initialize_service(db_path)
    server = ThreadingHTTPServer(('127.0.0.1', port), FestivalRequestHandler)
    server.db_path = db_path
    server.observation_hook = observation_hook
    server.log_requests = log_requests
    server.festival_role = current_role()
    return server


def main(argv=None):
    parser = argparse.ArgumentParser(description='Local festival subtitle service')
    parser.add_argument('--db', default='festival.sqlite3')
    parser.add_argument('--port', type=int, default=8765)
    args = parser.parse_args(argv)
    if not 0 <= args.port <= 65535:
        parser.error('--port must be between 0 and 65535')
    with make_server(args.db, args.port, log_requests=True) as server:
        print(f'Listening on http://127.0.0.1:{server.server_port}', flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
