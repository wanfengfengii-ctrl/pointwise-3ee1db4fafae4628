import os

from program.store import ApiError


ROLE_CONTROL = 'control'
ROLE_SCREEN = 'screen'


def current_role():
    return os.environ.get('FESTIVAL_ROLE', ROLE_CONTROL) or ROLE_CONTROL


def is_screen_role():
    return current_role() == ROLE_SCREEN


def screen_url():
    return os.environ.get('FESTIVAL_SCREEN_URL') or None


class PendingApiError(ApiError):
    """A request whose result is not yet verified; answered with HTTP 202."""

    def __init__(self, payload):
        super().__init__('pending', 'result pending verification', 202)
        self.payload = payload


class ScreenLinkError(ApiError):
    def __init__(self, message='screen controller link unavailable'):
        super().__init__('screen_link_unavailable', message, 503)
