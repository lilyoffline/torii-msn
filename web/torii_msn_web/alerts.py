"""BanchoBot's alerts on Messenger (run by bot.py), each one a setting on the account page (and staff broadcasts):

  alert_playing  one of your Messenger contacts started playing osu!   (every 30 s, at most once per contact per 30 min)
  alert_top      you set a new top play                                 (every 5 min, your main ruleset)
  alert_firsts   someone took one of your #1s                           (every 5 min, checked on the map's leaderboard)

Messenger 6 and newer get them as MSN Alerts toasts (Escargot's /_torii/alert, torii_online.py) that open the
player or map when clicked; older Messengers get a message from BanchoBot.
Sent only to people who have BanchoBot as a contact and are online in Messenger. What it has seen (top plays, #1s)
is kept in STATE_FILE, so a restart doesn't announce old things.
"""
import asyncio
import json
import os
import sqlite3
import time
from contextlib import closing
from typing import Any, Dict, List, Optional, Set

import aiohttp

import settings

STATE_FILE = os.environ.get('BOT_STATE_FILE', '/data/banchobot-state.json')
OUTBOX = os.environ.get('BOT_OUTBOX', '/data/banchobot-outbox.jsonl')
PLAYING_SECONDS = 30
SCORES_SECONDS = 300
PLAYING_REPEAT = 30 * 60
FL = 0x01  # Escargot's forward list: the people on someone's contact list


def log(*args: Any) -> None:
	print(time.strftime('%H:%M:%S'), 'alerts:', *args, flush = True)


def _escargot_db() -> sqlite3.Connection:
	path = settings.DB.split('sqlite:///', 1)[1]
	db = sqlite3.connect('file:{}?mode=ro'.format(path), uri = True, timeout = 10)
	db.row_factory = sqlite3.Row
	return db


def _title(score: Dict[str, Any]) -> str:
	beatmap, beatmapset = score.get('beatmap') or {}, score.get('beatmapset') or {}
	return '{} - {} [{}]'.format(beatmapset.get('artist', '?'), beatmapset.get('title', '?'), beatmap.get('version', '?'))


class Alerts:
	def __init__(self, bot: Any, torii: Any, bot_uuid: str, presence_token: str, osu_url: str) -> None:
		self.bot = bot
		self.torii = torii
		self.bot_uuid = bot_uuid
		self.presence_token = presence_token
		self.osu_url = osu_url
		self.state = self._load()
		self.was_playing: Optional[Set[int]] = None  # None until the first look, so a start doesn't announce everyone
		self.last_told: Dict[str, float] = {}

	# State

	def _load(self) -> Dict[str, Any]:
		try:
			with open(STATE_FILE) as f:
				return json.load(f)
		except (OSError, ValueError):
			return {}

	def _save(self) -> None:
		tmp = STATE_FILE + '.tmp'
		with open(tmp, 'w') as f:
			json.dump(self.state, f)
		os.replace(tmp, STATE_FILE)

	# Who can be told

	async def _online(self) -> Set[str]:
		async with self.torii.http.get(os.environ.get('ESCARGOT_URL', 'http://127.0.0.1:8081').rstrip('/') + '/_torii/online',
				timeout = aiohttp.ClientTimeout(total = 5)) as r:
			return { u['uuid'] for u in (await r.json())['users'] }

	def _listeners(self, links: List[Dict[str, Any]], online: Set[str], setting: str) -> Dict[str, Dict[str, Any]]:
		"""uuid -> link, for those online, with the setting on, and BanchoBot on their contact list."""
		candidates = { l['msn_uuid']: l for l in links if l.get(setting) and l['msn_uuid'] in online }
		if not candidates:
			return {}
		with closing(_escargot_db()) as db:
			rows = db.execute(
				'SELECT u.uuid FROM t_user_contact c JOIN t_user u ON u.id = c.user_id'
				' WHERE c.uuid = ? AND (c.lists & ?) AND u.uuid IN ({})'.format(','.join('?' * len(candidates))),
				[self.bot_uuid, FL, *candidates],
			).fetchall()
		return { r['uuid']: candidates[r['uuid']] for r in rows }

	def _contacts_of(self, uuid: str) -> Set[str]:
		"""Whose contact list has this person on it."""
		with closing(_escargot_db()) as db:
			rows = db.execute(
				'SELECT u.uuid FROM t_user_contact c JOIN t_user u ON u.id = c.user_id WHERE c.uuid = ? AND (c.lists & ?)',
				(uuid, FL),
			).fetchall()
		return { r['uuid'] for r in rows }

	async def _alert(self, uuid: str, toast: str, path: str) -> bool:
		"""An MSN Alerts toast (click: lazer.shikkesora.com + path); False when there's no Messenger 6+ signed in to take it."""
		try:
			async with self.torii.http.post(os.environ.get('ESCARGOT_URL', 'http://127.0.0.1:8081').rstrip('/') + '/_torii/alert',
					json = { 'uuid': uuid, 'text': toast, 'site': self.osu_url, 'path': path },
					timeout = aiohttp.ClientTimeout(total = 5)) as r:
				return r.status == 200 and bool((await r.json()).get('sent'))
		except Exception as e:
			log('alert to', uuid, 'failed:', repr(e))
			return False

	async def _tell(self, link: Dict[str, Any], toast: str, path: str, message: str) -> None:
		"""An MSN Alerts toast on Messenger 6 and newer; BanchoBot's message otherwise."""
		if await self._alert(link['msn_uuid'], toast, path):
			log('toast to', link['address'] + ':', toast)
		else:
			await self.bot.message(link['address'], message)
			log('message to', link['address'] + ':', toast)

	# Loops

	async def run(self) -> None:
		await asyncio.gather(
			self._every(PLAYING_SECONDS, self.check_playing),
			self._every(SCORES_SECONDS, self.check_scores, delay = 60),
			self._every(5, self.check_outbox, delay = 10),
		)

	async def check_outbox(self) -> None:
		"""Staff broadcasts (the site's staff page writes them to OUTBOX): to everyone signed in to Messenger."""
		if not os.path.exists(OUTBOX):
			return
		work = OUTBOX + '.sending'
		os.replace(OUTBOX, work)
		with open(work, encoding = 'utf-8') as f:
			items = [json.loads(line) for line in f if line.strip()]
		os.remove(work)
		for item in items:
			if item.get('to') != 'online' or not item.get('text'):
				continue
			online = await self._online()
			online.discard(self.bot_uuid)
			if not online:
				continue
			with closing(_escargot_db()) as db:
				people = [(r['uuid'], r['email']) for r in db.execute(
					'SELECT uuid, email FROM t_user WHERE uuid IN ({})'.format(','.join('?' * len(online))), list(online))]
			toasts = messages = 0
			for uuid, email in people:
				# An MSN Alerts toast on Messenger 6 and newer (click: Torii); a BanchoBot message on older ones, with
				# Messenger's own emoticon codes, not emoji: old Messenger's fonts don't have those.
				if await self._alert(uuid, 'Torii: ' + item['text'], '/'):
					toasts += 1
				elif await self.bot.message(email, '(i) ' + item['text']):
					messages += 1
			log('broadcast: {} toasts, {} messages, of {}'.format(toasts, messages, len(people)))

	async def _every(self, seconds: int, check: Any, delay: int = 20) -> None:
		await asyncio.sleep(delay)
		while True:
			try:
				await check()
			except asyncio.CancelledError:
				raise
			except Exception as e:
				log(check.__name__, 'failed:', repr(e))
			await asyncio.sleep(seconds)

	async def check_playing(self) -> None:
		spectator = os.environ.get('SPECTATOR_URL', '').rstrip('/')
		if not self.presence_token or not spectator:
			return
		async with self.torii.http.get(spectator + '/msn/presence', headers = {
			'Authorization': 'Bearer ' + self.presence_token,
		}, timeout = aiohttp.ClientTimeout(total = 10)) as r:
			if r.status != 200:
				return
			players = (await r.json())['players']
		maps = { int(p['user_id']): p['map'] for p in players if p.get('map') }
		playing = set(maps)
		started = playing - (self.was_playing if self.was_playing is not None else playing)
		self.was_playing = playing
		if not started:
			return

		links = self.torii.accounts.all_links()
		by_osu = { l['osu_id']: l for l in links }
		listeners = self._listeners(links, await self._online(), 'alert_playing')
		for osu_id in started:
			player = by_osu.get(osu_id)
			if player is None:
				continue
			for uuid in self._contacts_of(player['msn_uuid']) & set(listeners):
				if uuid == player['msn_uuid']:
					continue
				key = '{}:{}'.format(uuid, osu_id)
				if self.last_told.get(key, 0) > time.time() - PLAYING_REPEAT:
					continue
				self.last_told[key] = time.time()
				await self._tell(listeners[uuid], '{} just started playing osu!: {}'.format(player['osu_username'], maps[osu_id]),
					'/users/{}'.format(osu_id), '{} just started playing osu! (8)\r\n{}'.format(player['osu_username'], maps[osu_id]))

	async def check_scores(self) -> None:
		links = [l for l in self.torii.accounts.all_links() if l.get('alert_top') or l.get('alert_firsts')]
		if not links:
			return
		online = await self._online()
		listening_top = self._listeners(links, online, 'alert_top')
		listening_firsts = self._listeners(links, online, 'alert_firsts')
		changed = False
		for link in links:
			status, user = await self.torii.get('/users/{}'.format(link['osu_id']))
			if status != 200 or not user:
				continue
			ruleset = user.get('playmode') or 'osu'
			mine = self.state.setdefault(str(link['osu_id']), {})
			if mine.get('ruleset') != ruleset:
				# A new main ruleset: start over there, quietly.
				mine.clear()
				mine['ruleset'] = ruleset
				changed = True

			if link.get('alert_top'):
				status, best = await self.torii.get('/users/{}/scores/best?limit=1&mode={}'.format(link['osu_id'], ruleset))
				if status == 200 and best:
					top = best[0]
					if 'top' in mine and mine['top'] != top.get('id') and link['msn_uuid'] in listening_top:
						line = '{} · {} · {:,.0f}pp'.format(_title(top), top.get('rank', '?'), top.get('pp') or 0)
						beatmap_id = (top.get('beatmap') or {}).get('id')
						await self._tell(link, 'New top play! ' + line, '/b/{}'.format(beatmap_id) if beatmap_id else '/users/{}'.format(link['osu_id']),
							'New top play! (*)\r\n' + line)
					if mine.get('top') != top.get('id'):
						mine['top'] = top.get('id')
						changed = True

			if link.get('alert_firsts'):
				status, firsts = await self.torii.get('/users/{}/scores/firsts?limit=100&mode={}'.format(link['osu_id'], ruleset))
				if status == 200 and isinstance(firsts, list):
					now = { str(s['beatmap']['id']): _title(s) for s in firsts if s.get('beatmap') }
					before = mine.get('firsts')
					if before is not None and link['msn_uuid'] in listening_firsts:
						for beatmap_id in list(set(before) - set(now))[:3]:
							taker = await self._leader(beatmap_id, ruleset)
							if taker is not None and taker['id'] != link['osu_id']:
								await self._tell(link, '{} took your #1 on {}'.format(taker['username'], before[beatmap_id]), '/b/{}'.format(beatmap_id),
									'{} took your #1 on {} :\'(\r\n{}/b/{}'.format(taker['username'], before[beatmap_id], self.osu_url, beatmap_id))
					if before != now:
						mine['firsts'] = now
						changed = True
		if changed:
			self._save()

	async def _leader(self, beatmap_id: str, ruleset: str) -> Optional[Dict[str, Any]]:
		status, body = await self.torii.get('/beatmaps/{}/scores?mode={}&limit=1'.format(beatmap_id, ruleset))
		scores = (body or {}).get('scores') if isinstance(body, dict) else None
		if status != 200 or not scores:
			return None
		return scores[0].get('user') or ({ 'id': scores[0].get('user_id'), 'username': '?' } if scores[0].get('user_id') else None)
