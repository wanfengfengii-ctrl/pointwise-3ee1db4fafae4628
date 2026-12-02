import json
import tempfile
import threading
import unittest
from contextlib import ExitStack, closing, contextmanager
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import ProxyHandler, Request, build_opener

from program.http import make_server
from program.store import open_database


class JsonClient:
    def __init__(self, base_url):
        self.base_url = base_url

    def request(self, method, path, **fields):
        data = None
        headers = {}
        if method == 'GET' and fields:
            path = f'{path}?{urlencode(fields)}'
        if method == 'POST':
            data = json.dumps(fields).encode('utf-8')
            headers['Content-Type'] = 'application/json'
        request = Request(self.base_url + path, data=data, method=method, headers=headers)
        try:
            response = build_opener(ProxyHandler({})).open(request, timeout=10)
        except HTTPError as error:
            response = error
        with response:
            return response.code, json.load(response)

    def _ok(self, method, path, **fields):
        status, body = self.request(method, path, **fields)
        if status != 200:
            raise AssertionError(f'{method} {path} returned {status}: {body}')
        return body

    def get(self, path, **fields):
        return self._ok('GET', path, **fields)

    def post(self, path, **fields):
        return self._ok('POST', path, **fields)


@contextmanager
def running_service(db_path, *, observation_hook=None):
    with make_server(db_path, 0, observation_hook=observation_hook) as server:
        thread = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': 0.02})
        thread.start()
        try:
            yield JsonClient(f'http://127.0.0.1:{server.server_port}')
        finally:
            server.shutdown()
            thread.join(timeout=5)
            if thread.is_alive():
                raise RuntimeError('HTTP listener did not stop')


class FestivalCase(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.db_path = Path(directory.name) / 'festival.sqlite3'
        self.services = ExitStack()
        self.addCleanup(self.services.close)
        self.restart()

    def restart(self, observation_hook=None):
        self.services.close()
        self.api = self.services.enter_context(running_service(self.db_path, observation_hook=observation_hook))

    def sql(self, statement, args=()):
        with closing(open_database(self.db_path)) as db:
            return db.execute(statement, args).fetchall()

    def count(self, table):
        return self.sql(f'SELECT COUNT(*) FROM {table}')[0][0]

    def error(self, status, code, method, path, **fields):
        actual_status, body = self.api.request(method, path, **fields)
        self.assertEqual(actual_status, status, body)
        self.assertEqual(body['error']['code'], code, body)
