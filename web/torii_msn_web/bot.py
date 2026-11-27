"""BanchoBot on Messenger: banchobot@msn.shikkesora.com answers !stats, !recent, !best, !online and !help from Torii.

Signs in to Escargot like a Messenger client (MSNP8, as MSN 6/7), accepts every contact request, and replies in
chats. It knows who's asking from their @msn.shikkesora.com address. The account is made on first start; its password
is kept in BOT_PASSWORD_FILE. Run: python -m torii_msn_web.bot
"""
import asyncio
import hashlib
import os
import random
import re
import secrets
import time
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote

import aiohttp

from core.conn import Conn
from core.db import User as DBUser
from util import hash as esc_hash, misc
import settings
from torii_msn_web.accounts import Accounts

OSU_URL = os.environ['OSU_URL'].rstrip('/')
# torii-server itself (OAuth and the API), when it isn't on the website's host.
API_URL = (os.environ.get('OSU_API_URL') or OSU_URL).rstrip('/')
MSN_DOMAIN = os.environ['MSN_DOMAIN']
CLIENT_ID = os.environ['MSN_OAUTH_CLIENT_ID']
CLIENT_SECRET = os.environ['MSN_OAUTH_CLIENT_SECRET']
PRESENCE_TOKEN = os.environ.get('MSN_PRESENCE_TOKEN', '')
# torii-server-spectator, for who's in osu! (its /msn/presence).
SPECTATOR_URL = os.environ.get('SPECTATOR_URL', '').rstrip('/')
ESCARGOT_HOST = os.environ.get('ESCARGOT_HOST', '127.0.0.1')
ESCARGOT_HTTP = os.environ.get('ESCARGOT_URL', 'http://127.0.0.1:8081').rstrip('/')
PASSWORD_FILE = os.environ.get('BOT_PASSWORD_FILE', '/data/banchobot-password')

BOT_NAME = 'banchobot'
BOT_EMAIL = '{}@{}'.format(BOT_NAME, MSN_DOMAIN)
BOT_FRIENDLY = 'BanchoBot'
# MSNP8's challenge answer (QRY), for the client id msmsgs@msnmsgr.com.
CHL_ID, CHL_KEY = 'msmsgs@msnmsgr.com', 'Q1P7W2E4J9R8U3S5'

RULESETS = { 'osu': 'osu', 'std': 'osu', 'standard': 'osu', 'taiko': 'taiko', 'catch': 'fruits', 'ctb': 'fruits', 'fruits': 'fruits', 'mania': 'mania' }
# Relax and Autopilot: Torii's own modes, which torii-server's API answers by these names (osurx, taikorx, fruitsrx, osuap).
VARIANTS = { 'rx': 'rx', 'relax': 'rx', 'ap': 'ap', 'autopilot': 'ap' }
VARIANT_MODES = { ('osu', 'rx'): 'osurx', ('taiko', 'rx'): 'taikorx', ('fruits', 'rx'): 'fruitsrx', ('osu', 'ap'): 'osuap' }
RULESET_NAMES = { 'osu': 'osu!', 'taiko': 'osu!taiko', 'fruits': 'osu!catch', 'mania': 'osu!mania',
	'osurx': 'osu! Relax', 'taikorx': 'osu!taiko Relax', 'fruitsrx': 'osu!catch Relax', 'osuap': 'osu! Autopilot' }

HELP = (
	"Hi! I'm BanchoBot. Try:\r\n"
	"!stats [player] [osu/taiko/catch/mania] [rx/ap]: rank, pp and accuracy\r\n"
	"!recent [player] [mode]: the last play (from the past day)\r\n"
	"!best [player] [mode]: the top play\r\n"
	"Add rx for Relax (osu!, taiko, catch) or ap for Autopilot, like !best rx or !stats taiko rx\r\n"
	"!online: who's in osu! right now\r\n"
	"Leave out the player to see your own."
)


def log(*args: Any) -> None:
	print(time.strftime('%H:%M:%S'), 'bot:', *args, flush = True)


# The account

def ensure_account() -> str:
	"""The bot's Messenger account, made on first start; returns its password."""
	conn = Conn(settings.DB)
	password = None
	if os.path.exists(PASSWORD_FILE):
		with open(PASSWORD_FILE) as f:
			password = f.read().strip() or None
	with conn.session() as sess:
		user = sess.query(DBUser).filter(DBUser.email == BOT_EMAIL).one_or_none()
		if user is not None and password is not None:
			return password
		password = secrets.token_hex(8)
		if user is None:
			user = DBUser(
				uuid = misc.gen_uuid(), email = BOT_EMAIL, username = BOT_NAME, verified = True,
				friendly_name = BOT_FRIENDLY, groups = {}, settings = {},
			)
			log('made the account', BOT_EMAIL)
		user.password = esc_hash.hasher.encode(password)
		sess.add(user)
	old = os.umask(0o077)
	try:
		with open(PASSWORD_FILE, 'w') as f:
			f.write(password)
	finally:
		os.umask(old)
	return password


# Torii

class Torii:
	def __init__(self, http: aiohttp.ClientSession) -> None:
		self.http = http
		self.token = ''
		self.expires = 0.0
		self.accounts = Accounts(os.environ['LINKS_DB'], MSN_DOMAIN)

	async def _headers(self) -> Dict[str, str]:
		if self.expires < time.time() + 60:
			async with self.http.post(API_URL + '/oauth/token', data = {
				'client_id': CLIENT_ID, 'client_secret': CLIENT_SECRET, 'grant_type': 'client_credentials', 'scope': 'public',
			}, headers = { 'Accept': 'application/json' }, timeout = aiohttp.ClientTimeout(total = 15)) as r:
				body = await r.json()
			self.token = body['access_token']
			self.expires = time.time() + int(body.get('expires_in', 3600))
		return { 'Authorization': 'Bearer ' + self.token, 'Accept': 'application/json', 'x-api-version': '20240529' }

	async def get(self, path: str) -> Tuple[int, Any]:
		async with self.http.get(API_URL + '/api/v2' + path, headers = await self._headers(), timeout = aiohttp.ClientTimeout(total = 15)) as r:
			return r.status, (await r.json() if r.content_type == 'application/json' else None)

	def osu_id_for(self, email: str) -> Optional[int]:
		for link in self.accounts.all_links():
			if link['address'].lower() == email.lower():
				return link['osu_id']
		return None


def _who(args: List[str], sender_osu_id: Optional[int]) -> Tuple[Optional[str], str, Optional[str]]:
	"""(the player as an API key, the ruleset or Relax/Autopilot mode, an error). The mode words come last, in either
	order: "taiko rx", "rx taiko", "rx"."""
	ruleset, variant = 'osu', None
	for _ in range(2):
		word = args[-1].lower() if args else ''
		if word in RULESETS and ruleset == 'osu':
			ruleset = RULESETS[args.pop().lower()]
		elif word in VARIANTS and variant is None:
			variant = VARIANTS[args.pop().lower()]
	if variant is not None:
		mode = VARIANT_MODES.get((ruleset, variant))
		if mode is None:
			return None, ruleset, ("Autopilot is only for osu!." if variant == 'ap' else "Relax has no osu!mania.")
		ruleset = mode
	name = ' '.join(args).strip()
	if name:
		return '@' + quote(name), ruleset, None
	if sender_osu_id is None:
		return None, ruleset, "I don't know who you are on Torii. Add a player name, or get your address at https://{}/".format(MSN_DOMAIN)
	return str(sender_osu_id), ruleset, None


def _mods(score: Dict[str, Any]) -> str:
	mods = [m.get('acronym', '') if isinstance(m, dict) else str(m) for m in score.get('mods') or []]
	mods = [m for m in mods if m and m != 'CL']
	return ' +' + ''.join(mods) if mods else ''


def _score_line(score: Dict[str, Any]) -> str:
	beatmap, beatmapset = score.get('beatmap') or {}, score.get('beatmapset') or {}
	title = '{} - {} [{}]'.format(beatmapset.get('artist', '?'), beatmapset.get('title', '?'), beatmap.get('version', '?'))
	acc = score.get('accuracy')
	parts = [score.get('rank', '?'), '{:.2f}%'.format(acc * 100) if isinstance(acc, (int, float)) else None]
	if score.get('pp'):
		parts.append('{:,.0f}pp'.format(score['pp']))
	if score.get('max_combo'):
		parts.append('{:,}x'.format(score['max_combo']))
	if score.get('passed') is False:
		parts.append('failed')
	return '{}{} · {}'.format(title, _mods(score), ' · '.join(p for p in parts if p))


async def answer(torii: Torii, sender: str, text: str) -> Optional[str]:
	text = text.strip()
	if not text:
		return None
	if not text.startswith('!'):
		return random.choice(['Type !help to see what I can do.', 'I only speak commands, sorry! Try !help.'])
	command, *args = text[1:].split()
	command = command.lower()
	sender_id = torii.osu_id_for(sender)

	if command in ('help', 'h', 'commands'):
		return HELP

	if command in ('stats', 's', 'profile'):
		key, ruleset, error = _who(args, sender_id)
		if error:
			return error
		status, user = await torii.get('/users/{}/{}'.format(key, ruleset))
		if status != 200 or not user:
			return "I couldn't find that player."
		st = user.get('statistics') or {}
		rank = '#{:,}'.format(st['global_rank']) if st.get('global_rank') else 'unranked'
		country = ' (#{:,} {})'.format(st['country_rank'], user.get('country_code', '')) if st.get('country_rank') else ''
		level = (st.get('level') or {}).get('current')
		return '{} · {}\r\n{}{} · {:,.0f}pp · {:.2f}% · {:,} plays{}\r\n{}/users/{}{}'.format(
			user['username'], RULESET_NAMES[ruleset], rank, country, st.get('pp') or 0, st.get('hit_accuracy') or 0,
			st.get('play_count') or 0, ' · level {}'.format(level) if level else '', OSU_URL, user['id'],
			# Relax/Autopilot: the profile opens on that mode.
			'/' + ruleset if ruleset.endswith(('rx', 'ap')) else '',
		)

	if command in ('recent', 'r', 'rs', 'best', 'top'):
		best = command in ('best', 'top')
		key, ruleset, error = _who(args, sender_id)
		if error:
			return error
		status, user = await torii.get('/users/{}/{}'.format(key, ruleset))
		if status != 200 or not user:
			return "I couldn't find that player."
		kind = 'best' if best else 'recent'
		status, scores = await torii.get('/users/{}/scores/{}?limit=1&mode={}{}'.format(user['id'], kind, ruleset, '' if best else '&include_fails=1'))
		if status != 200 or not scores:
			mode = ' ' + RULESET_NAMES[ruleset] if ruleset.endswith(('rx', 'ap')) else ''
			return "{} has no{} {}.".format(user['username'], mode, 'top play yet' if best else 'plays in the past day')
		return "{}'s {}: {}".format(user['username'], 'top play' if best else 'last play', _score_line(scores[0]))

	if command in ('online', 'who'):
		if not PRESENCE_TOKEN or not SPECTATOR_URL:
			return "I can't see who's online right now."
		async with torii.http.get(SPECTATOR_URL + '/msn/presence', headers = { 'Authorization': 'Bearer ' + PRESENCE_TOKEN }, timeout = aiohttp.ClientTimeout(total = 10)) as r:
			if r.status != 200:
				return "I can't see who's online right now."
			players = (await r.json())['players']
		playing = sum(1 for p in players if p.get('map'))
		return '{} in osu! right now, {} playing a map.'.format(len(players), playing)

	return "I don't know !{}. Type !help to see what I can do.".format(command)


# Messenger

class Connection:
	def __init__(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
		self.reader, self.writer = reader, writer
		self.trid = 1

	def send(self, command: str, *args: Any, payload: bytes = b'') -> int:
		"""Sends a command; returns its transaction id (the server's answer carries it)."""
		trid = self.trid
		line = ' '.join([command, str(trid), *map(str, args)])
		self.trid += 1
		if payload:
			line += ' {}'.format(len(payload))
		self.writer.write(line.encode() + b'\r\n' + payload)
		return trid

	def send_raw(self, line: str) -> None:
		self.writer.write(line.encode() + b'\r\n')

	async def read(self) -> Tuple[List[str], bytes]:
		raw = await self.reader.readline()
		if not raw:
			raise ConnectionError('closed')
		parts = raw.decode('utf-8', 'replace').strip().split(' ')
		payload = b''
		if parts[0] in ('MSG', 'NOT', 'UBX', 'GCF', 'IPG') and parts[-1].isdigit():
			payload = await self.reader.readexactly(int(parts[-1]))
		return parts, payload

	def close(self) -> None:
		self.writer.close()


def text_message(text: str) -> bytes:
	return (
		'MIME-Version: 1.0\r\nContent-Type: text/plain; charset=UTF-8\r\n'
		'X-MMS-IM-Format: FN=Tahoma; EF=; CO=8b0000; CS=0; PF=22\r\n\r\n' + text
	).encode('utf-8')


class Bot:
	def __init__(self, password: str, torii: Torii) -> None:
		self.password = password
		self.torii = torii
		self.ns: Optional[Connection] = None
		self.pending: Dict[int, 'asyncio.Future[List[str]]'] = {}
		self.send_lock = asyncio.Lock()

	async def message(self, email: str, text: str) -> bool:
		"""Starts a chat with someone and says something (they must be online and not Appear Offline)."""
		async with self.send_lock:
			ns = self.ns
			if ns is None:
				return False
			future = asyncio.get_event_loop().create_future()
			trid = ns.send('XFR', 'SB')
			self.pending[trid] = future
			try:
				parts = await asyncio.wait_for(future, timeout = 10)
			except Exception:
				return False
			finally:
				self.pending.pop(trid, None)
			# XFR trid SB host:port CKI cookie
			if len(parts) < 6 or parts[0] != 'XFR':
				return False
			port = int(parts[3].rsplit(':', 1)[1])
			try:
				sb = Connection(*await asyncio.open_connection(ESCARGOT_HOST, port))
			except OSError:
				return False
			try:
				sb.send('USR', BOT_EMAIL, parts[5])
				reply, _ = await asyncio.wait_for(sb.read(), timeout = 10)
				if reply[0] != 'USR':
					return False
				sb.send('CAL', email)
				while True:
					reply, _ = await asyncio.wait_for(sb.read(), timeout = 15)
					if reply[0] == 'JOI':
						break
					if reply[0].isdigit():   # e.g. 217: not online
						return False
				sb.send('MSG', 'N', payload = text_message(text))
				await asyncio.sleep(1)
				sb.send_raw('OUT')
				return True
			except (asyncio.TimeoutError, ConnectionError, asyncio.IncompleteReadError):
				return False
			finally:
				sb.close()
				await asyncio.sleep(0.5)

	async def run(self) -> None:
		delay = 5
		while True:
			try:
				await self.session()
				delay = 5
			except asyncio.CancelledError:
				raise
			except Exception as e:
				log('signed out:', repr(e))
			await asyncio.sleep(delay)
			delay = min(delay * 2, 120)

	async def session(self) -> None:
		ns = Connection(*await asyncio.open_connection(ESCARGOT_HOST, 1863))
		try:
			ns.send('VER', 'MSNP8', 'CVR0'); await ns.read()
			ns.send('CVR', '0x0409', 'winnt', '5.1', 'i386', 'MSNMSGR', '7.0.0816', 'MSMSGS', BOT_EMAIL); await ns.read()
			ns.send('USR', 'TWN', 'I', BOT_EMAIL)
			parts, _ = await ns.read()
			if parts[0] != 'USR':
				raise RuntimeError('unexpected ' + ' '.join(parts))
			challenge = ' '.join(parts[4:])
			auth = 'Passport1.4 OrgVerb=GET,OrgURL=http%3A%2F%2Fmessenger%2Emsn%2Ecom,sign-in={},pwd={},{}'.format(
				quote(BOT_EMAIL), quote(self.password), challenge)
			async with self.torii.http.get(ESCARGOT_HTTP + '/login', headers = { 'Authorization': auth }, timeout = aiohttp.ClientTimeout(total = 15)) as r:
				info = r.headers.get('Authentication-Info', '')
			match = re.search(r"from-PP='([^']+)'", info)
			if not match:
				raise RuntimeError('sign-in refused')
			ns.send('USR', 'TWN', 'S', match.group(1))
			ns.send('SYN', 0)
			ns.send('CHG', 'NLN', 0)
			log('signed in as', BOT_EMAIL)
			self.ns = ns
			while True:
				parts, payload = await ns.read()
				await self.on_ns(ns, parts)
		finally:
			self.ns = None
			for future in self.pending.values():
				if not future.done():
					future.set_exception(ConnectionError('signed out'))
			ns.close()

	async def on_ns(self, ns: Connection, parts: List[str]) -> None:
		command = parts[0]
		# Answers to our own requests (XFR for a chat; an error code instead when it failed).
		if len(parts) > 1 and parts[1].isdigit() and int(parts[1]) in self.pending and (command == 'XFR' or command.isdigit()):
			future = self.pending.pop(int(parts[1]))
			if not future.done():
				future.set_result(parts)
			return
		if command == 'CHL':
			answer_hash = hashlib.md5((parts[2] + CHL_KEY).encode()).hexdigest()
			ns.send('QRY', CHL_ID, payload = answer_hash.encode())
		elif command == 'ADD' and len(parts) > 4 and parts[2] == 'RL':
			who = parts[4]
			log('contact request from', who)
			ns.send('ADD', 'AL', who, who)
			ns.send('ADD', 'FL', who, who)
		elif command == 'RNG':
			# RNG session address CKI ticket inviter name
			asyncio.ensure_future(self.chat(parts[2], parts[4], parts[1]))
		elif command == 'OUT':
			raise ConnectionError('server said OUT ' + ' '.join(parts[1:]))

	async def chat(self, address: str, ticket: str, session_id: str) -> None:
		port = int(address.rsplit(':', 1)[1]) if ':' in address else 1864
		try:
			sb = Connection(*await asyncio.open_connection(ESCARGOT_HOST, port))
		except OSError as e:
			log('chat connect failed:', repr(e))
			return
		try:
			sb.send('ANS', BOT_EMAIL, ticket, session_id)
			while True:
				try:
					parts, payload = await asyncio.wait_for(sb.read(), timeout = 600)
				except asyncio.TimeoutError:
					break
				if parts[0] == 'BYE':
					break
				if parts[0] != 'MSG':
					continue
				head, _, body = payload.partition(b'\r\n\r\n')
				if b'text/plain' not in head.lower():
					continue
				sender = parts[1]
				text = body.decode('utf-8', 'replace')
				try:
					reply = await answer(self.torii, sender, text)
				except Exception as e:
					log('command failed:', repr(e))
					reply = 'Something went wrong there. Try again in a moment.'
				if reply:
					sb.send('MSG', 'N', payload = text_message(reply))
		except (ConnectionError, asyncio.IncompleteReadError):
			pass
		finally:
			sb.close()


async def main_async() -> None:
	from torii_msn_web.alerts import Alerts
	password = ensure_account()
	with Conn(settings.DB).session() as sess:
		bot_uuid = sess.query(DBUser).filter(DBUser.email == BOT_EMAIL).one().uuid
	async with aiohttp.ClientSession(headers = { 'User-Agent': 'torii-msn-banchobot' }) as http:
		torii = Torii(http)
		bot = Bot(password, torii)
		alerts = Alerts(bot, torii, bot_uuid, PRESENCE_TOKEN, OSU_URL)
		await asyncio.gather(bot.run(), alerts.run())


def main() -> None:
	asyncio.get_event_loop().run_until_complete(main_async())


if __name__ == '__main__':
	main()
