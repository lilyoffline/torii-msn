# Torii Messenger

MSN Messenger for [Torii](https://lazer.shikkesora.com): the [Escargot](https://gitlab.com/escargot-chat/server)
server (MSN 1 through WLM 2009), a site where players sign in with their Torii account and get an `@<MSN_HOST>`
address, BanchoBot on Messenger, and the Setup and patcher that point a stock Messenger at it.

| Part | Where |
| --- | --- |
| `Dockerfile` | One image: Escargot at its last code change (2021-03) with `escargot/patches` and `escargot/torii_online.py`, plus the site |
| `web/` | The site (aiohttp + Jinja, as Escargot): Torii OAuth sign-in, sign-up, passwords, display pictures, friends import, who's online, Torii Today, staff page |
| `patcher/` | `patch-msn.ps1` (port of Escargot's msn-patcher `peimp.py`) and Escargot's prebuilt switcher `escargot.dll`; the site serves them as a zip |
| `installer/` | Torii Messenger Setup (.NET Framework 4.8): installs MSN Messenger 7.5 or WLM 2009 from the Internet Archive after checking Microsoft's signature, or uses the one installed, and patches it |
| `Caddyfile` | HTTP and HTTPS for the Messenger host; site paths to the site, the rest to Escargot |

## What it does

- **Accounts**: one address per Torii player, picked once at sign-up (contact lists are keyed by address, so no
  renames). The Messenger password is separate from the Torii one, 6–16 characters; an MD5 copy is kept so MSN 1–4 work.
- **Restrictions**: every 10 minutes the site looks every linked player up on Torii; restricted or deleted ones are
  turned off and signed out, and back on when that ends. Restricted players can't sign up.
- **Display pictures**: WLM 8.5 and newer get the player's Torii avatar (or a classic MSN picture) as their picture.
- **Friends**: "Import my osu! friends" adds the player's Torii friends who have an address as contacts.
- **Now playing**: the map a player is playing in osu! as their Messenger "what I'm listening to" line (MSN 7.5+).
- **BanchoBot** (`banchobot@<MSN_HOST>`): `!stats`, `!recent`, `!best` (also Relax/Autopilot), `!online`, `!help`;
  alerts when a contact starts playing, a new top play, a #1 taken. Staff can message everyone online through it.
- **Torii Today** and Messenger's tabs (Today, Top Plays, Help), Fun & Games (osu! display pictures and emoticons,
  MSN's classic ones, games in conversations), staff page (`/staff`, Torii admins and GMT) with a log.

## What Torii needs to do

1. **A DNS record for the Messenger host**, e.g. `msn.shikkesora.com`, **DNS-only** (grey cloud in Cloudflare):
   Messenger's own ports can't go through Cloudflare. Open **1863** and **1864** (TCP) to the world, plus 80 and 443.
2. **An OAuth client on Torii**, with the redirect `https://<MSN_HOST>/auth/callback`. Signed in to Torii as the
   account that should own it:
   ```sh
   curl -X POST https://<torii-server>/api/private/oauth-app/create \
     -H "Authorization: Bearer <your access token>" -H "Content-Type: application/json" \
     -d '{"name": "Torii Messenger", "redirect_uris": ["https://<MSN_HOST>/auth/callback"]}'
   ```
   Its `client_id` and `client_secret` go in `.env`. The site uses the authorization-code grant (scopes `identify`,
   and `friends.read` for the friends import) and client credentials (scope `public`) for looking players up.
   Torii's website needs its `/oauth/authorize` page, which torii-server redirects to.
3. **Optional, for "now playing" and `!online`**: run torii-server-spectator with the `/msn/presence` endpoint
   (branch `msn-presence`, one file) and set `MSN_PRESENCE_TOKEN` there to a random value (`openssl rand -hex 32`).
   Put the same value in `.env` here, with `SPECTATOR_URL` set to where this server reaches the spectator
   (e.g. `http://127.0.0.1:8006`). Without it everything else works; the line and `!online` stay off.

## Setting it up

On the server, next to Torii (its own compose project, host networking throughout):

```sh
git clone <this repo> /opt/torii-msn && cd /opt/torii-msn
cp .env.example .env                       # fill in: MSN_HOST, OSU_URL, the OAuth client, secrets
cp settings_local.py.example settings_local.py   # the Messenger host in three places, and two passwords
sh tools/fetch_installers.sh               # Microsoft's Messenger installers, from the Internet Archive
docker compose up -d --build
```

- **Escargot** listens on 0.0.0.0:1863 (sign-in) and 0.0.0.0:1864 (chats), and 127.0.0.1:8081 (its HTTP services).
- **The site** on 127.0.0.1:8090, **BanchoBot** signs in like a Messenger client; its password is made on first
  start in `data/banchobot-password`.
- **Caddy** on 80 and 443 for `MSN_HOST`, with its own Let's Encrypt certificate.

### Behind nginx (when 80/443 are taken)

Set `CADDY_HTTP_PORT=8088` (any free port) in `.env`, and have nginx take `MSN_HOST` on both 80 and 443, with its
own certificate for it, passing everything to Caddy's HTTP port:

```nginx
server {
    listen 80;
    listen 443 ssl;
    server_name msn.shikkesora.com;
    # ssl_certificate ...; ssl_certificate_key ...;
    client_max_body_size 10m;
    location / {
        proxy_pass http://127.0.0.1:8088;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}
```

Plain HTTP has to stay plain HTTP (no redirect in nginx): Messenger loads its tab icons and Today pages over HTTP,
and Windows XP's and 7's browsers can't do today's HTTPS. Caddy sends browsers to HTTPS itself where it should.

### Changing the Messenger host

The host is in `.env` (`MSN_HOST`), `settings_local.py`, and built into Setup and the patcher: change
`Server` in `installer/Setup.cs` and `Net48Url` in `installer/Program.cs`, and `$Server` in `patcher/patch-msn.ps1`,
then rebuild Setup (`cd installer && dotnet build -c Release`, copy `bin/Release/net48/ToriiMessengerSetup.exe` to
`web/torii_msn_web/downloads/`).

## Deploying updates

```sh
cd /opt/torii-msn && ./deploy.sh
```

Pulls, rebuilds the image, restarts escargot, web and bot (Messenger users are signed out and sign back in on their
own), restarts Caddy. Backups: `./backup.sh <folder>` (consistent SQLite copies, offline messages and pictures, the
settings).

## Data

In `data/` (not in git): `escargot.sqlite` (Messenger accounts, contacts), `torii.sqlite` (which Torii player owns
which address, settings, staff log), `storage/` (offline messages, WLM display pictures), BanchoBot's password and
state. `settings_local.py` and `.env` hold the secrets.

Accounts without a Torii link (tests): `docker compose exec escargot python script/user.py --oldmsn <email> <name>`.
Checking sign-in for every protocol from the server: `python tools/protocol_test.py <address> <password> --hotmail`.

## Showing addresses on Torii profiles

Players can choose to show their address. `GET https://<MSN_HOST>/torii-api/users/<torii user id>` answers
`{"address": "...", "online": true}` for those who do (404 otherwise), if Torii's website wants to show it.

## Licence

Escargot is CC BY-NC 4.0: this is a free, non-commercial service. Not affiliated with Microsoft.
