"""Loopback process and HTTP fault fixtures for the festival service."""
import argparse
import json
import os
import select
import socket
import subprocess
import sys
import tempfile
import threading
from contextlib import contextmanager
from http.client import HTTPConnection, HTTPException, RemoteDisconnected
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import URLError
from urllib.parse import urlsplit

from program.http import make_server
from tests.fixtures import live_show, sample_show
from tests.support import JsonClient


ROOT = Path(__file__).resolve().parent


def serve(db_path, port):
    with make_server(db_path, port) as server:
        base_handler = server.RequestHandlerClass

        class ReadyHandler(base_handler):
            def do_GET(self):
                if self.path == '/health':
                    self._send_json(200, {'ready': True})
                else:
                    super().do_GET()

        server.RequestHandlerClass = ReadyHandler
        print(f'READY http://127.0.0.1:{server.server_port}', flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


@contextmanager
def running_node(db_path, role, *, peer=None, port=0):
    env = os.environ.copy()
    env['FESTIVAL_ROLE'] = role
    env.pop('FESTIVAL_SCREEN_URL', None)
    if peer is not None:
        env['FESTIVAL_SCREEN_URL'] = peer
    args = [sys.executable, '-B', str(ROOT / 'borrow_lab.py'), 'serve',
            '--db', str(db_path), '--port', str(port)]
    with subprocess.Popen(args, cwd=ROOT, env=env, stdout=subprocess.PIPE, text=True) as process:
        try:
            if not select.select([process.stdout], [], [], 8)[0]:
                raise RuntimeError(f'{role} service did not announce readiness')
            ready = process.stdout.readline().strip()
            if not ready.startswith('READY http://127.0.0.1:'):
                raise RuntimeError(f'{role} service did not start: {ready!r}')
            api = JsonClient(ready.removeprefix('READY '))
            if api.get('/health') != {'ready': True}:
                raise RuntimeError(f'{role} service is not ready')
            yield api
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)


class LinkControl:
    def __init__(self, target):
        self.port = urlsplit(target).port
        self._lock = threading.Lock()
        self._connected = True
        self._predicate = None
        self._dropped = 0

    @property
    def connected(self):
        with self._lock:
            return self._connected

    @property
    def dropped(self):
        with self._lock:
            return self._dropped

    def cut(self):
        with self._lock:
            self._connected = False

    def restore(self):
        with self._lock:
            self._connected = True

    def lose_reply_when(self, predicate):
        with self._lock:
            self._predicate = predicate

    def should_drop(self, method, path, status):
        with self._lock:
            predicate = self._predicate
        if predicate is None or not predicate(method, path, status):
            return False
        with self._lock:
            if self._predicate is not predicate:
                return False
            self._predicate = None
            self._connected = False
            self._dropped += 1
            return True


@contextmanager
def fault_link(target):
    link = LinkControl(target)

    class Relay(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            pass

        def reply(self, status, content_type, data):
            self.send_response(status)
            self.send_header('Content-Type', content_type)
            self.send_header('Content-Length', str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def unavailable(self):
            self.reply(503, 'application/json',
                       b'{"error":{"code":"link_down","message":"fixture link unavailable"}}')

        def forward(self):
            if not link.connected:
                self.unavailable()
                return
            body = None
            headers = {}
            if self.command == 'POST':
                body = self.rfile.read(int(self.headers.get('Content-Length', '0')))
                headers['Content-Type'] = self.headers.get('Content-Type', 'application/json')
            peer = HTTPConnection('127.0.0.1', link.port, timeout=4)
            try:
                peer.request(self.command, self.path, body=body, headers=headers)
                response = peer.getresponse()
                status = response.status
                content_type = response.getheader('Content-Type', 'application/json')
                data = response.read()
            except (OSError, HTTPException):
                self.unavailable()
                return
            finally:
                peer.close()
            if link.should_drop(self.command, self.path, status):
                self.close_connection = True
                try:
                    self.connection.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
                return
            self.reply(status, content_type, data)

        do_GET = forward
        do_POST = forward

    with ThreadingHTTPServer(('127.0.0.1', 0), Relay) as server:
        link.url = f'http://127.0.0.1:{server.server_port}'
        thread = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': 0.02})
        thread.start()
        try:
            yield link
        finally:
            server.shutdown()
            thread.join(timeout=5)
            if thread.is_alive():
                raise RuntimeError('HTTP relay did not stop')


def baseline():
    with tempfile.TemporaryDirectory() as folder:
        central_db = Path(folder) / 'central.sqlite3'
        screen_db = Path(folder) / 'screen.sqlite3'
        with running_node(screen_db, 'screen') as screen, fault_link(screen.base_url) as link:
            with running_node(central_db, 'control', peer=link.url) as central:
                a = live_show(central, 'A', ('S', 'L'))
                a_receipt = central.get('/receipts', operation_id='A-first-left')
                a.open(central, 'original-trial')
                closed = central.post('/trials/close', trial_id='original-trial')
                assert closed['status'] == 'passed', closed
                cert_id = closed['certificate_id']
                certificate = central.get('/certificates', certificate_id=cert_id)
                old_picture = a.current(central, 1)['picture']['picture_id']
                b_registration, _ = sample_show('B', ('S', 'R'))
                status, conflict = central.request('POST', '/shows', **b_registration)
                assert (status, conflict['error']['code']) == (409, 'screen_in_use'), conflict
                assert a.current(central, 1)['picture']['picture_id'] == old_picture
                assert not central.post('/shows/close', show_id='A')['is_open']
                assert central.post('/shows', **b_registration)['is_open']
                status, _ = central.request('GET', '/current', show_id='A', screen_id='L')
                assert status == 409, status

                through_link = JsonClient(link.url)
                registration, _ = sample_show('relay-example', ('aux1', 'aux2'))
                link.lose_reply_when(lambda method, path, status: (method, path, status) == ('POST', '/shows', 200))
                try:
                    through_link.post('/shows', **registration)
                except (RemoteDisconnected, URLError, ConnectionError):
                    pass
                else:
                    raise AssertionError('fixture did not cut the reply')
                assert link.dropped == 1 and not link.connected
                assert screen.get('/shows', show_id='relay-example')['is_open']
                assert central.request('GET', '/shows', show_id='relay-example')[0] == 404
                assert through_link.request('GET', '/shows', show_id='relay-example')[0] == 503
                link.restore()
                assert through_link.get('/shows', show_id='relay-example')['is_open']

        with running_node(central_db, 'control') as central:
            assert central.get('/receipts', operation_id='A-first-left') == a_receipt
            assert central.get('/certificates', certificate_id=cert_id) == certificate
            assert not central.get('/shows', show_id='A')['is_open']
            assert central.get('/shows', show_id='B')['is_open']
        with running_node(screen_db, 'screen') as screen:
            assert screen.get('/shows', show_id='relay-example')['is_open']

        print('POINTWISE_SCENARIO ' + json.dumps({
            'scenario': 'ordinary_screen_release',
            'b_registration_before_close': conflict['error']['code'],
            'a_dedicated_picture_before_close': old_picture,
            'a_dedicated_screen_after_close': 'show_closed',
            'old_receipt': a_receipt,
            'old_certificate_id': cert_id,
            'relay_screen_record': 'relay-example',
            'dropped_replies': link.dropped,
        }, ensure_ascii=False))


def loan_demo():
    """Drive the real two-process loan chain and print the observed outcomes."""
    import borrow_cases
    outcome = borrow_cases.scenario()
    print('POINTWISE_SCENARIO ' + json.dumps(outcome, ensure_ascii=False))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    sub.add_parser('baseline')
    sub.add_parser('loan-demo')
    start = sub.add_parser('serve')
    start.add_argument('--db', default='festival.sqlite3')
    start.add_argument('--host', default='127.0.0.1', choices=['127.0.0.1'])
    start.add_argument('--port', type=int, default=8765)
    args = parser.parse_args()
    if args.command == 'baseline':
        baseline()
    elif args.command == 'loan-demo':
        loan_demo()
    else:
        if not 0 <= args.port <= 65535:
            parser.error('--port must be between 0 and 65535')
        serve(args.db, args.port)


if __name__ == '__main__':
    main()
