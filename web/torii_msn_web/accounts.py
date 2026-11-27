"""MSN accounts tied to Torii (osu!) accounts.

Escargot's own database (settings.DB) holds the Messenger accounts; ours (LINKS_DB) only says which
Torii player owns which one, and whether they show it on their Torii profile. One MSN address per
player, chosen once: Messenger contact lists are keyed by address, so it can't be renamed later.
"""
import copy
import re
import sqlite3
from contextlib import closing
from datetime import datetime
from typing import Any, Dict, List, Optional

from core.conn import Conn
from core.db import User as DBUser
from sqlalchemy import func
from util import hash as esc_hash, misc
import settings

ADDRESS_RE = re.compile(r'^[a-z0-9](?:[a-z0-9_-]|\.(?!\.)){1,30}[a-z0-9]$')
# Names people could take to look official, plus the test accounts' names.
RESERVED = {
	'abuse', 'admin', 'administrator', 'bancho', 'banchobot', 'help', 'hostmaster', 'info', 'mail',
	'messenger', 'moderator', 'msn', 'noreply', 'no-reply', 'osu', 'postmaster', 'torii', 'root',
	'security', 'staff', 'support', 'system', 'test', 'test2', 'webmaster', 'windowslive',
}
ALERTS = ('alert_playing', 'alert_top', 'alert_firsts')
# Old Passport sign-in boxes take 16 characters at most.
PASSWORD_MIN, PASSWORD_MAX = 6, 16


class Accounts:
	def __init__(self, links_db: str, domain: str) -> None:
		self.links_db = links_db
		self.domain = domain
		self.esc = Conn(settings.DB)
		with closing(self._links()) as db, db:
			db.execute(
				'CREATE TABLE IF NOT EXISTS links ('
				' osu_id INTEGER PRIMARY KEY,'
				' msn_uuid TEXT NOT NULL UNIQUE,'
				' address TEXT NOT NULL UNIQUE,'
				' osu_username TEXT NOT NULL,'
				' avatar_url TEXT,'
				' show_on_profile INTEGER NOT NULL DEFAULT 1,'
				' created_at TEXT NOT NULL)'
			)
			columns = { r[1] for r in db.execute('PRAGMA table_info(links)') }
			if 'now_playing' not in columns:
				# Their osu! map as Messenger's "what I'm listening to" line.
				db.execute('ALTER TABLE links ADD COLUMN now_playing INTEGER NOT NULL DEFAULT 1')
			# BanchoBot's alerts (bot.py): a contact started playing, a new top play, a #1 taken.
			for column in ALERTS:
				if column not in columns:
					db.execute('ALTER TABLE links ADD COLUMN {} INTEGER NOT NULL DEFAULT 1'.format(column))
			# Their Torii avatar as WLM 8.5+'s stored display picture (avatars.py); dp_hash: the copy we put there,
			# so a picture they chose in Messenger themselves is left alone.
			if 'use_avatar' not in columns:
				db.execute('ALTER TABLE links ADD COLUMN use_avatar INTEGER NOT NULL DEFAULT 1')
			if 'dp_hash' not in columns:
				db.execute('ALTER TABLE links ADD COLUMN dp_hash TEXT')
			# Which picture that is (the account page): 'avatar' (their Torii avatar, osu!'s guest one without),
			# 'messenger' (whatever they set in Messenger; we leave it alone) or 'msn/<category>/<file>' (one of
			# MSN's classic pictures). None: from before the choice, so use_avatar says.
			if 'dp_choice' not in columns:
				db.execute('ALTER TABLE links ADD COLUMN dp_choice TEXT')
			# Turned off by staff (the staff page): stays off whatever the restriction check finds.
			if 'staff_off' not in columns:
				db.execute('ALTER TABLE links ADD COLUMN staff_off INTEGER NOT NULL DEFAULT 0')
			db.execute(
				'CREATE TABLE IF NOT EXISTS staff_log ('
				' at TEXT NOT NULL, staff_osu_id INTEGER NOT NULL, staff_name TEXT NOT NULL,'
				' action TEXT NOT NULL, target TEXT, detail TEXT)'
			)

	def _links(self) -> sqlite3.Connection:
		db = sqlite3.connect(self.links_db, timeout = 10)
		db.row_factory = sqlite3.Row
		return db

	# Reading

	def get(self, osu_id: int) -> Optional[Dict[str, Any]]:
		with closing(self._links()) as db:
			row = db.execute('SELECT * FROM links WHERE osu_id = ?', (osu_id,)).fetchone()
		return dict(row) if row else None

	def by_address(self, address: str) -> Optional[Dict[str, Any]]:
		with closing(self._links()) as db:
			row = db.execute('SELECT * FROM links WHERE address = ?', (address.strip().lower(),)).fetchone()
		return dict(row) if row else None

	def check_password(self, link: Optional[Dict[str, Any]], password: str) -> bool:
		"""Their Messenger password, against Escargot's hash (the site's own sign-in). Without an account it hashes
		anyway, so a wrong address takes as long as a wrong password."""
		encoded = None
		if link is not None:
			with self.esc.session() as sess:
				user = sess.query(DBUser).filter(DBUser.uuid == link['msn_uuid']).one_or_none()
				encoded = user.password if user is not None else None
		if not encoded:
			esc_hash.hasher.encode(password)
			return False
		return esc_hash.Hasher.verify(password, encoded)

	def by_uuids(self, uuids: List[str]) -> Dict[str, Dict[str, Any]]:
		if not uuids:
			return {}
		with closing(self._links()) as db:
			rows = db.execute(
				'SELECT * FROM links WHERE msn_uuid IN ({})'.format(','.join('?' * len(uuids))), uuids
			).fetchall()
		return { r['msn_uuid']: dict(r) for r in rows }

	def count(self) -> int:
		with closing(self._links()) as db:
			return db.execute('SELECT COUNT(*) FROM links').fetchone()[0]

	def all_links(self) -> List[Dict[str, Any]]:
		with closing(self._links()) as db:
			return [dict(r) for r in db.execute('SELECT * FROM links ORDER BY osu_id')]

	# Turned off: the Torii account is restricted or gone. Escargot refuses the sign-in (our patch 0003).

	def is_disabled(self, link: Dict[str, Any]) -> bool:
		with self.esc.session() as sess:
			user = sess.query(DBUser).filter(DBUser.uuid == link['msn_uuid']).one_or_none()
			return user is None or bool(user.get_front_data('torii', 'disabled'))

	def set_disabled(self, link: Dict[str, Any], disabled: bool) -> bool:
		"""Returns whether it changed."""
		with self.esc.session() as sess:
			user = sess.query(DBUser).filter(DBUser.uuid == link['msn_uuid']).one_or_none()
			if user is None or bool(user.get_front_data('torii', 'disabled')) == disabled:
				return False
			_set_front_data(user, 'torii', 'disabled', disabled)
			sess.add(user)
		return True

	# Checks

	@staticmethod
	def suggest_name(osu_username: str) -> str:
		name = re.sub(r'[^a-z0-9._-]', '', osu_username.lower().replace(' ', '_').replace('[', '').replace(']', ''))
		name = re.sub(r'\.{2,}', '.', name).strip('._-')
		return name[:32]

	def address_problem(self, name: str) -> Optional[str]:
		if not ADDRESS_RE.match(name):
			return 'Use 3 to 32 characters: lowercase letters, numbers, dots, dashes and underscores, starting and ending with a letter or number.'
		if name in RESERVED:
			return 'That name is reserved. Please pick another.'
		email = '{}@{}'.format(name, self.domain)
		with self.esc.session() as sess:
			taken = sess.query(DBUser).filter(
				(func.lower(DBUser.email) == email) | (func.lower(DBUser.username) == name)
			).first()
		if taken is not None:
			return 'That address is taken. Please pick another.'
		return None

	@staticmethod
	def password_problem(password: str, confirm: str) -> Optional[str]:
		if password != confirm:
			return "The passwords don't match."
		if not PASSWORD_MIN <= len(password) <= PASSWORD_MAX:
			return 'Use {} to {} characters (older Messenger versions only take 16).'.format(PASSWORD_MIN, PASSWORD_MAX)
		if not password.isprintable() or not password.isascii():
			return 'Use plain letters, numbers and symbols only (older Messenger versions only take those).'
		return None

	# Writing

	def create(self, osu_id: int, osu_username: str, avatar_url: Optional[str], name: str, password: str, show_on_profile: bool) -> str:
		email = '{}@{}'.format(name, self.domain)
		user_uuid = misc.gen_uuid()
		with self.esc.session() as sess:
			user = DBUser(
				uuid = user_uuid, email = email, username = name, verified = True,
				# name: the stored ("roaming") display name WLM 8 and newer start with.
				friendly_name = osu_username, name = osu_username, groups = {}, settings = {},
			)
			_set_password(user, password)
			sess.add(user)
		with closing(self._links()) as db, db:
			db.execute(
				'INSERT INTO links (osu_id, msn_uuid, address, osu_username, avatar_url, show_on_profile, created_at)'
				' VALUES (?, ?, ?, ?, ?, ?, ?)',
				(osu_id, user_uuid, email, osu_username, avatar_url, int(show_on_profile), datetime.utcnow().isoformat()),
			)
		return email

	def set_password(self, link: Dict[str, Any], password: str) -> None:
		with self.esc.session() as sess:
			user = sess.query(DBUser).filter(DBUser.uuid == link['msn_uuid']).one()
			_set_password(user, password)
			sess.add(user)

	def set_show_on_profile(self, osu_id: int, show: bool) -> None:
		with closing(self._links()) as db, db:
			db.execute('UPDATE links SET show_on_profile = ? WHERE osu_id = ?', (int(show), osu_id))

	def set_alerts(self, osu_id: int, alerts: Dict[str, bool]) -> None:
		with closing(self._links()) as db, db:
			for column in ALERTS:
				if column in alerts:
					db.execute('UPDATE links SET {} = ? WHERE osu_id = ?'.format(column), (int(alerts[column]), osu_id))

	# Staff

	def search(self, query: str) -> List[Dict[str, Any]]:
		like = '%' + query.strip().lower().replace('%', '').replace('_', r'\_') + '%'
		with closing(self._links()) as db:
			rows = db.execute(
				r"SELECT * FROM links WHERE lower(address) LIKE ? ESCAPE '\' OR lower(osu_username) LIKE ? ESCAPE '\'"
				' OR CAST(osu_id AS TEXT) = ? ORDER BY osu_username LIMIT 50',
				(like, like, query.strip()),
			).fetchall()
		return [dict(r) for r in rows]

	def recent(self, limit: int = 20) -> List[Dict[str, Any]]:
		with closing(self._links()) as db:
			return [dict(r) for r in db.execute('SELECT * FROM links ORDER BY created_at DESC LIMIT ?', (limit,))]

	def set_staff_off(self, osu_id: int, off: bool) -> None:
		with closing(self._links()) as db, db:
			db.execute('UPDATE links SET staff_off = ? WHERE osu_id = ?', (int(off), osu_id))

	def log(self, staff_osu_id: int, staff_name: str, action: str, target: Optional[str], detail: Optional[str] = None) -> None:
		with closing(self._links()) as db, db:
			db.execute(
				'INSERT INTO staff_log (at, staff_osu_id, staff_name, action, target, detail) VALUES (?, ?, ?, ?, ?, ?)',
				(datetime.utcnow().strftime('%Y-%m-%d %H:%M'), staff_osu_id, staff_name, action, target, detail),
			)

	def staff_log(self, limit: int = 30) -> List[Dict[str, Any]]:
		with closing(self._links()) as db:
			return [dict(r) for r in db.execute('SELECT * FROM staff_log ORDER BY rowid DESC LIMIT ?', (limit,))]

	def set_use_avatar(self, osu_id: int, use: bool) -> None:
		with closing(self._links()) as db, db:
			db.execute('UPDATE links SET use_avatar = ? WHERE osu_id = ?', (int(use), osu_id))

	def set_dp_choice(self, osu_id: int, choice: str) -> None:
		with closing(self._links()) as db, db:
			db.execute('UPDATE links SET dp_choice = ?, use_avatar = ? WHERE osu_id = ?', (choice, int(choice != 'messenger'), osu_id))

	def set_dp_hash(self, osu_id: int, digest: Optional[str]) -> None:
		with closing(self._links()) as db, db:
			db.execute('UPDATE links SET dp_hash = ? WHERE osu_id = ?', (digest, osu_id))

	def set_now_playing(self, osu_id: int, show: bool) -> None:
		with closing(self._links()) as db, db:
			db.execute('UPDATE links SET now_playing = ? WHERE osu_id = ?', (int(show), osu_id))

	def refresh_profile(self, osu_id: int, osu_username: str, avatar_url: Optional[str]) -> None:
		with closing(self._links()) as db, db:
			db.execute('UPDATE links SET osu_username = ?, avatar_url = ? WHERE osu_id = ?', (osu_username, avatar_url, osu_id))


def _set_password(user: DBUser, password: str) -> None:
	# As Escargot's script/user.py --oldmsn: the MD5 copy lets MSN 1-4 sign in too.
	user.password = esc_hash.hasher.encode(password)
	_set_front_data(user, 'msn', 'pw_md5', esc_hash.hasher_md5.encode(password))


def _set_front_data(user: DBUser, frontend: str, key: str, value: Any) -> None:
	# Not Escargot's set_front_data: it changes the loaded dict in place before assigning it, so
	# SQLAlchemy sees no change on an existing account and never saves it. A fresh copy does.
	data = copy.deepcopy(user._front_data or {})
	data.setdefault(frontend, {})[key] = value
	user._front_data = data
