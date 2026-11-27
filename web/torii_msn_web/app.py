"""torii-msn: sign in with Torii, get an MSN address, download the patcher, see who's online.

Runs on 127.0.0.1:WEB_PORT behind the MSN Caddy (Caddyfile), next to Escargot.
"""
import asyncio
import base64
import hashlib
import hmac
import io
import json
import os
import re
import secrets
import time
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import quote, urlencode
from xml.etree import ElementTree

import aiohttp
import jinja2
from aiohttp import web

from torii_msn_web import activities, avatars, i18n
from torii_msn_web.accounts import ALERTS, Accounts, PASSWORD_MAX, PASSWORD_MIN

HERE = Path(__file__).parent
PATCHER_DIR = Path('/patcher')

OSU_URL = os.environ['OSU_URL'].rstrip('/')
# torii-server itself (OAuth and the API), when it isn't on the website's host.
API_URL = (os.environ.get('OSU_API_URL') or OSU_URL).rstrip('/')
PUBLIC_URL = os.environ['PUBLIC_URL'].rstrip('/')
MSN_DOMAIN = os.environ['MSN_DOMAIN']
ESCARGOT_URL = os.environ['ESCARGOT_URL'].rstrip('/')
CLIENT_ID = os.environ['MSN_OAUTH_CLIENT_ID']
CLIENT_SECRET = os.environ['MSN_OAUTH_CLIENT_SECRET']
SESSION_SECRET = os.environ['MSN_SESSION_SECRET'].encode()
# Who's in osu! and what they're playing: torii-server-spectator's /msn/presence (its MSN_PRESENCE_TOKEN, the same
# value). Without both there's no "now playing" and no "in osu! now" count.
SPECTATOR_URL = os.environ.get('SPECTATOR_URL', '').rstrip('/')
PRESENCE_TOKEN = os.environ.get('MSN_PRESENCE_TOKEN', '')
# Torii Today's world headlines (an RSS feed) and the weather's city until someone picks theirs.
WORLD_NEWS_FEED = os.environ.get('WORLD_NEWS_FEED', 'https://feeds.bbci.co.uk/news/world/rss.xml')
WEATHER_CITY = os.environ.get('WEATHER_CITY', 'London')

SESSION_COOKIE = 'msn_session'
# Torii groups that get the staff page (from the groups on /me at sign-in).
STAFF_GROUPS = { 'admin', 'gmt' }
# BanchoBot's outbox (bot.py reads it): staff broadcasts.
BOT_OUTBOX = Path(os.environ.get('BOT_OUTBOX', '/data/banchobot-outbox.jsonl'))
SESSION_DAYS = 30
REDIRECT_URI = PUBLIC_URL + '/auth/callback'

# Installers: Microsoft-signed originals, copied from the Internet Archive (MsnMessengerClients2) to our own server
# (/installers/, tools/fetch_installers.sh), and how far we've tested each.
INSTALLER_BASE = '/installers/'
# status: 'works' (tried in Messenger itself), 'signs-in' (the server signs it in: tools/protocol_test.py, but
# not tried in the program yet), 'untested'. notes: numbers of CLIENT_NOTES.
MSN_PATH = r'C:\Program Files (x86)\MSN Messenger\msnmsgr.exe'
OLD_PATH = r'C:\Program Files (x86)\Messenger\msmsgs.exe'
WLM_PATH = r'C:\Program Files (x86)\Windows Live\Messenger\msnmsgr.exe'
CLIENTS = [
	{ 'short': 'MSN 1', 'name': 'MSN Messenger 1.0', 'build': '1.0.0893', 'protocol': 'MSNP2', 'status': 'signs-in', 'notes': [1, 2],
		'file': 'MSN Messenger 1.0.0893 (English - United States).zip', 'size': '0.3 MB', 'path': OLD_PATH },
	{ 'short': 'MSN 2', 'name': 'MSN Messenger 2.2', 'build': '2.2.1053', 'protocol': 'MSNP3', 'status': 'signs-in', 'notes': [1],
		'file': 'MSN Messenger 2.2.1053 (English - United States).zip', 'size': '0.3 MB', 'path': OLD_PATH },
	{ 'short': 'MSN 3', 'name': 'MSN Messenger 3.6', 'build': '3.6.0039', 'protocol': 'MSNP5', 'status': 'signs-in', 'notes': [1],
		'file': 'MSN Messenger 3.6.0039 (English - United States).zip', 'size': '0.8 MB', 'path': OLD_PATH },
	{ 'short': 'MSN 4', 'name': 'MSN Messenger 4.7', 'build': '4.7.2009', 'protocol': 'MSNP7', 'status': 'signs-in', 'notes': [1],
		'file': 'MSN Messenger 4.7.2009 (English - United States).zip', 'size': '1 MB', 'path': OLD_PATH },
	{ 'short': 'MSN 5', 'name': 'MSN Messenger 5.0', 'build': '5.0.0575', 'protocol': 'MSNP8', 'status': 'signs-in', 'notes': [],
		'file': 'MSN Messenger 5.0.0575 (English - United States).zip', 'size': '4 MB', 'path': MSN_PATH },
	{ 'short': 'MSN 6', 'name': 'MSN Messenger 6.2', 'build': '6.2.0208', 'protocol': 'MSNP10', 'status': 'signs-in', 'notes': [],
		'file': 'MSN Messenger 6.2.0208 (English - United States).zip', 'size': '14 MB', 'path': MSN_PATH },
	{ 'short': 'MSN 7', 'name': 'MSN Messenger 7.0', 'build': '7.0.0816', 'protocol': 'MSNP11', 'status': 'works', 'notes': [3],
		'file': 'MSN Messenger 7.0.0816 (English - United States).zip', 'size': '35 MB', 'path': MSN_PATH,
		'exe': 'INSTALL_MSN_MESSENGER_NT.EXE' },
	{ 'short': 'MSN 7.5', 'name': 'MSN Messenger 7.5', 'build': '7.5.0324', 'protocol': 'MSNP12', 'status': 'works', 'notes': [3],
		'file': 'MSN Messenger 7.5.0324.0 (English - United States).zip', 'size': '9 MB', 'path': MSN_PATH },
	{ 'short': 'WLM 8.1', 'name': 'Windows Live Messenger 8.1', 'build': '8.1.0178', 'protocol': 'MSNP14', 'status': 'signs-in', 'notes': [4],
		'file': 'Windows Live Messenger 8.1.0178.00 (English - United States).zip', 'size': '37 MB', 'path': WLM_PATH },
	{ 'short': 'WLM 8.5', 'name': 'Windows Live Messenger 8.5', 'build': '8.5.1302', 'protocol': 'MSNP15', 'status': 'works', 'notes': [4],
		'file': 'Windows Live Messenger 8.5.1302.1018 (English - United States).zip', 'size': '16 MB', 'path': WLM_PATH },
	# Setup installs it from these: crt, Contacts and wlc out of the first zip, then Messenger.msi (installer/Setup.cs).
	{ 'short': "WLM '09", 'name': 'Windows Live Messenger 2009', 'build': '14.0.8117.416', 'protocol': 'MSNP18', 'status': 'works', 'notes': [5],
		'file': 'Windows Live Messenger 14.0.8117.0416 (English).zip', 'size': '25 MB', 'path': WLM_PATH,
		'also': 'Windows Live Messenger 14.0.8117.0416.zip', 'also_size': '19 MB' },
]
UNSUPPORTED_CLIENTS = ["WLM '11", "WLM '12"]
CLIENT_NOTES = {
	1: "MSN 1 to 4 don't sign in securely, which is one more reason your Messenger password is its own, never your Torii one.",
	2: "MSN 1 only takes @hotmail.com addresses: type your name and let it add @hotmail.com, and you'll be signed in as your @msn.shikkesora.com address.",
	3: "Escargot's own notes say MSN 7 gets offline messages but can't send them.",
	4: "Of Windows Live Messenger 8, Escargot knows 8.1.0178 and 8.5 to work; the other builds might not.",
	5: "Setup installs Windows Live Messenger 2009 for you, and it uses your Torii avatar as its picture. Upgrading from 8.5 by hand? Run Setup afterwards: it fixes a Messenger left half on the old version. On Windows 11 24H2 and newer Setup also adds Torii's fix for 2009's contact list (error 84cc0020); installing by hand, put msn.shikkesora.com/installers/esentfix/esent.dll in both Windows Live\\Contacts and Windows Live\\Messenger.",
}

STATUS_LABELS = {
	'Online': 'Online', 'Busy': 'Busy', 'Idle': 'Away', 'BRB': 'Be right back', 'Away': 'Away',
	'OnPhone': 'On the phone', 'OutToLunch': 'Out to lunch',
}


# Sessions: a signed cookie holding the Torii user and a CSRF token.

def _sign(data: bytes) -> str:
	return base64.urlsafe_b64encode(hmac.new(SESSION_SECRET, data, hashlib.sha256).digest()).decode().rstrip('=')

def encode_session(session: Dict[str, Any]) -> str:
	data = base64.urlsafe_b64encode(json.dumps(session, separators = (',', ':')).encode()).decode().rstrip('=')
	return data + '.' + _sign(data.encode())

def decode_session(value: Optional[str]) -> Dict[str, Any]:
	if not value or '.' not in value:
		return {}
	data, sig = value.rsplit('.', 1)
	if not hmac.compare_digest(sig, _sign(data.encode())):
		return {}
	try:
		session = json.loads(base64.urlsafe_b64decode(data + '=' * (-len(data) % 4)))
	except ValueError:
		return {}
	if session.get('exp', 0) < time.time():
		return {}
	return session

def is_https(req: web.Request) -> bool:
	"""Whether the browser itself came in over HTTPS. Only Windows XP's and 7's old browsers use plain HTTP (the
	Caddyfile keeps them there and passes their scheme on as X-Torii-Scheme); their cookies can't be Secure-only."""
	return req.headers.get('X-Torii-Scheme') != 'http'

def set_session(res: web.StreamResponse, session: Dict[str, Any], secure: bool = True) -> None:
	session = dict(session, exp = int(time.time()) + SESSION_DAYS * 86400)
	session.setdefault('csrf', secrets.token_urlsafe(16))
	res.set_cookie(
		SESSION_COOKIE, encode_session(session), max_age = SESSION_DAYS * 86400,
		secure = secure, httponly = True, samesite = 'Lax', path = '/',
	)

def get_session(req: web.Request) -> Dict[str, Any]:
	return decode_session(req.cookies.get(SESSION_COOKIE))

def check_csrf(session: Dict[str, Any], form: Any) -> None:
	if not session.get('csrf') or not hmac.compare_digest(session['csrf'], str(form.get('csrf', ''))):
		raise web.HTTPForbidden(text = 'This form expired. Go back, reload the page and try again.')


# Pages

async def render(req: web.Request, template: str, status: int = 200, **ctx: Any) -> web.Response:
	"""Every page has the side column: who's online, and the signed-in player's address."""
	session = get_session(req)
	accounts: Accounts = req.app['accounts']
	people, online_count = await online_people(req.app)
	me = accounts.get(session['osu_id']) if session.get('osu_id') else None
	# The page's language (i18n.py): templates' _('...') read it.
	lang = i18n.pick(req.cookies.get('lang', ''), req.headers.get('Accept-Language', ''))
	i18n.set_language(lang)
	html = req.app['jinja'].get_template(template).render(
		session = session, csrf = session.get('csrf', ''), osu_url = OSU_URL, msn_domain = MSN_DOMAIN,
		public_url = PUBLIC_URL, path = req.path, me = me, theme = page_theme(req),
		lang = lang, languages = i18n.LANGUAGES,
		people = people, online_count = online_count, total = accounts.count(), **ctx,
	)
	return web.Response(text = html, content_type = 'text/html', status = status)

# The site's look, picked in the footer: '2005' (messenger.msn.com, the default) or 'live' (Windows Live, 2009).
THEMES = ('2005', 'live')

def page_theme(req: web.Request) -> str:
	theme = req.cookies.get('theme', '')
	return theme if theme in THEMES else '2005'

async def handle_theme(req: web.Request) -> web.Response:
	"""/theme/<2005|live> and /lang/<code>: remembers the pick (a year), back to the page they were on."""
	kind = 'lang' if req.path.startswith('/lang/') else 'theme'
	theme = req.match_info['value']
	if theme not in (i18n.LANGUAGES if kind == 'lang' else THEMES):
		raise web.HTTPNotFound()
	# Back to the page they were on (ours only).
	nxt = req.query.get('next', '/')
	if not nxt.startswith('/') or nxt.startswith('//'):
		nxt = '/'
	# Returned, not raised: aiohttp 3.7 rebuilds a raised redirect from its headers alone, which loses the cookie.
	# Not Secure-only over plain HTTP, which Windows XP's and 7's old browsers use (see the Caddyfile).
	res = web.Response(status = 302, headers = { 'Location': nxt })
	res.set_cookie(kind, theme, max_age = 365 * 24 * 3600, path = '/', samesite = 'Lax', secure = is_https(req))
	return res

async def online_people(app: web.Application) -> Any:
	"""(Torii players signed in to Messenger, how many accounts are signed in in all)."""
	online = await online_users(app)
	links = app['accounts'].by_uuids([u['uuid'] for u in online])
	people = []
	for u in online:
		link = links.get(u['uuid'])
		if link is None:
			continue
		people.append({
			'osu_id': link['osu_id'], 'username': link['osu_username'], 'avatar_url': link['avatar_url'],
			'status': STATUS_LABELS.get(u['status'], 'Online'), 'busy': u['status'] in ('Busy', 'OnPhone'),
			'away': u['status'] not in ('Online', 'Busy', 'OnPhone'),
		})
	people.sort(key = lambda p: p['username'].lower())
	return people, len(online)

async def online_users(app: web.Application) -> List[Dict[str, Any]]:
	"""Who's signed in to Messenger, from Escargot; cached a few seconds."""
	cache = app['online_cache']
	if cache['at'] > time.time() - 10:
		return cache['users']
	try:
		async with app['http'].get(ESCARGOT_URL + '/_torii/online', timeout = aiohttp.ClientTimeout(total = 3)) as r:
			users = (await r.json())['users']
	except Exception:
		users = cache['users']
	cache.update(at = time.time(), users = users)
	return users

async def handle_index(req: web.Request) -> web.Response:
	return await render(req, 'index.html')

async def news_items(app: web.Application) -> List[Dict[str, str]]:
	"""Torii's latest news posts (a few, cached ten minutes); [] when they can't be had."""
	cache = app['news_cache']
	if cache['at'] > time.time() - 600:
		return cache['items']
	items = cache['items']
	try:
		async with app['http'].get(API_URL + '/api/v2/news?limit=4', headers = {
			'Authorization': 'Bearer ' + await app_token(app), 'Accept': 'application/json',
		}, timeout = aiohttp.ClientTimeout(total = 8)) as r:
			if r.status == 200:
				posts = (await r.json()).get('news_posts') or []
				items = [{ 'title': p.get('title', ''), 'slug': p.get('slug', ''), 'date': (p.get('published_at') or '')[:10] } for p in posts[:4]]
	except Exception:
		pass
	cache.update(at = time.time(), items = items)
	return items

async def cached_api(app: web.Application, key: str, path: str, parse: Any, seconds: int = 600) -> Any:
	"""A Torii API answer, parsed, cached a while; the last good one (or []) when it can't be had, asked again in a
	minute. Beatmap search can take well over 8 seconds when it's cold."""
	cache = app['api_cache'].setdefault(key, { 'at': 0.0, 'value': [] })
	if cache['at'] > time.time() - seconds:
		return cache['value']
	ok = False
	try:
		async with app['http'].get(API_URL + '/api/v2' + path, headers = {
			'Authorization': 'Bearer ' + await app_token(app), 'Accept': 'application/json',
		}, timeout = aiohttp.ClientTimeout(total = 20)) as r:
			if r.status == 200:
				cache['value'] = parse(await r.json())
				ok = True
			else:
				print('today: {} answered {}'.format(key, r.status), flush = True)
	except Exception as e:
		print('today: {} failed: {!r}'.format(key, e), flush = True)
	cache['at'] = time.time() if ok else time.time() - seconds + 60
	return cache['value']

async def game_stats(app: web.Application) -> Dict[str, int]:
	"""Who's in osu! now (the spectator's presence feed)."""
	stats = { 'in_game': 0, 'playing': 0 }
	try:
		players = await presence(app)
	except Exception:
		players = []
	stats['in_game'] = len(players)
	stats['playing'] = sum(1 for p in players if p.get('map'))
	return stats

async def presence(app: web.Application) -> List[Dict[str, Any]]:
	"""Everyone signed in to osu! on Torii: [{"user_id", "status", "map"}], from torii-server-spectator (cached a few
	seconds). [] when it isn't set up."""
	if not SPECTATOR_URL or not PRESENCE_TOKEN:
		return []
	cache = app['presence_cache']
	if cache['at'] > time.time() - 5:
		return cache['players']
	async with app['http'].get(SPECTATOR_URL + '/msn/presence', headers = {
		'Authorization': 'Bearer ' + PRESENCE_TOKEN, 'Accept': 'application/json',
	}, timeout = aiohttp.ClientTimeout(total = 10)) as r:
		if r.status != 200:
			raise RuntimeError('presence feed answered {}'.format(r.status))
		players = (await r.json())['players']
	cache.update(at = time.time(), players = players)
	return players

async def _cached(app: web.Application, key: str, seconds: int, fetch: Any) -> Any:
	"""fetch()'s answer, kept a while; the last good one (or []) when it fails, tried again in a minute."""
	cache = app['api_cache'].setdefault(key, { 'at': 0.0, 'value': [] })
	if cache['at'] > time.time() - seconds:
		return cache['value']
	try:
		cache['value'] = await fetch()
		cache['at'] = time.time()
	except Exception as e:
		print('today: {} failed: {!r}'.format(key, e), flush = True)
		cache['at'] = time.time() - seconds + 60
	return cache['value']

async def world_news(app: web.Application) -> List[Dict[str, str]]:
	"""The world's headlines (BBC News' feed, WORLD_NEWS_FEED), as MSN.com had MSNBC's: title and link only."""
	async def fetch() -> List[Dict[str, str]]:
		async with app['http'].get(WORLD_NEWS_FEED, timeout = aiohttp.ClientTimeout(total = 8)) as r:
			r.raise_for_status()
			root = ElementTree.fromstring(await r.read())
		return [{ 'title': (i.findtext('title') or '').strip(), 'link': (i.findtext('link') or '').strip() }
			for i in root.iter('item')][:8]
	return await _cached(app, 'world_news', 900, fetch)

# Open-Meteo's weather codes (WMO), in MSN Weather's words.
WEATHER_WORDS = {
	0: 'Sunny', 1: 'Mostly sunny', 2: 'Partly cloudy', 3: 'Cloudy', 45: 'Fog', 48: 'Fog', 51: 'Drizzle', 53: 'Drizzle',
	55: 'Drizzle', 56: 'Freezing drizzle', 57: 'Freezing drizzle', 61: 'Light rain', 63: 'Rain', 65: 'Heavy rain',
	66: 'Freezing rain', 67: 'Freezing rain', 71: 'Light snow', 73: 'Snow', 75: 'Heavy snow', 77: 'Snow', 80: 'Showers',
	81: 'Showers', 82: 'Heavy showers', 85: 'Snow showers', 86: 'Snow showers', 95: 'T-storms', 96: 'T-storms', 99: 'T-storms',
}

# The same codes as MSN Weather's 2005 pictures (The Weather Channel's numbers, assets/msn/wx/N.gif): day, night.
WEATHER_ICONS = {
	0: (32, 31), 1: (34, 33), 2: (30, 29), 3: (26, 26), 45: (20, 20), 48: (20, 20), 51: (9, 9), 53: (9, 9), 55: (9, 9),
	56: (8, 8), 57: (8, 8), 61: (11, 11), 63: (12, 12), 65: (12, 12), 66: (10, 10), 67: (10, 10), 71: (14, 14),
	73: (16, 16), 75: (41, 41), 77: (13, 13), 80: (11, 11), 81: (11, 11), 82: (12, 12), 85: (46, 46), 86: (46, 46),
	95: (4, 4), 96: (3, 3), 99: (3, 3),
}

def weather_icon(code: int, day: bool = True) -> Optional[int]:
	pair = WEATHER_ICONS.get(code)
	return None if pair is None else pair[0 if day else 1]

async def weather_place(app: web.Application, name: str) -> Optional[Dict[str, Any]]:
	"""A city by name (Open-Meteo's geocoding, no key): its name, country, latitude and longitude, or None."""
	async def fetch() -> Any:
		async with app['http'].get('https://geocoding-api.open-meteo.com/v1/search', params = { 'name': name, 'count': '1' },
				timeout = aiohttp.ClientTimeout(total = 8)) as r:
			r.raise_for_status()
			found = (await r.json()).get('results') or []
		if not found:
			return {}
		f = found[0]
		return { 'name': f.get('name', name), 'country': f.get('country_code', ''), 'lat': f['latitude'], 'lon': f['longitude'] }
	place = await _cached(app, 'place:' + name.lower(), 86400, fetch)
	return place or None

async def weather(app: web.Application, city: str) -> Optional[Dict[str, Any]]:
	"""Now and the next days for a city (Open-Meteo), for Today's weather box; None when it can't be had."""
	place = await weather_place(app, city)
	if place is None:
		return None
	async def fetch() -> Any:
		async with app['http'].get('https://api.open-meteo.com/v1/forecast', params = {
			'latitude': str(place['lat']), 'longitude': str(place['lon']), 'current': 'temperature_2m,weather_code,is_day',
			'daily': 'weather_code,temperature_2m_max,temperature_2m_min', 'timezone': 'auto', 'forecast_days': '4',
		}, timeout = aiohttp.ClientTimeout(total = 8)) as r:
			r.raise_for_status()
			w = await r.json()
		days = w['daily']
		return {
			'now': round(w['current']['temperature_2m']), 'words': WEATHER_WORDS.get(w['current']['weather_code'], ''),
			'icon': weather_icon(w['current']['weather_code'], bool(w['current'].get('is_day', 1))),
			'days': [{
				'day': time.strftime('%a', time.strptime(d, '%Y-%m-%d')), 'words': WEATHER_WORDS.get(c, ''), 'icon': weather_icon(c),
				'high': round(hi), 'low': round(lo),
			} for d, c, hi, lo in zip(days['time'], days['weather_code'], days['temperature_2m_max'], days['temperature_2m_min'])][1:4],
		}
	got = await _cached(app, 'weather:{lat},{lon}'.format(**place), 900, fetch)
	return dict(got, place = place) if got else None

def weather_city(req: web.Request) -> str:
	"""The viewer's city for Today's weather (a cookie, set from the box), else WEATHER_CITY."""
	return (req.cookies.get('today_city') or WEATHER_CITY).strip()[:60] or WEATHER_CITY

async def handle_today_weather(req: web.Request) -> web.Response:
	"""Today's "Change city" box: remembers the city (a year) and goes back to the page it came from."""
	city = req.query.get('city', '').strip()[:60]
	back = '/today/tab' if req.query.get('tab') else '/today'
	res = web.HTTPFound(back)
	if city and await weather_place(req.app, city) is not None:
		res.set_cookie('today_city', city, max_age = 365 * 86400, path = '/', samesite = 'Lax')
	return res

async def top_plays(app: web.Application) -> List[Dict[str, Any]]:
	"""This week's biggest plays on Torii (osu!, by pp) from the scores feed, with names and map titles."""
	async def fetch() -> List[Dict[str, Any]]:
		token = await app_token(app)
		headers = { 'Authorization': 'Bearer ' + token, 'Accept': 'application/json', 'x-api-version': '20240529' }
		timeout = aiohttp.ClientTimeout(total = 15)
		async with app['http'].get(API_URL + '/api/v2/scores', params = { 'ruleset': 'osu' }, headers = headers, timeout = timeout) as r:
			r.raise_for_status()
			scores = [s for s in (await r.json()).get('scores') or [] if s.get('passed') and s.get('pp')]
		week = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(time.time() - 7 * 86400))
		# Each player's best of the week, so one player can't fill the list.
		best = []
		for s in sorted((s for s in scores if (s.get('ended_at') or '') >= week), key = lambda s: -s['pp']):
			if all(b['user_id'] != s['user_id'] for b in best):
				best.append(s)
		best = best[:5]
		if not best:
			return []
		users: Dict[int, str] = {}
		maps: Dict[int, Dict[str, Any]] = {}
		async with app['http'].get(API_URL + '/api/v2/users', params = [('ids[]', str(i)) for i in { s['user_id'] for s in best }],
				headers = headers, timeout = timeout) as r:
			if r.status == 200:
				users = { u['id']: u['username'] for u in (await r.json()).get('users') or [] }
		async with app['http'].get(API_URL + '/api/v2/beatmaps', params = [('ids[]', str(i)) for i in { s['beatmap_id'] for s in best }],
				headers = headers, timeout = timeout) as r:
			if r.status == 200:
				maps = { b['id']: b for b in (await r.json()).get('beatmaps') or [] }
		plays = []
		for s in best:
			b = maps.get(s['beatmap_id']) or {}
			bs = b.get('beatmapset') or {}
			plays.append({
				'user_id': s['user_id'], 'username': users.get(s['user_id'], 'Someone'), 'beatmap_id': s['beatmap_id'],
				'title': '{} [{}]'.format(bs.get('title', 'a map'), b.get('version', '?')) if b else 'a map',
				'pp': '{:,.0f}'.format(s['pp']), 'rank': (s.get('rank') or '').replace('X', 'SS'),
				'mods': ''.join(m.get('acronym', '') for m in s.get('mods') or [] if m.get('acronym') != 'CL'),
				'cover': (bs.get('covers') or {}).get('list@2x') or (bs.get('covers') or {}).get('list'),
			})
		return plays
	return await _cached(app, 'top_plays', 600, fetch)

async def handle_today(req: web.Request) -> web.Response:
	"""Torii Today: what Messenger shows in its MSN Today window and its tab (MsgrConfig, escargot/rebrand.py),
	built on MSN.com's own page and stylesheet from August 2005 (assets/msn): the newest ranked map as the big story,
	news (or more new maps), the top players, who's on Messenger, and a "Torii now" table where the stocks were.
	Messenger's tab (about 260px wide) gets sent to /today/tab by a line of script on the page: the tab and the Today
	window ask for the same address, with the same browser."""
	return await today_page(req, 'today.html')

async def handle_today_tab(req: web.Request) -> web.Response:
	"""Torii Today narrow enough for the tab in Messenger's own window."""
	return await today_page(req, 'today_tab.html')

async def handle_today_plays(req: web.Request) -> web.Response:
	"""The "Top Plays" tab in Messenger's window: the week's biggest plays, the top players and who's in osu! now."""
	return await today_page(req, 'tab_plays.html')

async def handle_help(req: web.Request) -> web.Response:
	"""Help: the questions people ask, on the site (/help) and narrow for the Help tab in Messenger (/help/tab)."""
	if req.path.endswith('/tab'):
		return await today_page(req, 'tab_help.html')
	return await render(req, 'help.html')

async def today_page(req: web.Request, template: str) -> web.Response:
	app = req.app
	people, online_count = await online_people(app)
	maps = await cached_api(app, 'maps', '/beatmapsets/search?s=ranked&sort=ranked_desc', lambda b: [{
		'id': s['id'], 'artist': s.get('artist', ''), 'title': s.get('title', ''), 'creator': s.get('creator', ''),
		'cover': (s.get('covers') or {}).get('card@2x') or (s.get('covers') or {}).get('card'),
		'square': (s.get('covers') or {}).get('list@2x') or (s.get('covers') or {}).get('list'),
	} for s in (b.get('beatmapsets') or [])[:10]])
	players = await cached_api(app, 'players', '/rankings/osu/performance', lambda b: [{
		'id': r['user']['id'], 'username': r['user']['username'], 'avatar': r['user'].get('avatar_url'),
		'pp': '{:,.0f}'.format(r.get('pp') or 0),
	} for r in (b.get('ranking') or [])[:10]])
	world, wx, plays = await asyncio.gather(world_news(app), weather(app, weather_city(req)), top_plays(app))
	html = app['jinja'].get_template(template).render(
		world = world, wx = wx, city = weather_city(req), plays = plays,
		people = people, online_count = online_count, news = await news_items(app), maps = maps, players = players,
		stats = await game_stats(app), total = app['accounts'].count(), newest = app['accounts'].recent(5),
		osu_url = OSU_URL, public_url = PUBLIC_URL, msn_domain = MSN_DOMAIN,
		today = time.strftime('%A, %b %d').replace(' 0', ' '), year = time.strftime('%Y'),
	)
	return web.Response(text = html, content_type = 'text/html')

async def handle_today_player(req: web.Request) -> web.Response:
	"""Today's "Look up a player" box (no scripts in Messenger's browser): their Torii profile."""
	name = req.query.get('u', '').strip()[:32]
	raise web.HTTPFound('{}/users/{}'.format(OSU_URL, quote(name)) if name else '{}/rankings/osu/performance'.format(OSU_URL))

async def handle_headtohead_card(req: web.Request) -> web.Response:
	"""Torii Head-to-Head (apps/headtohead): the two people in the conversation, by their addresses, side by side.
	Only people who show their address on their Torii profile are looked up (anyone could ask this)."""
	links = { l['address'].lower(): l for l in req.app['accounts'].all_links() }
	players = []
	for key in ('me', 'them'):
		link = links.get(req.query.get(key, '').strip().lower())
		if link is None or not link['show_on_profile'] or req.app['accounts'].is_disabled(link):
			players.append({ 'hidden': True, 'address': req.query.get(key, '')[:64] })
			continue
		stats = await cached_api(req.app, 'h2h:{}'.format(link['osu_id']), '/users/{}/osu'.format(link['osu_id']), lambda u: {
			'username': u.get('username', ''), 'avatar': u.get('avatar_url'), 'country': (u.get('country') or {}).get('name', ''),
			'rank': (u.get('statistics') or {}).get('global_rank'), 'pp': (u.get('statistics') or {}).get('pp') or 0,
			'accuracy': (u.get('statistics') or {}).get('hit_accuracy') or 0, 'plays': (u.get('statistics') or {}).get('play_count') or 0,
			'level': ((u.get('statistics') or {}).get('level') or {}).get('current') or 0,
			'hours': round(((u.get('statistics') or {}).get('play_time') or 0) / 3600),
		}, seconds = 300)
		players.append(dict(stats or {}, hidden = not stats, osu_id = link['osu_id'], address = link['address']))
	html = req.app['jinja'].get_template('headtohead_card.html').render(players = players, osu_url = OSU_URL)
	return web.Response(text = html, content_type = 'text/html', headers = { 'Cache-Control': 'no-store' })

async def handle_profile(req: web.Request) -> web.Response:
	"""Messenger's "View profile" (rebrand.py points it here): the person's Torii profile, by their address, or by
	their CID (WLM, when it knows one)."""
	address = (req.query.get('mem') or req.match_info.get('rest') or '').strip().lower()
	links = req.app['accounts'].all_links()
	cid = req.query.get('cid', '').strip().lower()
	if not address and cid:
		link = next((l for l in links if cid in _cid_forms(l.get('msn_uuid') or '')), None)
		address = link['address'].lower() if link is not None else ''
	link = next((l for l in links if l['address'].lower() == address), None) if address else None
	if link is not None and not req.app['accounts'].is_disabled(link):
		card = await profile_card(req.app, link['osu_id'])
		if card is None:
			raise web.HTTPFound('{}/users/{}'.format(OSU_URL, link['osu_id']))
		online = { u['uuid'] for u in await online_users(req.app) }
		return await render(req, 'profile.html', card = card, link = link, is_online = link['msn_uuid'] in online)
	return await render(req, 'page.html', title = 'No profile', paragraphs = [
		'{} has no Torii profile linked.'.format(address) if address else 'Pick someone in Messenger and choose View profile.',
	], links = [('Torii', OSU_URL)])

async def profile_card(app: web.Application, osu_id: int) -> Optional[Dict[str, Any]]:
	"""What Messenger's View profile shows: the player, their osu! numbers and best play (cached five minutes)."""
	async def fetch() -> Any:
		headers = { 'Authorization': 'Bearer ' + await app_token(app), 'Accept': 'application/json' }
		timeout = aiohttp.ClientTimeout(total = 10)
		async with app['http'].get('{}/api/v2/users/{}'.format(API_URL, osu_id), params = { 'key': 'id' }, headers = headers, timeout = timeout) as r:
			if r.status != 200:
				return {}
			u = await r.json()
		mode = u.get('playmode') or 'osu'
		async with app['http'].get('{}/api/v2/users/{}/scores/best'.format(API_URL, osu_id), params = { 'limit': '1', 'mode': mode },
				headers = headers, timeout = timeout) as r:
			best = (await r.json()) if r.status == 200 else []
		st = u.get('statistics') or {}
		top = best[0] if best else None
		return {
			'id': u['id'], 'username': u.get('username', ''), 'avatar': u.get('avatar_url'), 'cover': (u.get('cover') or {}).get('url'),
			'country': (u.get('country') or {}).get('name') or u.get('country_code', ''), 'mode': mode,
			'rank': '#{:,}'.format(st['global_rank']) if st.get('global_rank') else 'Unranked',
			'country_rank': '#{:,}'.format(st['country_rank']) if st.get('country_rank') else '',
			'pp': '{:,.0f}'.format(st.get('pp') or 0), 'accuracy': '{:.2f}%'.format(st.get('hit_accuracy') or 0),
			'plays': '{:,}'.format(st.get('play_count') or 0), 'level': (st.get('level') or {}).get('current'),
			'joined': (u.get('join_date') or '')[:10], 'title': u.get('title') or '',
			'top': {
				'title': _score_title(top), 'pp': '{:,.0f}'.format(top.get('pp') or 0), 'rank': (top.get('rank') or '').replace('X', 'SS'),
				'beatmap_id': (top.get('beatmap') or {}).get('id'),
			} if top else None,
		}
	got = await _cached(app, 'profile:{}'.format(osu_id), 300, fetch)
	return got or None

def _score_title(score: Optional[Dict[str, Any]]) -> str:
	if not score:
		return ''
	beatmap, beatmapset = score.get('beatmap') or {}, score.get('beatmapset') or {}
	return '{} - {} [{}]'.format(beatmapset.get('artist', '?'), beatmapset.get('title', '?'), beatmap.get('version', '?'))

def _cid_forms(uuid: str) -> set:
	"""The ways Messenger may write someone's CID: Escargot's 16 hex digits from their uuid (front/msn/misc.py
	cid_format), that read as a little-endian signed 64-bit number in decimal, and the same number in hex (%I64X)."""
	if len(uuid) < 36:
		return set()
	cid = (uuid[19:23] + uuid[24:36]).lower()
	try:
		n = int.from_bytes(bytes.fromhex(cid), 'little', signed = True)
	except ValueError:
		return set()
	return { cid, str(n), '{:016x}'.format(n & 0xFFFFFFFFFFFFFFFF), '0x{:016x}'.format(n & 0xFFFFFFFFFFFFFFFF) }

FUN_DPS = [{ 'file': f + '.png', 'name': n } for f, n in [
	('grade-ss', 'SS'), ('grade-s', 'S'), ('grade-a', 'A'), ('grade-b', 'B'), ('grade-c', 'C'), ('grade-d', 'D'),
	('mod-hd', 'Hidden'), ('mod-hr', 'Hard Rock'), ('mod-dt', 'Double Time'), ('mod-fl', 'Flashlight'), ('mod-ez', 'Easy'),
	('mod-nf', 'No Fail'), ('hitcircle', 'Hit circle'), ('fc', 'Full combo'), ('pp', 'pp'),
]]
FUN_EMOTICONS = [{ 'file': f + '.png', 'shortcut': s, 'means': m } for f, s, m in [
	('300', '[300]', 'Perfect hit'), ('100', '[100]', 'Good hit'), ('50', '[50]', 'Meh'), ('miss', '[miss]', 'Missed it'),
	('circle', '[circle]', 'A hit circle'), ('ss', '[ss]', 'SS rank'), ('fc', '[fc]', 'Full combo'), ('pp', '[pp]', 'Performance points'),
]]

# Microsoft's own, from messenger.msn.com in 2004-2006 (the Internet Archive): display pictures by category, and
# conversation backgrounds (assets/fun/msn).
MSN_CLASSIC = HERE / 'assets' / 'fun' / 'msn'
MSN_CATEGORIES = [('animals', 'Animals'), ('cartoons', 'Cartoons'), ('smiley', 'Smileys'), ('romance', 'Romance'),
	('sci-fi', 'Sci-Fi'), ('sports', 'Sports'), ('nature', 'Nature'), ('destinations', 'Destinations'), ('games', 'Games'), ('misc', 'Fun Stuff')]

def _pretty(stem: str) -> str:
	"""'DancingPenguin' -> 'Dancing Penguin', 'dolphin' -> 'Dolphin'."""
	words = re.sub(r'(?<=[a-z])(?=[A-Z0-9])', ' ', stem).replace('_', ' ').replace('-', ' ').split()
	return ' '.join(w[:1].upper() + w[1:] for w in words)

def msn_classic() -> Dict[str, Any]:
	tiles = []
	for key, title in MSN_CATEGORIES:
		folder = MSN_CLASSIC / 'tiles' / key
		files = sorted(p.name for p in folder.glob('*') if p.suffix.lower() in ('.png', '.jpg', '.gif')) if folder.is_dir() else []
		if files:
			tiles.append({ 'key': key, 'title': title, 'files': [{ 'file': f, 'name': _pretty(Path(f).stem) } for f in files] })
	folder = MSN_CLASSIC / 'backgrounds'
	backgrounds = [{ 'file': p.name, 'name': _pretty(p.stem) } for p in sorted(folder.glob('*.jpg'))] if folder.is_dir() else []
	return { 'tiles': tiles, 'backgrounds': backgrounds }

MSN_CLASSIC_LIST = msn_classic()

async def handle_fun(req: web.Request) -> web.Response:
	"""Fun & Games: osu! display pictures and emoticons (assets/fun, tools/make_fun_packs.ps1), MSN's own classic
	display pictures and backgrounds, and the games."""
	return await render(req, 'fun.html', dps = FUN_DPS, emoticons = FUN_EMOTICONS, apps = activities.APPS, classic = MSN_CLASSIC_LIST)

async def handle_about(req: web.Request) -> web.Response:
	return await render(req, 'about.html', clients = CLIENTS, unsupported = UNSUPPORTED_CLIENTS)

async def handle_terms(req: web.Request) -> web.Response:
	return await render(req, 'page.html', title = 'Terms of use', paragraphs = [
		"Torii Messenger is part of Torii: Torii's rules apply here too. Be kind, don't spam, don't share other people's details.",
		'Your Messenger account belongs to your Torii account. If that account is restricted, Messenger is turned off for it until the restriction ends.',
		'Messages go through our server to reach the other person; we don\'t read them, but staff can see who is signed in and turn accounts off.',
		'Torii Messenger runs the Escargot server (CC BY-NC 4.0) and works with Microsoft\'s original Messenger, but it isn\'t Microsoft\'s.',
	], links = [('Torii', OSU_URL), ('Your account', '/account')])

async def handle_report(req: web.Request) -> web.Response:
	"""Report Abuse (the footer, Messenger's own "Report abuse"): to Torii's staff, who can turn the account off here."""
	return await render(req, 'page.html', title = 'Report abuse', paragraphs = [
		"Someone bothering you on Messenger? Right-click them and choose Block: they can't message you or see you online.",
		"To report them, tell Torii's staff who it is (their @{} address), when it happened and what they did. Staff can turn their Messenger off.".format(MSN_DOMAIN),
	], links = [('Torii', OSU_URL), ('Your account', '/account')])

async def handle_download(req: web.Request) -> web.Response:
	return await render(req, 'download.html', clients = CLIENTS, installer_base = INSTALLER_BASE, client_notes = CLIENT_NOTES, unsupported = UNSUPPORTED_CLIENTS)

async def handle_patcher_zip(req: web.Request) -> web.Response:
	return web.Response(
		body = req.app['patcher_zip'], content_type = 'application/zip',
		headers = { 'Content-Disposition': 'attachment; filename="torii-msn-patcher.zip"' },
	)

async def handle_setup_exe(req: web.Request) -> web.StreamResponse:
	# installer/ in the repo, built with dotnet build -c Release and copied to downloads/.
	name = 'ToriiMessengerSetup.exe'
	return web.FileResponse(HERE / 'downloads' / name, headers = {
		'Content-Type': 'application/vnd.microsoft.portable-executable',
		'Content-Disposition': 'attachment; filename="{}"'.format(name),
		# Always the newest, never one a browser kept.
		'Cache-Control': 'no-cache',
	})


# Signing in to the site, two ways (/auth/login offers both):
# - with Torii (torii-server's OAuth, scope identify): /auth/torii. Needs HTTPS, so not from Windows XP's and 7's old
#   browsers. The only way to get an address, and how a forgotten Messenger password gets changed.
# - with their MSN address and Messenger password: /auth/msn. Works from those old browsers too, over plain HTTP.

# Where to go after signing in: the account page (anything else is /account).
NEXT_RE = re.compile(r'^/account(\?[A-Za-z0-9=&%._-]*)?$')
# Wrong passwords for one address before it waits (SIGNIN_WINDOW seconds). By address, not by IP: old browsers all
# can reach us through one proxy, so they'd share one.
SIGNIN_TRIES, SIGNIN_WINDOW = 8, 15 * 60

def safe_next(nxt: str) -> str:
	return nxt if NEXT_RE.match(nxt or '') else ''

async def handle_login(req: web.Request) -> web.Response:
	# ?for=friends: straight to Torii, also asking to read their friends list for importing them (handle_callback).
	if req.query.get('for') == 'friends':
		return start_oauth(req)
	if get_session(req).get('osu_id'):
		return web.Response(status = 302, headers = { 'Location': safe_next(req.query.get('next', '')) or '/account' })
	return await signin_page(req)

async def signin_page(req: web.Request, status: int = 200, error: Optional[str] = None, address: str = '', nxt: Optional[str] = None) -> web.Response:
	"""The sign-in page. Its form carries a one-off token also set as a cookie, so other sites can't sign people in."""
	token = secrets.token_urlsafe(16)
	res = await render(
		req, 'signin.html', status = status, error = error, address = address, token = token,
		next = safe_next(req.query.get('next', '') if nxt is None else nxt), oauth_ok = is_https(req),
	)
	res.set_cookie('msn_signin', token, max_age = 1800, secure = is_https(req), httponly = True, samesite = 'Lax', path = '/auth/')
	return res

async def handle_torii_login(req: web.Request) -> web.Response:
	return start_oauth(req)

def start_oauth(req: web.Request) -> web.Response:
	importing = req.query.get('for') == 'friends'
	state = secrets.token_urlsafe(16) + ('.friends' if importing else '')
	res = web.Response(status = 302, headers = { 'Location': API_URL + '/oauth/authorize?' + urlencode({
		'client_id': CLIENT_ID, 'redirect_uri': REDIRECT_URI, 'response_type': 'code',
		'scope': 'identify friends.read' if importing else 'identify', 'state': state,
	}) })
	res.set_cookie('msn_oauth_state', state, max_age = 600, secure = True, httponly = True, samesite = 'Lax', path = '/auth/')
	# ?next=/account...: back there after signing in.
	nxt = safe_next(req.query.get('next', ''))
	if nxt:
		res.set_cookie('msn_next', nxt, max_age = 600, secure = True, httponly = True, samesite = 'Lax', path = '/auth/')
	return res

async def handle_msn_login(req: web.Request) -> web.Response:
	form = await req.post()
	nxt = safe_next(str(form.get('next', '')))
	address = str(form.get('address', '')).strip().lower()
	token = req.cookies.get('msn_signin', '')
	if not token or not hmac.compare_digest(token, str(form.get('token', ''))):
		return await signin_page(req, status = 400, error = 'This sign-in page expired. Please try again.', address = address, nxt = nxt)
	# The name alone is fine: it's always an @msn.shikkesora.com address.
	if address and '@' not in address:
		address += '@' + MSN_DOMAIN
	password = str(form.get('password', ''))

	tries: Dict[str, List[float]] = req.app['signin_tries']
	now = time.time()
	if len(tries) > 10000:
		tries.clear()
	recent = [t for t in tries.get(address, []) if t > now - SIGNIN_WINDOW]
	tries[address] = recent
	if len(recent) >= SIGNIN_TRIES:
		return await signin_page(req, status = 429, error = 'Too many wrong passwords for this address. Please wait a few minutes and try again.', address = address, nxt = nxt)

	accounts: Accounts = req.app['accounts']
	link = accounts.by_address(address) if address else None
	# Escargot's hash takes a moment; not on the event loop.
	ok = await asyncio.get_event_loop().run_in_executor(None, accounts.check_password, link, password)
	if not ok or link is None:
		recent.append(now)
		print('signin: wrong address or password for {}'.format(address[:80]), flush = True)
		return await signin_page(req, status = 401, error = "That address or password isn't right. Use your MSN address and your Messenger password (not your Torii one).", address = address, nxt = nxt)
	if accounts.is_disabled(link):
		return await render(req, 'message.html', status = 403, title = 'Account turned off', text = "Messenger is turned off for this account, so you can't sign in with it.")
	tries.pop(address, None)
	res = web.Response(status = 302, headers = { 'Location': nxt or '/account' })
	# Never staff this way: the staff page goes by Torii's groups, which only a Torii sign-in reads.
	set_session(res, {
		'osu_id': link['osu_id'], 'username': link['osu_username'], 'avatar_url': link['avatar_url'],
		'staff': False, 'via': 'msn',
	}, secure = is_https(req))
	res.del_cookie('msn_signin', path = '/auth/')
	return res

async def handle_callback(req: web.Request) -> web.Response:
	state = req.cookies.get('msn_oauth_state')
	if not state or not hmac.compare_digest(state, req.query.get('state', '')):
		return await render(req, 'message.html', status = 400, title = 'Sign-in expired', text = 'Please sign in again.')
	if 'code' not in req.query:
		return await render(req, 'message.html', status = 400, title = 'Sign-in cancelled', text = "You didn't allow the sign-in, so nothing was changed.")
	http: aiohttp.ClientSession = req.app['http']
	try:
		async with http.post(API_URL + '/oauth/token', data = {
			'client_id': CLIENT_ID, 'client_secret': CLIENT_SECRET, 'code': req.query['code'],
			'grant_type': 'authorization_code', 'redirect_uri': REDIRECT_URI,
		}, headers = { 'Accept': 'application/json' }, timeout = aiohttp.ClientTimeout(total = 15)) as r:
			token = (await r.json()).get('access_token')
		if not token:
			raise ValueError('no access token')
		async with http.get(API_URL + '/api/v2/me', headers = {
			'Authorization': 'Bearer ' + token, 'Accept': 'application/json',
		}, timeout = aiohttp.ClientTimeout(total = 15)) as r:
			me = await r.json()
		osu_id = int(me['id'])
	except Exception:
		return await render(req, 'message.html', status = 502, title = "Couldn't reach Torii", text = 'Please try signing in again in a moment.')

	accounts: Accounts = req.app['accounts']
	if me.get('is_restricted'):
		link = accounts.get(osu_id)
		if link is not None:
			await disable(req.app, link, True)
		return await render(req, 'message.html', status = 403, title = 'Account restricted', text = "Restricted Torii accounts can't use Messenger.")

	if accounts.get(osu_id):
		accounts.refresh_profile(osu_id, me['username'], me.get('avatar_url'))
	target = '/account'
	nxt = safe_next(req.cookies.get('msn_next', ''))
	if accounts.get(osu_id) and nxt:
		target = nxt
	if state.endswith('.friends') and accounts.get(osu_id):
		target = '/account?' + urlencode(await import_friends(req.app, accounts.get(osu_id), token))
	res = web.HTTPFound(target)
	# torii-server marks admins and GMT on /me (is_admin, is_gmt); its groups list may name them too.
	staff = bool(me.get('is_admin') or me.get('is_gmt')) or any(g.get('identifier') in STAFF_GROUPS for g in me.get('groups') or [])
	set_session(res, { 'osu_id': osu_id, 'username': me['username'], 'avatar_url': me.get('avatar_url'), 'staff': staff })
	res.del_cookie('msn_oauth_state', path = '/auth/')
	res.del_cookie('msn_next', path = '/auth/')
	return res

async def import_friends(app: web.Application, link: Dict[str, Any], token: str) -> Dict[str, Any]:
	"""Their Torii friends who have an address, added as Messenger contacts; what happened, for /account."""
	try:
		async with app['http'].get(API_URL + '/api/v2/friends', headers = {
			'Authorization': 'Bearer ' + token, 'Accept': 'application/json',
		}, timeout = aiohttp.ClientTimeout(total = 15)) as r:
			if r.status != 200:
				raise RuntimeError(r.status)
			friends = await r.json()
	except Exception as e:
		print('friends import: reading friends failed:', repr(e), flush = True)
		return { 'done': 'import-failed' }
	# Older API versions list users; newer ones list relations to them.
	friend_ids = { int(f.get('target_id') or f.get('id')) for f in friends if f.get('target_id') or f.get('id') }
	accounts: Accounts = app['accounts']
	theirs = [l for l in accounts.all_links() if l['osu_id'] in friend_ids and not accounts.is_disabled(l)]
	result = { 'added': [], 'already': [] }
	if theirs:
		try:
			async with app['http'].post(ESCARGOT_URL + '/_torii/add-contacts', json = {
				'uuid': link['msn_uuid'], 'contacts': [l['msn_uuid'] for l in theirs],
			}, timeout = aiohttp.ClientTimeout(total = 15)) as r:
				result = await r.json()
		except Exception as e:
			print('friends import: adding contacts failed:', repr(e), flush = True)
			return { 'done': 'import-failed' }
	print('friends import: {} added {}, {} already there, of {} friends'.format(
		link['address'], len(result.get('added', [])), len(result.get('already', [])), len(friend_ids)), flush = True)
	return {
		'done': 'imported', 'added': len(result.get('added', [])), 'already': len(result.get('already', [])),
		'without': len(friend_ids) - len(theirs),
	}

# BanchoBot on everyone's contact list: added at sign-up, and once for the accounts made before (BOT_ADDED marks that
# done, so someone who removes BanchoBot keeps it removed).
BOT_ADDED = Path(os.environ.get('BOT_ADDED_FILE', '/data/banchobot-added-to-all'))

def banchobot_uuid() -> Optional[str]:
	import sqlite3
	import settings
	path = settings.DB.split('sqlite:///', 1)[1]
	with sqlite3.connect('file:{}?mode=ro'.format(path), uri = True, timeout = 10) as db:
		row = db.execute('SELECT uuid FROM t_user WHERE email = ?', ('banchobot@' + MSN_DOMAIN,)).fetchone()
	return row[0] if row else None

async def add_banchobot(app: web.Application, uuids: List[str]) -> int:
	"""BanchoBot added as a contact of each (as "Add a Contact" would); how many got it new."""
	bot = banchobot_uuid()
	if bot is None:
		return 0
	added = 0
	for uuid in uuids:
		if uuid == bot:
			continue
		async with app['http'].post(ESCARGOT_URL + '/_torii/add-contacts', json = { 'uuid': uuid, 'contacts': [bot] },
				timeout = aiohttp.ClientTimeout(total = 15)) as r:
			added += len((await r.json()).get('added') or [])
	return added

async def add_banchobot_to_all(app: web.Application) -> None:
	if BOT_ADDED.exists():
		return
	for attempt in range(10):
		await asyncio.sleep(30)
		try:
			added = await add_banchobot(app, [l['msn_uuid'] for l in app['accounts'].all_links()])
			BOT_ADDED.write_text(time.strftime('%Y-%m-%d %H:%M:%S\n'))
			print('banchobot: added to {} contact lists'.format(added), flush = True)
			return
		except Exception as e:
			print('banchobot: adding to everyone failed: {!r}'.format(e), flush = True)

async def handle_inbox(req: web.Request) -> web.StreamResponse:
	"""Messenger's e-mail links (escargot/patches 0008, 0013) land here: there's no mail, so Torii itself."""
	raise web.HTTPFound(OSU_URL + '/')

async def handle_logout(req: web.Request) -> web.Response:
	session = get_session(req)
	if req.method == 'POST':
		check_csrf(session, await req.post())
	res = web.HTTPFound('/')
	res.del_cookie(SESSION_COOKIE, path = '/')
	return res


# Account

def _signed_in(req: web.Request) -> Dict[str, Any]:
	session = get_session(req)
	if not session.get('osu_id'):
		raise web.HTTPFound('/auth/login')
	return session

async def handle_account(req: web.Request) -> web.Response:
	session = _signed_in(req)
	accounts: Accounts = req.app['accounts']
	link = accounts.get(session['osu_id'])
	if link is None:
		return await render(
			req, 'signup.html', suggestion = accounts.suggest_name(session['username']),
			password_min = PASSWORD_MIN, password_max = PASSWORD_MAX,
		)
	notice = req.query.get('done')
	tab = req.query.get('tab') or NOTICE_TABS.get(notice or '', 'overview')
	return await account_page(req, session, link, tab, notice = notice, imported = {
		k: int(req.query.get(k, '0')) if req.query.get(k, '0').isdigit() else 0 for k in ('added', 'already', 'without')
	})

# The account panel's pages (account.html), and which one each "done" notice belongs on.
ACCOUNT_TABS = ('overview', 'picture', 'password', 'profile', 'friends')
NOTICE_TABS = {
	'created': 'overview', 'picture': 'picture', 'password': 'password', 'profile': 'profile',
	'imported': 'friends', 'import-failed': 'friends',
}

async def account_page(req: web.Request, session: Dict[str, Any], link: Dict[str, Any], tab: str, status: int = 200, **ctx: Any) -> web.Response:
	accounts: Accounts = req.app['accounts']
	if tab not in ACCOUNT_TABS:
		tab = 'overview'
	# The overview's Messenger status.
	status_now = next((u['status'] for u in await online_users(req.app) if u['uuid'] == link['msn_uuid']), None)
	return await render(
		req, 'account.html', status = status, link = link, tab = tab, password_min = PASSWORD_MIN, password_max = PASSWORD_MAX,
		picture = dp_choice(link), classic = MSN_CLASSIC_LIST, disabled = accounts.is_disabled(link),
		messenger_status = STATUS_LABELS.get(status_now, 'Online') if status_now else None,
		member_since = (link.get('created_at') or '')[:10], via_msn = session.get('via') == 'msn',
		oauth_ok = is_https(req), **ctx,
	)

async def handle_signup(req: web.Request) -> web.Response:
	session = _signed_in(req)
	form = await req.post()
	check_csrf(session, form)
	accounts: Accounts = req.app['accounts']
	if accounts.get(session['osu_id']):
		raise web.HTTPFound('/account')

	name = str(form.get('name', '')).strip().lower()
	password = str(form.get('password', ''))
	show = form.get('show_on_profile') == '1'
	problem = accounts.address_problem(name) or accounts.password_problem(password, str(form.get('confirm', '')))
	if problem:
		return await render(
			req, 'signup.html', status = 400, suggestion = name, error = problem, show_on_profile = show,
			password_min = PASSWORD_MIN, password_max = PASSWORD_MAX,
		)
	async with req.app['signup_lock']:
		accounts.create(session['osu_id'], session['username'], session.get('avatar_url'), name, password, show)
	asyncio.ensure_future(sync_avatars(req.app, session['osu_id']))
	link = accounts.get(session['osu_id'])
	if link is not None:
		asyncio.ensure_future(_add_banchobot_quietly(req.app, link['msn_uuid']))
	raise web.HTTPFound('/account?done=created')

async def _add_banchobot_quietly(app: web.Application, uuid: str) -> None:
	try:
		await add_banchobot(app, [uuid])
	except Exception as e:
		print('banchobot: adding to a new account failed: {!r}'.format(e), flush = True)

async def handle_password(req: web.Request) -> web.Response:
	session = _signed_in(req)
	form = await req.post()
	check_csrf(session, form)
	accounts: Accounts = req.app['accounts']
	link = accounts.get(session['osu_id'])
	if link is None:
		raise web.HTTPFound('/account')
	password = str(form.get('password', ''))
	problem = accounts.password_problem(password, str(form.get('confirm', '')))
	# Signed in with the Messenger password itself (maybe over plain HTTP): changing it takes the current one too.
	# Signed in with Torii, it doesn't: that's how a forgotten Messenger password gets changed.
	if not problem and session.get('via') == 'msn':
		tries: Dict[str, List[float]] = req.app['signin_tries']
		recent = [t for t in tries.get(link['address'], []) if t > time.time() - SIGNIN_WINDOW]
		if len(recent) >= SIGNIN_TRIES:
			problem = 'Too many wrong passwords for this address. Please wait a few minutes and try again.'
		elif not await asyncio.get_event_loop().run_in_executor(None, accounts.check_password, link, str(form.get('current', ''))):
			tries[link['address']] = recent + [time.time()]
			problem = "Your current password isn't right."
	if problem:
		return await account_page(req, session, link, 'password', status = 400, password_error = problem)
	accounts.set_password(link, password)
	raise web.HTTPFound('/account?done=password')

async def handle_display_picture(req: web.Request) -> web.Response:
	"""Their Torii avatar as a Messenger display picture (96x96 PNG, square-cropped). MSN 7 picks its own
	picture and sends it to contacts itself, so the server can't set it: people set this one in Messenger."""
	session = _signed_in(req)
	avatar_url = session.get('avatar_url')
	link = req.app['accounts'].get(session['osu_id'])
	if link is not None and link['avatar_url']:
		avatar_url = link['avatar_url']
	if not avatar_url:
		raise web.HTTPNotFound(text = "You don't have a Torii avatar yet.")
	try:
		async with req.app['http'].get(avatar_url, timeout = aiohttp.ClientTimeout(total = 10)) as r:
			if r.status != 200:
				raise ValueError(r.status)
			data = await read_capped(r)
		if len(data) > 5 * 1024 * 1024:
			raise ValueError('too big')
		png = await asyncio.get_event_loop().run_in_executor(None, _display_picture, data)
	except Exception:
		return await render(req, 'message.html', status = 502, title = "Couldn't get your avatar", text = 'Please try again in a moment.')
	name = re.sub(r'[^A-Za-z0-9_-]', '', session.get('username', '')) or 'avatar'
	return web.Response(body = png, content_type = 'image/png', headers = {
		'Content-Disposition': 'attachment; filename="{}-msn.png"'.format(name),
	})

async def read_capped(r: aiohttp.ClientResponse, limit: int = 5 * 1024 * 1024) -> bytes:
	"""A response's body, but no more than limit + 1 bytes (so callers can tell it was too big). content.read(n)
	only gives back what has arrived so far, which cut avatars short."""
	data = b''
	while len(data) <= limit:
		chunk = await r.content.read(64 * 1024)
		if not chunk:
			break
		data += chunk
	return data

def _display_picture(data: bytes) -> bytes:
	from PIL import Image
	img = Image.open(io.BytesIO(data))
	img.seek(0)  # first frame of a GIF
	img = img.convert('RGBA')
	side = min(img.size)
	left, top = (img.width - side) // 2, (img.height - side) // 2
	img = img.crop((left, top, left + side, top + side)).resize((96, 96), Image.LANCZOS)
	out = io.BytesIO()
	img.save(out, 'PNG')
	return out.getvalue()

async def handle_profile_setting(req: web.Request) -> web.Response:
	session = _signed_in(req)
	form = await req.post()
	check_csrf(session, form)
	accounts: Accounts = req.app['accounts']
	if accounts.get(session['osu_id']) is None:
		raise web.HTTPFound('/account')
	accounts.set_show_on_profile(session['osu_id'], form.get('show_on_profile') == '1')
	accounts.set_now_playing(session['osu_id'], form.get('now_playing') == '1')
	accounts.set_alerts(session['osu_id'], { name: form.get(name) == '1' for name in ALERTS })
	req.app['media_state']['sent'] = None  # send the lines again on the next round
	raise web.HTTPFound('/account?done=profile')

async def handle_picture_choice(req: web.Request) -> web.Response:
	"""Their Messenger display picture (WLM 8.5+): their Torii avatar, a classic MSN picture, or what they set in
	Messenger. Choosing here replaces a picture set in Messenger; Messenger takes it at the next sign-in."""
	session = _signed_in(req)
	form = await req.post()
	check_csrf(session, form)
	accounts: Accounts = req.app['accounts']
	if accounts.get(session['osu_id']) is None:
		raise web.HTTPFound('/account')
	choice = str(form.get('picture', ''))
	if choice not in ('avatar', 'messenger') and classic_picture(choice) is None:
		raise web.HTTPBadRequest(text = 'Pick a picture.')
	accounts.set_dp_choice(session['osu_id'], choice)
	await sync_avatars(req.app, session['osu_id'], force = True)
	raise web.HTTPFound('/account?done=picture')


# Staff (Torii admins and GMT): look up accounts, reset passwords, turn accounts off/on, sign them out,
# message everyone online through BanchoBot. Every action goes in the staff log.

def _staff(req: web.Request) -> Dict[str, Any]:
	session = _signed_in(req)
	if not session.get('staff'):
		raise web.HTTPForbidden(text = 'Staff only.')
	return session

async def handle_staff(req: web.Request) -> web.Response:
	_staff(req)
	accounts: Accounts = req.app['accounts']
	query = req.query.get('q', '').strip()
	results = accounts.search(query) if query else []
	online = { u['uuid'] for u in await online_users(req.app) }
	for row in results:
		row['disabled'] = accounts.is_disabled(row)
		row['online'] = row['msn_uuid'] in online
	return await render(
		req, 'staff.html', query = query, results = results, recent = accounts.recent(),
		log = accounts.staff_log(), msg = req.query.get('msg'),
	)

async def handle_staff_action(req: web.Request) -> web.Response:
	session = _staff(req)
	form = await req.post()
	check_csrf(session, form)
	accounts: Accounts = req.app['accounts']
	action = str(form.get('action', ''))
	try:
		link = accounts.get(int(str(form.get('osu_id', ''))))
	except ValueError:
		link = None
	if link is None:
		raise web.HTTPFound('/staff?msg=' + quote('No such account.'))
	back = '/staff?' + urlencode({ 'q': link['address'], 'msg': '' })

	def note(what: str, detail: Optional[str] = None) -> None:
		accounts.log(session['osu_id'], session['username'], what, link['address'], detail)

	if action == 'reset_password':
		password = secrets.token_urlsafe(9)[:12]
		accounts.set_password(link, password)
		note('reset the password')
		# Shown once, here; never in a link.
		return await render(req, 'message.html', title = 'New Messenger password',
			text = 'The new password for {} is: {}  (it won\'t be shown again; they can change it on their account page).'.format(link['address'], password))
	if action == 'off':
		accounts.set_staff_off(link['osu_id'], True)
		await disable(req.app, accounts.get(link['osu_id']), True)
		note('turned off', str(form.get('reason', '')).strip()[:200] or None)
		raise web.HTTPFound(back + quote('Turned off and signed out.'))
	if action == 'on':
		accounts.set_staff_off(link['osu_id'], False)
		await disable(req.app, accounts.get(link['osu_id']), False)
		note('turned on')
		raise web.HTTPFound(back + quote('Turned on (if their Torii account is restricted, the next check turns it off again).'))
	if action == 'kick':
		async with req.app['http'].post(ESCARGOT_URL + '/_torii/kick', json = { 'uuid': link['msn_uuid'] }, timeout = aiohttp.ClientTimeout(total = 5)) as r:
			kicked = (await r.json()).get('kicked', 0)
		note('signed out')
		raise web.HTTPFound(back + quote('Signed out ({} {}).'.format(kicked, 'session' if kicked == 1 else 'sessions')))
	raise web.HTTPFound('/staff')

async def handle_staff_broadcast(req: web.Request) -> web.Response:
	session = _staff(req)
	form = await req.post()
	check_csrf(session, form)
	text = str(form.get('text', '')).strip()[:1000]
	if not text:
		raise web.HTTPFound('/staff')
	with BOT_OUTBOX.open('a', encoding = 'utf-8') as f:
		f.write(json.dumps({ 'to': 'online', 'text': text }) + '\n')
	req.app['accounts'].log(session['osu_id'], session['username'], 'messaged everyone online', None, text[:200])
	raise web.HTTPFound('/staff?msg=' + quote('BanchoBot is sending it to everyone online.'))


# For Torii's profile pages: a player's address, when they show it.

async def handle_api_user(req: web.Request) -> web.Response:
	try:
		osu_id = int(req.match_info['osu_id'])
	except ValueError:
		raise web.HTTPNotFound()
	link = req.app['accounts'].get(osu_id)
	if link is None or not link['show_on_profile'] or req.app['accounts'].is_disabled(link):
		return web.json_response({ 'error': 'not found' }, status = 404, headers = { 'Cache-Control': 'public, max-age=60' })
	online = { u['uuid'] for u in await online_users(req.app) }
	return web.json_response(
		{ 'address': link['address'], 'online': link['msn_uuid'] in online },
		headers = { 'Cache-Control': 'public, max-age=60' },
	)


# Restrictions: Messenger follows the Torii account. Restricted or deleted -> turned off and signed out;
# back in good standing -> turned on again. torii-server's /api/v2/users?ids[] leaves out restricted and
# deactivated accounts, so whoever is missing from a good answer is the one to turn off.

RESTRICTION_CHECK_SECONDS = 600

async def disable(app: web.Application, link: Dict[str, Any], disabled: bool) -> None:
	accounts: Accounts = app['accounts']
	if not accounts.set_disabled(link, disabled):
		return
	print('restrictions: {} {} (osu {})'.format('turned off' if disabled else 'turned on', link['address'], link['osu_id']), flush = True)
	if disabled:
		try:
			async with app['http'].post(ESCARGOT_URL + '/_torii/kick', json = { 'uuid': link['msn_uuid'] }, timeout = aiohttp.ClientTimeout(total = 5)) as r:
				await r.read()
		except Exception as e:
			print('restrictions: kick failed for', link['address'], repr(e), flush = True)

async def app_token(app: web.Application) -> str:
	"""A client-credentials token (scope public) for reading other players, kept until shortly before it expires."""
	cached = app['app_token']
	if cached['expires'] > time.time() + 60:
		return cached['token']
	async with app['http'].post(API_URL + '/oauth/token', data = {
		'client_id': CLIENT_ID, 'client_secret': CLIENT_SECRET, 'grant_type': 'client_credentials', 'scope': 'public',
	}, headers = { 'Accept': 'application/json' }, timeout = aiohttp.ClientTimeout(total = 15)) as r:
		body = await r.json()
	if 'access_token' not in body:
		raise RuntimeError('no client token: {}'.format(body.get('error') or r.status))
	cached.update(token = body['access_token'], expires = time.time() + int(body.get('expires_in', 3600)))
	return cached['token']

async def check_restrictions(app: web.Application) -> None:
	accounts: Accounts = app['accounts']
	links = accounts.all_links()
	if not links:
		return
	token = await app_token(app)
	good: set = set()
	for i in range(0, len(links), 50):
		batch = links[i:i + 50]
		query = '&'.join('ids[]={}'.format(l['osu_id']) for l in batch)
		async with app['http'].get(API_URL + '/api/v2/users?' + query, headers = {
			'Authorization': 'Bearer ' + token, 'Accept': 'application/json',
		}, timeout = aiohttp.ClientTimeout(total = 20)) as r:
			if r.status != 200:
				raise RuntimeError('users lookup answered {}'.format(r.status))
			body = await r.json()
		good.update(int(u['id']) for u in body.get('users', []))
		# Freshen names and avatars while we're here.
		for u in body.get('users', []):
			for l in batch:
				if l['osu_id'] == int(u['id']) and (l['osu_username'] != u.get('username') or l['avatar_url'] != u.get('avatar_url')):
					accounts.refresh_profile(l['osu_id'], u.get('username') or l['osu_username'], u.get('avatar_url'))
	missing = [l for l in links if l['osu_id'] not in good]
	# A broken answer would look like everyone vanished: don't act on that.
	if len(links) >= 4 and len(missing) > len(links) // 2:
		print('restrictions: {} of {} missing from Torii, skipping this round'.format(len(missing), len(links)), flush = True)
		return
	for link in links:
		await disable(app, link, link['osu_id'] not in good or bool(link['staff_off']))

async def restriction_loop(app: web.Application) -> None:
	await asyncio.sleep(15)
	while True:
		try:
			await check_restrictions(app)
		except asyncio.CancelledError:
			raise
		except Exception as e:
			print('restrictions: check failed:', repr(e), flush = True)
		await asyncio.sleep(RESTRICTION_CHECK_SECONDS)


# Display pictures for WLM 8.5+: the Torii avatar as the stored picture (avatars.py).

AVATAR_SECONDS = 1800

def dp_choice(link: Dict[str, Any]) -> str:
	"""Their display picture choice: 'avatar', 'messenger' or 'msn/<category>/<file>' (accounts.py)."""
	return link.get('dp_choice') or ('avatar' if link['use_avatar'] else 'messenger')

def classic_picture(choice: str) -> Optional[Path]:
	"""The file for an 'msn/<category>/<file>' choice, when it's one of the classic pictures we have."""
	parts = choice.split('/')
	if len(parts) != 3 or parts[0] != 'msn':
		return None
	for cat in MSN_CLASSIC_LIST['tiles']:
		if cat['key'] == parts[1] and any(d['file'] == parts[2] for d in cat['files']):
			return MSN_CLASSIC / 'tiles' / parts[1] / parts[2]
	return None

async def sync_avatars(app: web.Application, only_osu_id: Optional[int] = None, force: bool = False) -> None:
	"""Puts each account's chosen picture where WLM 8.5+ fetches it. A picture they set in Messenger since is left
	alone, unless force (they just chose on the site)."""
	accounts: Accounts = app['accounts']
	for link in accounts.all_links():
		if only_osu_id is not None and link['osu_id'] != only_osu_id:
			continue
		choice = dp_choice(link)
		if choice == 'messenger' or not (force or avatars.is_ours_or_empty(link)):
			continue
		try:
			if choice == 'avatar':
				if not link['avatar_url']:
					continue
				async with app['http'].get(link['avatar_url'], timeout = aiohttp.ClientTimeout(total = 15)) as r:
					if r.status != 200:
						continue
					data = await read_capped(r)
			else:
				path = classic_picture(choice)
				if path is None:
					continue
				data = path.read_bytes()
			if len(data) > 5 * 1024 * 1024:
				continue
			pictures = await asyncio.get_event_loop().run_in_executor(None, avatars.render, data)
		except Exception as e:
			print('avatars: {} failed: {!r}'.format(link['address'], e), flush = True)
			continue
		if avatars.current_hash(link['msn_uuid']) == hashlib.sha256(pictures['']).hexdigest():
			if link['dp_hash'] != hashlib.sha256(pictures['']).hexdigest():
				accounts.set_dp_hash(link['osu_id'], hashlib.sha256(pictures['']).hexdigest())
			continue
		digest = avatars.store(link['msn_uuid'], pictures)
		accounts.set_dp_hash(link['osu_id'], digest)
		print('avatars: stored the picture for', link['address'], flush = True)

async def avatar_loop(app: web.Application) -> None:
	await asyncio.sleep(30)
	while True:
		try:
			await sync_avatars(app)
		except asyncio.CancelledError:
			raise
		except Exception as e:
			print('avatars: round failed:', repr(e), flush = True)
		await asyncio.sleep(AVATAR_SECONDS)


# Now playing: what each player is playing in osu! (the spectator's presence feed) as their Messenger
# "what I'm listening to" line, shown by Messenger 7.5 and newer.

NOW_PLAYING_SECONDS = 15

async def update_now_playing(app: web.Application) -> None:
	players = await presence(app)
	maps = { int(p['user_id']): p['map'] for p in players if p.get('map') }
	app['in_game'] = { int(p['user_id']) for p in players }
	accounts: Accounts = app['accounts']
	playing = {}
	for link in accounts.all_links():
		if link['now_playing'] and link['osu_id'] in maps:
			playing[link['msn_uuid']] = maps[link['osu_id']][:200]
	state = app['media_state']
	# Unchanged lines aren't sent again, except every few minutes (Escargot forgets them when it restarts).
	if playing == state['sent'] and state['at'] > time.time() - 300:
		return
	async with app['http'].post(ESCARGOT_URL + '/_torii/media', json = { 'playing': playing }, timeout = aiohttp.ClientTimeout(total = 5)) as r:
		await r.read()
	state.update(sent = playing, at = time.time())

async def now_playing_loop(app: web.Application) -> None:
	failures = 0
	while True:
		try:
			await update_now_playing(app)
			failures = 0
		except asyncio.CancelledError:
			raise
		except Exception as e:
			failures += 1
			if failures in (1, 20) or failures % 240 == 0:
				print('now playing: update failed ({}x): {!r}'.format(failures, e), flush = True)
		await asyncio.sleep(NOW_PLAYING_SECONDS)


# App

def build_patcher_zip() -> bytes:
	buf = io.BytesIO()
	with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as z:
		for f in sorted(PATCHER_DIR.iterdir()):
			if f.is_file():
				z.write(f, 'torii-msn-patcher/' + f.name)
	return buf.getvalue()

@web.middleware
async def language(req: web.Request, handler: Any) -> web.StreamResponse:
	"""The page's language for the whole request (i18n.py), so messages made before render() are translated too."""
	i18n.set_language(i18n.pick(req.cookies.get('lang', ''), req.headers.get('Accept-Language', '')))
	return await handler(req)

@web.middleware
async def security_headers(req: web.Request, handler: Any) -> web.StreamResponse:
	res = await handler(req)
	res.headers.setdefault('X-Content-Type-Options', 'nosniff')
	res.headers.setdefault('Referrer-Policy', 'same-origin')
	res.headers.setdefault('X-Frame-Options', 'DENY')
	return res

async def on_startup(app: web.Application) -> None:
	app['http'] = aiohttp.ClientSession(headers = { 'User-Agent': 'torii-msn-web' })
	app['restriction_task'] = asyncio.ensure_future(restriction_loop(app))
	app['now_playing_task'] = asyncio.ensure_future(now_playing_loop(app)) if SPECTATOR_URL and PRESENCE_TOKEN else None
	app['avatar_task'] = asyncio.ensure_future(avatar_loop(app))
	app['banchobot_task'] = asyncio.ensure_future(add_banchobot_to_all(app))

async def on_cleanup(app: web.Application) -> None:
	app['restriction_task'].cancel()
	app['avatar_task'].cancel()
	app['banchobot_task'].cancel()
	if app['now_playing_task'] is not None:
		app['now_playing_task'].cancel()
	await app['http'].close()

def create_app() -> web.Application:
	app = web.Application(middlewares = [language, security_headers])
	app['jinja'] = jinja2.Environment(
		loader = jinja2.FileSystemLoader(str(HERE / 'templates')),
		autoescape = jinja2.select_autoescape(default = True),
	)
	# Every template (and its macros) can write _('...') for text in the page's language (i18n.py).
	app['jinja'].globals['_'] = i18n.gettext
	app['accounts'] = Accounts(os.environ['LINKS_DB'], MSN_DOMAIN)
	app['online_cache'] = { 'at': 0.0, 'users': [] }
	app['signup_lock'] = asyncio.Lock()
	# Wrong Messenger passwords on the site's sign-in, by address (handle_msn_login).
	app['signin_tries'] = {}
	app['app_token'] = { 'token': '', 'expires': 0.0 }
	app['media_state'] = { 'sent': None, 'at': 0.0 }
	app['in_game'] = set()
	app['presence_cache'] = { 'at': 0.0, 'players': [] }
	app['news_cache'] = { 'at': 0.0, 'items': [] }
	app['api_cache'] = {}
	app['patcher_zip'] = build_patcher_zip()
	app.on_startup.append(on_startup)
	app.on_cleanup.append(on_cleanup)
	app.router.add_get('/', handle_index)
	app.router.add_get('/download', handle_download)
	app.router.add_get('/today', handle_today)
	app.router.add_get('/today/player', handle_today_player)
	app.router.add_get('/today/tab', handle_today_tab)
	app.router.add_get('/today/weather', handle_today_weather)
	app.router.add_get('/today/plays', handle_today_plays)
	app.router.add_get('/help', handle_help)
	app.router.add_get('/help/tab', handle_help)
	app.router.add_get('/about', handle_about)
	app.router.add_get('/fun', handle_fun)
	app.router.add_get('/theme/{value}', handle_theme)
	app.router.add_get('/lang/{value}', handle_theme)
	app.router.add_get('/terms', handle_terms)
	app.router.add_get('/report', handle_report)
	app.router.add_get('/profile', handle_profile)
	app.router.add_get('/profile/{rest:.*}', handle_profile)
	app.router.add_get('/download/torii-msn-patcher.zip', handle_patcher_zip)
	app.router.add_get('/download/ToriiMessengerSetup.exe', handle_setup_exe)
	app.router.add_get('/inbox', handle_inbox)
	app.router.add_get('/auth/login', handle_login)
	app.router.add_get('/auth/torii', handle_torii_login)
	app.router.add_post('/auth/msn', handle_msn_login)
	app.router.add_get('/auth/callback', handle_callback)
	app.router.add_post('/auth/logout', handle_logout)
	app.router.add_get('/account', handle_account)
	app.router.add_post('/account/signup', handle_signup)
	app.router.add_post('/account/password', handle_password)
	app.router.add_post('/account/profile', handle_profile_setting)
	app.router.add_post('/account/picture', handle_picture_choice)
	app.router.add_get('/account/display-picture.png', handle_display_picture)
	app.router.add_get('/staff', handle_staff)
	app.router.add_post('/staff/action', handle_staff_action)
	app.router.add_post('/staff/broadcast', handle_staff_broadcast)
	app.router.add_get('/torii-api/users/{osu_id}', handle_api_user)
	app.router.add_static('/assets', str(HERE / 'assets'))
	# Messenger's Games and Activities menus (activities.py) and the apps themselves (apps/).
	app['public_url'] = PUBLIC_URL
	activities.add_routes(app)
	app.router.add_get('/activities/headtohead/card', handle_headtohead_card)
	app.router.add_static('/activities', str(HERE / 'apps'))
	return app

def main() -> None:
	web.run_app(create_app(), host = '127.0.0.1', port = int(os.environ.get('WEB_PORT', '8090')), access_log = None)
