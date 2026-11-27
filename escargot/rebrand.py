"""Points everything Escargot hands to clients at our host instead of Escargot's own (escargot.log1p.xyz, down).

Run at image build, in /app: python rebrand.py <messenger host> <Torii's website>
Messenger's config (MsgrConfig, which the switcher fetches from `configserver`) names the address book service, MSN
Today, the tabs, text ads, terms and more; MSN 7's sign-in reply (CVR) names the download page. Escargot's services
stay on Escargot (Caddy sends them there); MSN Today, the tabs, terms and report-abuse are pages of our site.
"""
import sys
from pathlib import Path

host = sys.argv[1]
web_url = sys.argv[2].rstrip('/')
site = 'https://' + host

# Most specific first.
REPLACEMENTS = [
	# Windows Live's own pages (gone) behind WLM 8 and 2009's buttons: ours, keeping each address's inserts (%1, %ls...)
	# since Messenger fills them in. A profile by CID: /profile finds whose it is (app.py).
	('http://cid-%1!16.16I64X!.profile.live.com</urlcid2>', site + '/profile?cid=%1!16.16I64X!</urlcid2>'),
	('http://spaces.live.com/Profile.aspx?partner=Messenger&amp;mkt=en-us&amp;cid=%ls', site + '/profile?cid=%ls'),
	('http://g.msn.com/5meen_us/106?%1&amp;Plcid=%2!hs!&amp;%3&amp;Country=%4!hs!&amp;BrandID=%5&amp;passport=%6',
		site + '/profile?%1&amp;Plcid=%2!hs!&amp;%3&amp;Country=%4!hs!&amp;BrandID=%5&amp;mem=%6'),
	('http://profile.live.com/details', site + '/account'),
	('http://spaces.live.com/profile.aspx?action=edit&amp;mode=activecontacts&amp;mkt=en-us&amp;partner=Messenger', site + '/account'),
	('http://settings.messenger.live.com/applications/WebSettings.aspx', site + '/account'),
	# "Import contacts": the account page brings in your Torii friends.
	('http://cid-%1!16.16I64X!.profile.live.com/connect/?partner=Messenger', site + '/account?cid=%1!16.16I64X!'),
	# "Invite a friend to Messenger": where they get an address.
	('http://cid-%1.profile.live.com/connect/send.aspx?email=%2', site + '/?cid=%1&amp;email=%2'),
	('http://cid-%1.profile.live.com/connect/send.aspx?cid=%2', site + '/?cid=%1&amp;to=%2'),
	('http://support.live.com/default.aspx?productkey=wlmessengerabuse', site + '/report'),
	# "Search for people": a Torii player by name.
	('http://home.live.com/search?query=$QUERY$', site + '/today/player?u=$QUERY$'),
	# Room for our three tabs (tabs.xml); Escargot allowed one.
	('<oemdisplaylimit>1</oemdisplaylimit>', '<oemdisplaylimit>3</oemdisplaylimit>'),
	('<oemtotallimit>1</oemtotallimit>', '<oemtotallimit>3</oemtotallimit>'),
	('http://storage.googleapis.com/escargot-storage-1/public/tabicon/escargot.png', site + '/assets/tab-today.png'),
	('Escargot Today', 'Torii Today'),
	('https://escargot.log1p.xyz/etc/escargot-today', site + '/today'),
	('https://escargot.log1p.xyz/etc/today-msn', site + '/today'),
	('http://escargot.log1p.xyz/etc/tabs', site + '/today'),
	('https://escargot.log1p.xyz/etc/tos', site + '/terms'),
	('https://escargot.log1p.xyz/tos', site + '/terms'),
	('https://escargot.log1p.xyz/report-abuse', site + '/report'),
	# "View profile" (MSN 7 and WLM 8: a profile directory; WLM's Spaces profile by address): their Torii profile.
	('https://escargot.pokeacer.xyz/dir/', site + '/profile/'),
	('http://spaces.live.com/Profile.aspx?partner=Messenger&amp;mkt=en-us&amp;mem=%ls', site + '/profile?mem=%ls'),
	('http://spaces.live.com/profile.aspx?action=edit&amp;partner=Messenger&amp;mkt=en-us', site + '/account'),
	("'https://escargot.log1p.xyz', 'https://escargot.log1p.xyz'", "'{0}/download', '{0}/'".format(site)),
	('https://m1.escargot.log1p.xyz', site),
	('http://m1.escargot.log1p.xyz', 'http://' + host),
	('msn-app-directory.escargot.log1p.xyz', host),
	('https://escargot.log1p.xyz', site),
	('escargot.log1p.xyz', host),
	# Our own patches' stand-in for the address domain (patches/0006: MSN 1's name@hotmail.com).
	('TORII_MSN_DOMAIN', host),
	# The text ads' stand-in for Torii's website (textads.json).
	('TORII_WEB_URL', web_url),
]

FILES = [
	*Path('front/msn/tmpl').glob('*.xml'),
	Path('front/msn/etc/textads.json'),
	Path('front/msn/http/other.py'),
	Path('front/msn/msnp_ns.py'),
]

changed = 0
for path in FILES:
	text = path.read_text(encoding = 'utf-8')
	new = text
	for old, replacement in REPLACEMENTS:
		new = new.replace(old, replacement)
	if new != text:
		path.write_text(new, encoding = 'utf-8')
		changed += 1
left = [str(p) for p in FILES if any(s in p.read_text(encoding = 'utf-8') for s in ('escargot.log1p.xyz', 'pokeacer', 'TORII_MSN_DOMAIN', 'TORII_WEB_URL'))]
if left:
	sys.exit('rebrand: still names escargot.log1p.xyz: ' + ', '.join(left))
print('rebrand: {} files now point at {}'.format(changed, host))
