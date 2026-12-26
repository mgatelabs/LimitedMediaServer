"""Admin notifications shared by action plugins and background workers."""
import logging

import requests

from constants import PUSHOVER_SOUNDS

PUSHOVER_URL = 'https://api.pushover.net/1/messages.json'
APP_TOKEN = 'PLUGIN.PUSHOVER.APP_TOKEN'
USER_KEY = 'PLUGIN.PUSHOVER.USER_KEY'

_credentials = ('', '')
logger = logging.getLogger(__name__)


def configure_pushover(config):
    """Load the server's credentials during plugin initialization."""
    global _credentials
    _credentials = ((config.get(APP_TOKEN) or '').strip(),
                    (config.get(USER_KEY) or '').strip())


def is_configured() -> bool:
    return all(_credentials)


def validate_notification(message, title=None, sound=None):
    if not isinstance(message, str) or not message.strip():
        return 'Message is required.'
    if title is not None and not isinstance(title, str):
        return 'Title must be text.'
    if sound not in (None, '') and (not isinstance(sound, str) or sound not in PUSHOVER_SOUNDS):
        return 'Unknown Pushover sound.'
    return None


def send_pushover(message: str, title: str | None = None, sound: str | None = None) -> bool:
    """Send to the configured admin and return whether Pushover accepted it."""
    token, user = _credentials
    if not token or not user:
        logger.warning('Pushover app token or user key missing.')
        return False
    error = validate_notification(message, title, sound)
    if error:
        logger.warning(error)
        return False

    payload = {'token': token, 'user': user, 'message': message}
    if title and title.strip():
        payload['title'] = title
    if sound:
        payload['sound'] = sound

    try:
        response = requests.post(PUSHOVER_URL, data=payload, timeout=10, allow_redirects=False)
        if response.status_code == 200:
            result = response.json()
            if isinstance(result, dict) and result.get('status') == 1:
                return True
        logger.error('Pushover rejected notification (HTTP %s).', response.status_code)
    except (requests.RequestException, ValueError) as exc:
        logger.error('Pushover request failed (%s).', type(exc).__name__)
    return False
