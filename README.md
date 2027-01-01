<p align="center"><img src="https://24brief.awdevhardware.app/logo.png" width="128" alt="24Brief logo"></p>

# 24Brief

Flight dispatch and briefing web app for the ATC24 community (PTFS on Roblox). A single-process Flask app with an inline HTML/CSS/JS frontend. The application core and every image asset ship encrypted as `nucleo24.bin`; the tracked `app.py` is a small loader that unlocks the bundle at startup with the operator's Discord client credentials and serves the images from memory.

Project page: https://isaac-9995.github.io/24brief/
Live app: https://24brief.awdevhardware.app/

## Features

- Main page at `/` with the pilot client (briefing, map and charts) at `/app`
- Searchable PTFS aircraft catalog in the New flight Aircraft field (type to filter, arrow keys or click to pick)
- Live traffic map on AeroNav world tiles, fed by the 24data WebSocket (`wss://24data.ptfs.app/wss`) with REST fallback
- Flight-plan stream over the 24data WebSocket (`FLIGHT_PLAN` and `EVENT_FLIGHT_PLAN`): filed callsigns matched to aircraft, structured boarding-pass card for each aircraft, persisted 6-hour plan cache
- SimBrief-style OFP, `REMARKS`, and Discord `/createflightplan` command with copy buttons
- Airport chart catalog read from AeroNav Charts (`aeronav.space`), with chart links opening directly on AeroNav, plus online controllers and ATIS
- Automatic route generation ported from AeroNav's route planner (SID/STAR-labelled options)
- 24Stats at `/24stats`: personal flight logbook and ATC controller stats fed by 24data. Filing a flight plan starts tracking a flight (callsign, aircraft, rules, flight level, route, departure/arrival) and it is saved automatically when you land at the arrival airport; flights without a plan are not logged. ATC sessions are tracked from live 24data `/controllers` assignments matched to your Roblox username: only controllers whose Roblox username matches a pilot already registered in 24Brief (`stats24.json`) are logged, everyone else is ignored. The observer runs on the server from process start, even when nobody has 24Brief open in a browser; active controller sessions appear immediately in the totals, charts and recent-session table and remain saved when you sign off (sessions under 30 seconds are ignored). Includes airport passport beside an interactive route map (AeroNav world tiles with pan, zoom, fit, hover details and selectable airports/routes), ATC totals by airport and position, and CSV/JSON export (`/24stats/export?fmt=csv`, `fmt=atc.csv`, `fmt=json`). Access is limited to staff plus the `STATS_IDS` allowlist (or `DISCORD_STATS_IDS` env var). Manual flight entries are staff-only, logged from the 24Stats tab in the Staff panel (`/staff?tab=24stats`)
- Discord OAuth login required for the pilot client (full-screen sign-in gate with Terms/Privacy agreement), restricted to members of the ATC24 server; Roblox username read from the member's server nickname
- Aeronautical-chart paper theme with a dark mode toggle

## Run locally

```bash
pip install -r requirements.lock
python app.py
```

`requirements.txt` lists the minimum supported versions; `requirements.lock` pins the exact tested versions, including transitive dependencies (Flask 3.1.3 or later).

Open http://127.0.0.1:5000 — the main page, with the pilot client at http://127.0.0.1:5000/app

Running the app requires the operator's Discord application credentials: the loader derives the decryption key for `nucleo24.bin` from `client_secret` in `discord.json` (git-ignored, next to `app.py`) or from the `DISCORD_CLIENT_SECRET` environment variable. Without them the core stays locked.

> Use a single process — the 24data WebSocket thread and caches live in memory, and 24data allows at most 3 simultaneous WebSocket connections.

## Protection

- AI crawlers, scrapers and archivers get a `403` by User-Agent policy, and `robots.txt` opts every major AI agent out
- `TDM-Reservation: 1`, `Content-Signal: search=yes, ai-train=no, ai-input=no`, `X-Robots-Tag: noai, noimageai, noarchive`, a strict Content Security Policy and frame denial on every response
- Hidden honeypot paths, disallowed in `robots.txt`, block offending connections for 24 hours
- Generous per-connection request limits on HTML pages and strict rate limits on sign-in
- Image assets are served by the backend from memory with hotlink protection (`Sec-Fetch-Site` / `Referer` checks; only the GitHub Pages landing page may embed the logo cross-origin)
- The source core (including 24Stats) and every image asset are stored encrypted inside `nucleo24.bin`; no plaintext application code or image files are published in the repository

## Configuration

Copy your Discord application credentials into `discord.json` (git-ignored) in the same folder as `app.py`, or set environment variables:

| Key | Env var |
|---|---|
| `client_id` | `DISCORD_CLIENT_ID` |
| `client_secret` | `DISCORD_CLIENT_SECRET` |
| `guild_id` | `DISCORD_GUILD_ID` |
| `redirect_uri` | `DISCORD_REDIRECT_URI` |

In the Discord Developer Portal add your callback URL (e.g. `http://127.0.0.1:5000/callback`) under **OAuth2 → Redirects**, and use the scopes `identify`, `guilds`, `guilds.members.read`.

Never commit `discord.json` or any bot token. On first start 24Brief generates `secret24.key` (random session signing key, or set the `SECRET_KEY` environment variable to override it) and `backup24.key` (token used to download backups, or set `BACKUP_TOKEN`); both are git-ignored and kept owner-only on Linux.

Every 2 days 24Brief writes a zip backup of its data files (`stats24.json`, `briefings24.json`, `mod24.json`, `reports24.json`, `tickets24.json`) to `backups24/`, keeping the latest 10 on the server. A fresh zip can be downloaded anytime from the Staff panel Overview tab, or as a staff session / `X-Backup-Token` request to `/backup/24brief.zip`. To keep automatic copies on a local computer, run `backup_pull.py` on a schedule: it reads `backup_pull.json` (`url`, `token`, `dest`, `keep`) and saves the zip into `dest` (default `~/Documents/24Brief Backups`), skipping duplicates.

## Hosting

The live instance runs on an awdevHardware VPS at https://24brief.awdevhardware.app/ as a single systemd service (`24brief.service`, `app.py` on `PORT=8080` behind a reverse proxy), with the Discord credentials in `.env` (never committed). Public server status: https://status.awdevhardware.org/

Updating the live instance:

```bash
cd /opt/24brief && git pull
/opt/24brief/.venv/bin/pip install -r requirements.lock   # when requirements.txt or requirements.lock changes
systemctl restart 24brief
```

If the server clone ever diverges from `main`, reset it in place:

```bash
cd /opt/24brief && git fetch origin && git reset --hard origin/main
systemctl restart 24brief
```

The repository publishes the loader and the encrypted runtime bundle only; the application core and its assets are not distributed in plaintext and self-hosting from the repository is not supported. Rotating the Discord client secret also requires rebuilding `nucleo24.bin` with the new secret.

## Credits

- Data: [24data](https://24data.ptfs.app)
- Charts, routes, navdata and map: [AeroNav Charts](https://aeronav.space)

Unofficial planner for ATC24 / PTFS. Not for real-world aviation.
