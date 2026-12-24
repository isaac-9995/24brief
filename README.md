<p align="center"><img src="logo.png" width="128" alt="24Brief logo"></p>

# 24Brief

Flight dispatch and briefing web app for the ATC24 community (PTFS on Roblox). A single-file Flask app (`app.py`) with an inline HTML/CSS/JS frontend.

Project page: https://isaac-9995.github.io/24brief/
Live app: https://two4brief-1o1u.onrender.com/

## Features

- Main page at `/` with the pilot client (briefing, map and charts) at `/app`
- Live traffic map on AeroNav world tiles, fed by the 24data WebSocket (`wss://24data.ptfs.app/wss`) with REST fallback
- Flight-plan matching: filed callsigns, structured boarding-pass card for each aircraft, persisted plan cache
- SimBrief-style OFP, `REMARKS`, and Discord `/createflightplan` command with copy buttons
- Airport chart catalog crawled from the public AeroNav Charts Google Drive (one folder per ICAO), with online controllers and ATIS
- Automatic route generation ported from AeroNav's route planner (SID/STAR-labelled options)
- Discord OAuth login required for the pilot client (full-screen sign-in gate with Terms/Privacy agreement), restricted to members of the ATC24 server; Roblox username read from the member's server nickname
- Aeronautical-chart paper theme with a dark mode toggle

## Run locally

```bash
pip install -r requirements.txt
python app.py
```

Open http://127.0.0.1:5000 — the main page, with the pilot client at http://127.0.0.1:5000/app

> Use a single process — the 24data WebSocket thread and caches live in memory, and 24data allows at most 3 simultaneous WebSocket connections.

## Configuration

Copy your Discord application credentials into `discord.json` (git-ignored) in the same folder as `app.py`, or set environment variables:

| Key | Env var |
|---|---|
| `client_id` | `DISCORD_CLIENT_ID` |
| `client_secret` | `DISCORD_CLIENT_SECRET` |
| `guild_id` | `DISCORD_GUILD_ID` |
| `redirect_uri` | `DISCORD_REDIRECT_URI` |

In the Discord Developer Portal add your callback URL (e.g. `http://127.0.0.1:5000/callback`) under **OAuth2 → Redirects**, and use the scopes `identify`, `guilds`, `guilds.members.read`.

Never commit `discord.json` or any bot token.

## Deploy on Render (free)

The repo includes `render.yaml` for a free Render web service.

1. Open https://render.com/deploy?repo=https://github.com/isaac-9995/24brief and sign in with GitHub.
2. Render creates the `24brief` blueprint. The only value to fill in is `DISCORD_CLIENT_SECRET` (copy `client_secret` from your local `discord.json`). Client ID, guild ID and the callback URL (`https://two4brief-1o1u.onrender.com/callback`) are already set in `render.yaml`.
3. Add the callback URL (`https://<your-service>.onrender.com/callback`) in the Discord Developer Portal under **OAuth2 → Redirects** (keep `http://127.0.0.1:5000/callback` for local development).
4. Free services sleep after 15 minutes without traffic; the first request takes about a minute to wake.

## Credits

- Data: [24data](https://24data.ptfs.app)
- Charts: [AeroNav Charts Google Drive](https://drive.google.com/drive/folders/1LgaFuNboU7XOnN0sHTd53gWDJXO8K9RR) &middot; Routes, navdata and map: [AeroNav Charts](https://aeronav.space)

Unofficial planner for ATC24 / PTFS. Not for real-world aviation.
