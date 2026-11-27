"""Messenger's Games and Activities menus (the "App Directory"), served by the site.

Messenger's config (MsgrConfig, escargot/rebrand.py) points at {host}/AppDirectory/: GetAppdirVersion.aspx first,
then AppDirectory.asmx?op=GetFilteredDataSet2 for each menu (AppType 0 games, 1 activities) and ?op=GetAppEntry&ID=
for one, and Directory.aspx for the "more" page. Formats as Microsoft's service gave them (and as CrossTalk, another
revival server, still does). The apps themselves are pages in activities/, ours; inside a conversation they talk to
each other through window.external.Channel (Messenger's P4 activity API).
"""
from html import escape
from typing import Any, Dict, List

from aiohttp import web

# The version page's token, as Messenger got it from Microsoft (CrossTalk serves the same one); Messenger only
# fetches the directory once it has one.
VERSION_TOKEN = (
	'TYm0ec5h6T8xEJ_d5dBmN81zyb5pCi9diqWmDwCOA0mlKJyTnr2qXgKjIWcjBv_zsELHS5TnTvoFEIFPVb__w3eF7HP9XdCduOawvCtvzxCK5J9aPtoZ'
	'DSGuxCHx1LVyQgVSdvO6QENISB4fJZ79CX1tUgfIiXQhQItxejTSO24'
)

GAMES, ACTIVITIES = 0, 1


def _app(entry_id: int, app_type: int, sequence: int, name: str, description: str, path: str,
		width: int, height: int, min_users: int = 2, max_users: int = 2, **extra: Any) -> Dict[str, Any]:
	app = dict(
		id = entry_id, type = app_type, sequence = sequence, name = name, description = description, path = path,
		width = width, height = height, min_users = min_users, max_users = max_users,
		send_im = False, receive_im = False, replace_im = False, user_properties = False,
	)
	app.update(extra)
	return app


# Ids ours (Microsoft's and other servers' are other numbers), Torii's category 2600/2601.
APPS: List[Dict[str, Any]] = [
	_app(2600001, GAMES, 1, 'Tic Tac Toe', 'Three in a row wins. Best of as many as you like.', 'tictactoe/', 380, 470),
	_app(2600002, GAMES, 2, 'Connect Four', 'Drop your discs and get four in a row before they do.', 'connect4/', 430, 470),
	_app(2601001, ACTIVITIES, 1, 'Torii Head-to-Head', 'Your Torii stats next to theirs: rank, pp, accuracy, play count.',
		'headtohead/', 420, 470, user_properties = True),
]
CATEGORIES = { GAMES: (2600, 'Torii Games', 'Games made for Torii Messenger'),
	ACTIVITIES: (2601, 'Torii Activities', 'Things to do together on Torii') }


def _entry_xml(app: Dict[str, Any], public_url: str) -> str:
	url = '{}/activities/{}index.html'.format(public_url, app['path'])
	icon = '{}/activities/{}icon.png'.format(public_url, app['path'])
	b = lambda v: 'true' if v else 'false'
	return '''<Entry>
	<EntryID>{id}</EntryID>
	<SubscriptionURL />
	<Error/>
	<Locale>en-US</Locale>
	<Kids>1</Kids>
	<Page>1</Page>
	<CategoryID>{cat}</CategoryID>
	<Sequence>{seq}</Sequence>
	<Name>{name}</Name>
	<Description>{desc}</Description>
	<URL>{url}</URL>
	<IconURL>{icon}</IconURL>
	<AppIconURL>{icon}</AppIconURL>
	<PassportSiteID>0</PassportSiteID>
	<Type>{kind}</Type>
	<Height>{h}</Height>
	<Width>{w}</Width>
	<Location>side</Location>
	<MinUsers>{minu}</MinUsers>
	<MaxUsers>{maxu}</MaxUsers>
	<EnableIP>false</EnableIP>
	<ActiveX>false</ActiveX>
	<SendFile>false</SendFile>
	<SendIM>{send_im}</SendIM>
	<ReceiveIM>{receive_im}</ReceiveIM>
	<ReplaceIM>{replace_im}</ReplaceIM>
	<Windows>true</Windows>
	<MaxPacketRate>120</MaxPacketRate>
	<LogURL/>
	<UserProperties>{props}</UserProperties>
	<AppType>{type}</AppType>
	<Hidden>false</Hidden>
</Entry>'''.format(
		id = app['id'], cat = CATEGORIES[app['type']][0], seq = app['sequence'], name = escape(app['name']),
		desc = escape(app['description']), url = escape(url), icon = escape(icon),
		kind = 'dir', h = app['height'], w = app['width'],
		minu = app['min_users'], maxu = app['max_users'], send_im = b(app['send_im']), receive_im = b(app['receive_im']),
		replace_im = b(app['replace_im']), props = b(app['user_properties']), type = app['type'],
	)


def _category_xml(app_type: int) -> str:
	cid, name, desc = CATEGORIES[app_type]
	return ('<Category>\n\t<CategoryID>{}</CategoryID>\n\t<Locale>en-US</Locale>\n\t<Sequence>1</Sequence>\n'
		'\t<Name>{}</Name>\n\t<Description>{}</Description>\n</Category>').format(cid, escape(name), escape(desc))


def _xml(text: str) -> web.Response:
	return web.Response(text = text, content_type = 'text/xml', charset = 'utf-8')


async def handle_version(req: web.Request) -> web.Response:
	return web.Response(content_type = 'text/html', charset = 'utf-8', text = (
		'<!DOCTYPE HTML PUBLIC "-//W3C//DTD HTML 4.0 Transitional//EN" >\n<HTML>\n\t<HEAD>\n\t\t<TITLE>AppDirectory Version Page'
		'</TITLE>\n\t</HEAD>\n\t<BODY>' + VERSION_TOKEN + '</BODY>\n</HTML>\n'))


async def handle_service(req: web.Request) -> web.Response:
	"""AppDirectory.asmx: ?op=GetFilteredDataSet2 (a menu) or ?op=GetAppEntry&ID= (one app)."""
	public_url = req.app['public_url']
	q = req.query
	ver = escape(q.get('ver', ''), quote = True)
	op = q.get('op', '')
	if op == 'GetAppEntry':
		app = next((a for a in APPS if str(a['id']) == q.get('ID', '')), None)
		if app is None:
			return _xml('<Entry code="2" v="{}">\n\t<Error>revoked</Error>\n</Entry>'.format(ver))
		return _xml(_entry_xml(app, public_url).replace('<Entry>', '<Entry code="2" v="{}">'.format(ver), 1))
	try:
		app_type = int(q.get('AppType', '0'))
	except ValueError:
		app_type = GAMES
	apps = [a for a in APPS if a['type'] == app_type]
	body = (_category_xml(app_type) + '\n' if app_type in CATEGORIES else '') + ''.join(_entry_xml(a, public_url) for a in apps)
	return _xml('<AppDir code="2" v="{}">\n{}\n</AppDir>'.format(ver, body))


async def handle_directory(req: web.Request) -> web.Response:
	"""The "more games/activities" page Messenger opens: each one starts with window.external.StartApp."""
	html = req.app['jinja'].get_template('appdirectory.html').render(
		apps = APPS, games = GAMES, public_url = req.app['public_url'])
	return web.Response(text = html, content_type = 'text/html')


def add_routes(app: web.Application) -> None:
	app.router.add_get('/AppDirectory/GetAppdirVersion.aspx', handle_version)
	app.router.add_route('*', '/AppDirectory/AppDirectory.asmx', handle_service)
	app.router.add_get('/AppDirectory/Directory.aspx', handle_directory)
