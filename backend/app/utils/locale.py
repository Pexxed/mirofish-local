import json
import os
import threading
from flask import request, has_request_context

_thread_local = threading.local()

_locales_dir = os.path.join(os.path.dirname(__file__), '..', '..', '..', 'locales')

# Load language registry
with open(os.path.join(_locales_dir, 'languages.json'), 'r', encoding='utf-8') as f:
    _languages = json.load(f)

# Load translation files
_translations = {}
for filename in os.listdir(_locales_dir):
    if filename.endswith('.json') and filename != 'languages.json':
        locale_name = filename[:-5]
        with open(os.path.join(_locales_dir, filename), 'r', encoding='utf-8') as f:
            _translations[locale_name] = json.load(f)


def default_locale() -> str:
    """Locale used when a request names none we know, and in background threads.

    mirofish-local fork: MIROFISH_LANGUAGE (default ``en``) instead of upstream's fixed ``zh``.
    """
    from ..config import Config

    return Config.LANGUAGE if Config.LANGUAGE in _translations else 'en'


def _locale_from_header(raw: str) -> str:
    """Pick a known locale from an Accept-Language value, else the default."""
    if raw in _translations:
        return raw
    # "en-US,en;q=0.9" -> "en": first listed tag, primary subtag only
    first = (raw or '').split(',')[0].split(';')[0].strip().lower().split('-')[0]
    return first if first in _translations else default_locale()


def set_locale(locale: str):
    """Set locale for current thread. Call at the start of background threads."""
    # mirofish-local fork: None (or empty) means the configured default language
    _thread_local.locale = locale or None


def get_locale() -> str:
    if has_request_context():
        return _locale_from_header(request.headers.get('Accept-Language', ''))
    return getattr(_thread_local, 'locale', None) or default_locale()


def t(key: str, **kwargs) -> str:
    locale = get_locale()
    messages = _translations.get(locale, _translations.get(default_locale(), {}))

    value = messages
    for part in key.split('.'):
        if isinstance(value, dict):
            value = value.get(part)
        else:
            value = None
            break

    if value is None:
        value = _translations.get('zh', {})
        for part in key.split('.'):
            if isinstance(value, dict):
                value = value.get(part)
            else:
                value = None
                break

    if value is None:
        return key

    if kwargs:
        for k, v in kwargs.items():
            value = value.replace(f'{{{k}}}', str(v))

    return value


def get_language_instruction() -> str:
    locale = get_locale()
    lang_config = _languages.get(locale, _languages.get(default_locale(), {}))
    return lang_config.get('llmInstruction', 'Please respond in English.')


def localized(zh: str, en: str) -> str:
    """Text for the current locale: the Chinese original for ``zh``, English for everything else.

    mirofish-local fork: used for the few fixed Chinese strings that end up in what a player can read
    (default persona text, fallback report titles, the interview instruction).
    """
    return zh if get_locale() == 'zh' else en
