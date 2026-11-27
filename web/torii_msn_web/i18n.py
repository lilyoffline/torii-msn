"""The site in other languages. Templates write their English text as _('...') (values as _('Hi %(name)s', name=x));
locales/<code>.json maps each English text to its translation; anything not translated yet stays English.

The language: the one picked in the footer (cookie "lang", /lang/<code>), else the best match for the browser's
Accept-Language, else English. Translations are ours, so they may hold markup; values passed in are escaped.
"""
import contextvars
import json
from pathlib import Path
from typing import Dict

from markupsafe import Markup, escape

HERE = Path(__file__).resolve().parent

# Code -> its own name, in the footer's order. English first; the rest as Messenger's own languages (Setup).
LANGUAGES = {
	'en': 'English',
	'nl': 'Nederlands',
	'et': 'Eesti',
	'de': 'Deutsch',
	'fr': 'Français',
	'es': 'Español',
	'pt-BR': 'Português (Brasil)',
	'pl': 'Polski',
	'ru': 'Русский',
	'fi': 'Suomi',
	'tr': 'Türkçe',
}
# Only the ones translated so far (a locales/<code>.json), so the footer never offers a language that's all English.
LANGUAGES = { code: name for code, name in LANGUAGES.items() if code == 'en' or (HERE / 'locales' / '{}.json'.format(code)).exists() }

_current: contextvars.ContextVar = contextvars.ContextVar('lang', default = 'en')
_tables: Dict[str, Dict[str, str]] = {}


def _table(code: str) -> Dict[str, str]:
	if code not in _tables:
		path = HERE / 'locales' / '{}.json'.format(code)
		_tables[code] = json.loads(path.read_text(encoding = 'utf-8')) if path.exists() else {}
	return _tables[code]


def set_language(code: str) -> None:
	_current.set(code if code in LANGUAGES else 'en')


def current() -> str:
	return _current.get()


def gettext(text: str, **values) -> Markup:
	code = _current.get()
	translated = _table(code).get(text) if code != 'en' else None
	out = Markup(translated or text)
	return out % { k: escape(v) for k, v in values.items() } if values else out


def pick(cookie: str, accept_language: str) -> str:
	"""The language for a request: the cookie's, else the browser's best match, else English."""
	if cookie in LANGUAGES:
		return cookie
	wanted = []
	for part in (accept_language or '').split(','):
		bits = part.strip().split(';q=')
		try:
			q = float(bits[1]) if len(bits) > 1 else 1.0
		except ValueError:
			q = 0.0
		if bits[0]:
			wanted.append((q, bits[0].strip()))
	for _, tag in sorted(wanted, key = lambda w: -w[0]):
		tag_lower = tag.lower()
		for code in LANGUAGES:
			if code.lower() == tag_lower:
				return code
		base = tag_lower.split('-')[0]
		if base == 'pt':
			return 'pt-BR'
		for code in LANGUAGES:
			if code.lower() == base:
				return code
	return 'en'
