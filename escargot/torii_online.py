# The torii-msn site's view into Escargot. Caddy answers /_torii/ itself with a 404,
# so only the site (on 127.0.0.1) reaches these.
#   GET  /_torii/online           -> {"users": [{"uuid", "name", "status"}]}; Appear Offline left out
#   POST /_torii/kick {"uuid"}    -> signs that account out everywhere (it was turned off: restricted on Torii)
#   POST /_torii/media {"playing": {uuid: "Artist - Title [Diff]" or {"artist", "title"}}}
#                                   -> the "what I'm listening to" line for everyone playing osu!; anyone
#                                      left out has theirs cleared. Shown by Messenger 7.5 and newer.
#   POST /_torii/alert {"uuid", "text", "site", "path"}
#                                   -> an MSN Alerts toast, clicking it opens site + path; {"sent": sessions}
import asyncio
import binascii
import itertools
import struct
import time
from typing import Any, Dict, List, Optional, Tuple
from xml.sax.saxutils import escape, quoteattr
from aiohttp import web

ALERT_IDS = itertools.count(int(time.time()) % 1000000)
# MSN Alerts' notification, as MSN Calendar's alerts were (hypothetic.org's example): ACTION and SUBSCR are paths
# on siteurl. Messenger shows TEXT in a toast with the alerts bell.
ALERT = '''<NOTIFICATION ver="2" id="{id}" siteid="111100200" siteurl={site}>
<TO pid="0x{low}:0x{high}" name={email}>
<VIA agent="messenger"/>
</TO>
<MSG pri="1" id="{id}">
<ACTION url={path}/>
<SUBSCR url={path}/>
<CAT id="111100201"/>
<BODY lang="1033" icon="">
<TEXT>{text}</TEXT>
</BODY>
</MSG>
</NOTIFICATION>'''


# Patch 0008 asks for Messenger's "new e-mail" count, and patch 0014 hands over offline messages; this server has
# no mail and nothing to pass them on to, so neither does anything.
def unread_count(uuid: str) -> int:
	return 0

def relay_oim(sender: str, recipient: str, text: str) -> None:
	pass

# uuid -> the line as Messenger's CurrentMedia field holds it. core/backend.py (patch 0004) keeps it when
# the client itself says "no music".
MEDIA: Dict[str, str] = {}

def media_line(what: Any) -> str:
	# Messenger's format: app \0 type \0 enabled \0 format \0 args... (written as backslash-zero, as clients send it).
	# A string is the osu! map; {"artist", "title"} is a song, shown as Windows Media Player's are.
	def clean(text: Any) -> str:
		return str(text or '').replace('\\0', '\\ 0')
	if isinstance(what, dict):
		return '\\0Music\\01\\0{0} - {1}\\0' + clean(what.get('title')) + '\\0' + clean(what.get('artist')) + '\\0\\0'
	return '\\0Music\\01\\0osu! — {0}\\0' + clean(what) + '\\0\\0'


def register(app: web.Application, backend: Any) -> None:
	async def handle_online(req: web.Request) -> web.Response:
		users: Dict[str, Dict[str, str]] = {}
		for bs in backend._sc.iter_sessions():
			user = bs.user
			if user.status.is_offlineish() or user.uuid in users:
				continue
			users[user.uuid] = {
				'uuid': user.uuid,
				'name': user.status.name,
				'status': user.status.substatus.name,
			}
		return web.json_response({ 'users': list(users.values()) })

	async def handle_kick(req: web.Request) -> web.Response:
		uuid = (await req.json()).get('uuid')
		kicked = 0
		for bs in list(backend._sc.iter_sessions()):
			if bs.user.uuid != uuid:
				continue
			try:
				bs.evt.on_close()
			except Exception:
				bs.close()
			kicked += 1
		return web.json_response({ 'kicked': kicked })

	def first_session(uuid: str) -> Optional[Any]:
		for bs in backend._sc.iter_sessions():
			if bs.user.uuid == uuid:
				return bs
		return None

	async def handle_media(req: web.Request) -> web.Response:
		playing = { uuid: media_line(text) for uuid, text in ((await req.json()).get('playing') or {}).items() if text }
		changed = 0
		for uuid in set(MEDIA) | set(playing):
			old, new = MEDIA.get(uuid), playing.get(uuid)
			if old == new:
				continue
			if new is None:
				del MEDIA[uuid]
			else:
				MEDIA[uuid] = new
			bs = first_session(uuid)
			if bs is None:
				continue
			# Music they're sharing themselves wins: leave it alone.
			current = bs.user.status.media
			if current and current != old:
				continue
			# '' = "no music": patch 0004 puts the osu! line in, or clears it when there's none.
			bs.me_update({ 'media': '' })
			changed += 1
		return web.json_response({ 'changed': changed })

	async def handle_add_contacts(req: web.Request) -> web.Response:
		# Like "Add a Contact" in Messenger, for each one: on the adder's list (FL, AL), and the other person
		# gets the usual "... has added you" (RL), so they still choose. Works whether the adder is online or not.
		from core.backend import BackendSession
		from core.models import Lst
		body = await req.json()
		user = backend._load_user_record(body.get('uuid'))
		if user is None:
			return web.json_response({ 'error': 'no such user' }, status = 404)
		bs = first_session(user.uuid)
		if bs is None:
			if user.detail is None:
				user.detail = backend._load_detail(user)
			bs = BackendSession(backend, user, None, None)
		added, already, failed = [], [], []
		for contact_uuid in body.get('contacts') or []:
			if contact_uuid == user.uuid:
				continue
			existing = user.detail.contacts.get(contact_uuid)
			if existing is not None and existing.lists & Lst.FL:
				already.append(contact_uuid)
				continue
			try:
				ctc, head = bs.me_contact_add(contact_uuid, Lst.FL, name = None)
				bs.me_contact_add(contact_uuid, Lst.AL, name = None)
				added.append(contact_uuid)
			except Exception as e:
				failed.append({ 'uuid': contact_uuid, 'error': type(e).__name__ })
		return web.json_response({ 'added': added, 'already': already, 'failed': failed, 'online': first_session(user.uuid) is not None })

	async def handle_alert(req: web.Request) -> web.Response:
		# Messenger 6 and newer (MSNP9+) only; older ones, and anyone not signed in, get nothing: {"sent": 0}.
		from front.msn.misc import uuid_to_high_low
		body = await req.json()
		uuid, text = body.get('uuid'), (body.get('text') or '')[:200]
		site, path = body.get('site') or '', body.get('path') or '/'
		sent = 0
		for bs in list(backend._sc.iter_sessions()):
			ctrl = getattr(bs.evt, 'ctrl', None)
			if bs.user.uuid != uuid or ctrl is None or (getattr(ctrl, 'dialect', 0) or 0) < 9:
				continue
			high, low = uuid_to_high_low(uuid)
			n = next(ALERT_IDS)
			payload = ALERT.format(
				id = n, site = quoteattr(site), path = quoteattr(path), text = escape(text), email = quoteattr(bs.user.email),
				low = binascii.hexlify(struct.pack('!I', low)).decode(), high = binascii.hexlify(struct.pack('!I', high)).decode(),
			)
			ctrl.send_reply('NOT', payload.replace('\n', '\r\n').encode('utf-8'))
			sent += 1
		return web.json_response({ 'sent': sent })


	app.router.add_get('/_torii/online', handle_online)
	app.router.add_post('/_torii/alert', handle_alert)
	app.router.add_post('/_torii/kick', handle_kick)
	app.router.add_post('/_torii/media', handle_media)
	app.router.add_post('/_torii/add-contacts', handle_add_contacts)
