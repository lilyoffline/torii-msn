"""Signs in to the Messenger server once per protocol version, the way each Messenger did, and says which work.

MSNP2-7 (MSN Messenger 1-4): MD5 sign-in. MSNP8-14 (MSN 5 to WLM 8.1): TWN, through the Passport 1.4 login.
WLM 8.5 and 2009 (MSNP15, 18) sign in with SSO, which this doesn't do: test those in Messenger itself.

Run on the server, with an account made for it (python tools/protocol_test.py email password [--hotmail]);
--hotmail also signs in to MSNP2 as name@hotmail.com, as MSN Messenger 1 does.
"""
import hashlib
import os
import socket
import ssl
import sys
import urllib.parse
import urllib.request

# The Messenger host (MSN_HOST, as in .env); MSN_LOGIN_URL for testing against Escargot without Caddy.
HOST = os.environ.get('MSN_HOST', 'msn.shikkesora.com')
LOGIN_URL = os.environ.get('MSN_LOGIN_URL', 'https://%s/login' % HOST)


class Conn:
	def __init__(self) -> None:
		self.sock = socket.create_connection((HOST, 1863), timeout = 15)
		self.file = self.sock.makefile('rb')
		self.trid = 0

	def send(self, line: str) -> int:
		self.trid += 1
		self.sock.sendall((line.replace('{t}', str(self.trid)) + '\r\n').encode())
		return self.trid

	def read(self) -> list:
		while True:
			line = self.file.readline().decode(errors = 'replace').strip()
			if not line:
				raise ConnectionError('server closed the connection')
			parts = line.split(' ')
			if parts[0] in ('VER', 'CVR', 'INF', 'USR', 'XFR') or parts[0].isdigit():
				return parts
			# Anything else (MSG, SBS, ...): payload commands carry a length at the end.
			if parts[0] in ('MSG', 'NOT', 'GCF', 'UBX'):
				try:
					self.file.read(int(parts[-1]))
				except ValueError:
					pass

	def close(self) -> None:
		try:
			self.sock.sendall(b'OUT\r\n')
		except OSError:
			pass
		self.sock.close()


def md5_login(version: int, email: str, password: str) -> str:
	c = Conn()
	try:
		c.send('VER {t} MSNP%d CVR0' % version)
		r = c.read()
		if r[0] != 'VER' or 'MSNP%d' % version not in r:
			return 'server refused the version: ' + ' '.join(r)
		c.send('INF {t}')
		r = c.read()
		if r[0] != 'INF':
			return 'INF: ' + ' '.join(r)
		c.send('USR {t} MD5 I ' + email)
		r = c.read()
		if r[:3] != ['USR', str(c.trid), 'MD5'] or r[3] != 'S':
			return 'USR I: ' + ' '.join(r)
		salt = r[4]
		c.send('USR {t} MD5 S ' + hashlib.md5((salt + password).encode()).hexdigest())
		r = c.read()
		return 'signed in as ' + r[3] if r[0] == 'USR' and r[2] == 'OK' else 'refused: ' + ' '.join(r)
	finally:
		c.close()


def twn_login(version: int, email: str, password: str) -> str:
	c = Conn()
	try:
		c.send('VER {t} MSNP%d CVR0' % version)
		r = c.read()
		if r[0] != 'VER' or 'MSNP%d' % version not in r:
			return 'server refused the version: ' + ' '.join(r)
		c.send('CVR {t} 0x0409 winnt 5.1 i386 MSNMSGR 7.5.0324 msmsgs ' + email)
		c.read()
		c.send('USR {t} TWN I ' + email)
		r = c.read()
		if r[0] == 'XFR':
			return 'sent elsewhere: ' + ' '.join(r)
		if r[2:4] != ['TWN', 'S']:
			return 'USR I: ' + ' '.join(r)
		challenge = r[4]
		req = urllib.request.Request(LOGIN_URL, headers = {
			'Authorization': 'Passport1.4 OrgVerb=GET,OrgURL=http%3A%2F%2Fmessenger%2Emsn%2Ecom,sign-in=' +
				urllib.parse.quote(email) + ',pwd=' + urllib.parse.quote(password) + ',' + challenge,
		})
		try:
			with urllib.request.urlopen(req, context = ssl.create_default_context(), timeout = 15) as res:
				info = res.headers.get('Authentication-Info', '')
		except urllib.error.HTTPError as e:
			return 'Passport login refused (%d)' % e.code
		ticket = info.split("from-PP='", 1)[1].split("'", 1)[0] if "from-PP='" in info else None
		if not ticket:
			return 'no ticket from Passport login'
		c.send('USR {t} TWN S ' + ticket)
		r = c.read()
		return 'signed in as ' + r[3] if r[0] == 'USR' and r[2] == 'OK' else 'refused: ' + ' '.join(r)
	finally:
		c.close()


CLIENTS = {
	2: 'MSN 1', 3: 'MSN 2', 4: 'MSN 3', 5: 'MSN 3/4', 6: 'MSN 4', 7: 'MSN 4.6/4.7',
	8: 'MSN 5', 9: 'MSN 6', 10: 'MSN 6.1/6.2', 11: 'MSN 7.0', 12: 'MSN 7.5', 13: 'WLM 8.0', 14: 'WLM 8.1',
}


def main() -> None:
	email, password = sys.argv[1], sys.argv[2]
	for version, client in CLIENTS.items():
		login = md5_login if version < 8 else twn_login
		try:
			result = login(version, email, password)
		except Exception as e:
			result = 'error: %r' % e
		print('MSNP%-2d %-12s %s' % (version, client, result), flush = True)
	if '--hotmail' in sys.argv:
		name = email.split('@')[0] + '@hotmail.com'
		try:
			result = md5_login(2, name, password)
		except Exception as e:
			result = 'error: %r' % e
		print('MSNP2  MSN 1 as %s: %s' % (name, result))


if __name__ == '__main__':
	main()
