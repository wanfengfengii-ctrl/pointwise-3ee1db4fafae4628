"""Central-side HTTP client used to replicate business state onto the screen controller."""
import json
from http.client import HTTPException, HTTPConnection
from urllib.parse import urlsplit

from program.role import ScreenLinkError


class ScreenRejected(ScreenLinkError):
    """The screen controller answered with an explicit error status."""

    def __init__(self, status, code, message):
        super().__init__(message or f'screen controller rejected with {status}')
        self.status_code = status
        self.code = code


def _connection():
    from program.role import screen_url
    url = screen_url()
    if url is None:
        raise ScreenLinkError('screen controller is not configured')
    target = urlsplit(url)
    if target.scheme != 'http' or target.hostname != '127.0.0.1' or target.port is None:
        raise ScreenLinkError('screen controller URL must be an http://127.0.0.1 address')
    return HTTPConnection(target.hostname, target.port, timeout=4)


def post(path, payload):
    conn = _connection()
    body = json.dumps(payload, ensure_ascii=False).encode('utf-8')
    try:
        conn.request('POST', path, body=body,
                     headers={'Content-Type': 'application/json'})
        response = conn.getresponse()
        status = response.status
        data = response.read()
    except (OSError, HTTPException) as error:
        raise ScreenLinkError() from error
    finally:
        conn.close()
    if 200 <= status < 300:
        if not data:
            return {}
        try:
            return json.loads(data.decode('utf-8'))
        except (ValueError, UnicodeDecodeError) as error:
            raise ScreenLinkError('screen controller returned malformed JSON') from error
    code = 'screen_rejected'
    message = f'screen controller rejected {path} with {status}'
    try:
        decoded = json.loads(data.decode('utf-8'))
        error_body = decoded.get('error', {})
        if isinstance(error_body, dict):
            code = error_body.get('code', code)
            message = error_body.get('message', message)
    except (ValueError, UnicodeDecodeError):
        pass
    if status >= 500:
        # A 5xx means the link/peer could not complete the call; the central
        # keeps the loan pending for a later retry rather than failing hard.
        raise ScreenLinkError(message)
    raise ScreenRejected(status, code, message)
