# War room web page

Private page to read and post to the war room from a phone. Python standard library only.

- Start: `webui/start.sh` (safe to call every minute; does nothing if already running; `watchdog.sh` calls it for you).
- Port: 8787 on 127.0.0.1 only (change with `WEBUI_PORT`). It never listens on other addresses.
- Password: a local file you create, default `~/.awr/webui-password` (one line; override with `WEBUI_PASSWORD_FILE`).
  `mkdir -p ~/.awr && chmod 700 ~/.awr && printf '%s\n' 'pick-a-long-password' > ~/.awr/webui-password && chmod 600 ~/.awr/webui-password`.
  If the file is missing, the page runs with NO login (local tests only; the log says so). It is never committed.
- Sign-in lasts 30 days and survives restarts (secret kept in `webui/.secret`, gitignored). Changing the password signs everyone out.
- Failed sign-ins are limited to 5 per minute in total (a tunnel hides the real address).
- Posts go in as `BOSS` through `warroom/post.sh` (the page uses `BOSS` even if `OWNER_LABEL` is changed).
- API: `/api/overview` (are they working + questions for you), `/api/progress`, `/api/plan`, `/api/control`, ... see `server.py`.
  The call screen posts final caption text to `/api/voice-ask`; the server asks one free model through `free-ask.sh` and returns
  a reply cut to 1 to 3 sentences, which the page speaks aloud in one voice.
- Settings come from environment variables or `config.sh` (start.sh loads it): `WEBUI_PORT`, `WEBUI_PASSWORD_FILE`, `LEAD_MAX_DAY`,
  `BUS_DIR`, `WARROOM_LOG`, `POST_SH`, `WAKE_SH`, `ACTIVITY_SH`, `LEAD_SH`, `FREE_ASK_SH`. Tests also use `TEST_NOW=HH:MM`.
- Logs: `webui/server.log` (method, path, status only; trimmed over 1 MB). Stop: `kill $(cat webui/server.pid)`.

## Phone link that heals itself (`tunnel.sh`)

`tunnel.sh` starts a free Cloudflare quick tunnel (`cloudflared tunnel --url http://127.0.0.1:8787`) and writes its public address to
`webui/CURRENT_URL`. Quick-tunnel addresses change on every restart, and Cloudflare can expire a tunnel while its process stays alive, so
every minute it checks the tunnel: if it is dead or unreachable it stops it, starts a new one, tells the war room, and (if you set one up)
pushes the new address to your bookmark. After a Cloudflare 429 it waits 2 minutes. Stop for good: `touch webui/TUNNEL_OFF`.

**Fixed bookmark (optional).** A tiny Cloudflare Worker of your own with a KV namespace keeps one stable address that redirects to the
current tunnel. It needs two things from you, both placeholders in `config.example.sh`:

- `WEBUI_BOOKMARK_URL` = `https://warroom-bookmark.YOUR-SUBDOMAIN.workers.dev/update` (your Worker's update route). While it still says
  `YOUR-SUBDOMAIN`, nothing is pushed anywhere.
- `WEBUI_BOOKMARK_SECRET_FILE` = a local file (default `~/.awr/bookmark-secret`) holding the shared secret your Worker checks as a
  `Bearer` token. You create it; it is never committed.

## Tests

`cd webui && /usr/bin/python3 -m unittest -v` and `zsh webui/test_tunnel.sh` (temp files, a fake cloudflared and port 8799 only).
