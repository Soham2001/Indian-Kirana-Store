# Deploying the bot to Fly.io

The bot uses **long polling**, so it needs no public URL, no open ports, and no
TLS — just one always-on worker with outbound internet. It's packaged as a
container (`Dockerfile` + `.dockerignore`); `fly.toml` holds the non-secret
config. The SQLite DB sits on a persistent Fly volume, so bills, khata, stock and
preferences survive restarts and redeploys.

> **One instance only.** Telegram allows a single `getUpdates` consumer per bot
> token — a second machine would 409-conflict and break polling, and each machine
> gets its own volume, so the data would split too. Keep the count at 1.

## Prerequisites

1. A Fly.io account. A card on file is required for verification; one
   `shared-cpu-1x` machine is a few cents/day and typically sits inside trial
   credit for a review window.
2. `flyctl`:
   - **Windows (PowerShell):** `iwr https://fly.io/install.ps1 -useb | iex`
   - **macOS/Linux:** `curl -L https://fly.io/install.sh | sh`

   The installer drops it at `~/.fly/bin/flyctl.exe` and does not add it to
   `PATH` for the current shell — either restart the shell or call it by full
   path.
3. `flyctl auth login`. This opens a browser. If no browser opens, create a token
   at [fly.io/user/personal_access_tokens](https://fly.io/user/personal_access_tokens)
   and set `FLY_API_TOKEN` instead — note that `flyctl auth token` only *displays*
   the current token, it does not set one.

## One-time setup

Run from the project root.

```bash
# 1. Register the app + pick a unique name (keeps the existing fly.toml).
#    Answer "No" if it offers to deploy now -- secrets + volume come first.
fly launch --no-deploy --copy-config

# 2. Create the persistent volume the DB lives on (name must match fly.toml).
fly volumes create kirana_data --size 1 --region bom

# 3. Set the secrets (from your local .env -- do NOT commit these).
#    Only the providers the model chain uses are required: with the default
#    chain that's Telegram + Gemini + Groq.
fly secrets set \
  TELEGRAM_BOT_TOKEN="<your token>" \
  GEMINI_API_KEY="<your key>" \
  GROQ_API_KEY="<your key>"
#   Optional, only if AGENT_MODEL/AGENT_FALLBACK_MODELS point at them:
#   OPENROUTER_API_KEY=...  HF_TOKEN=...  CEREBRAS_API_KEY=...
```

## Deploy

```bash
fly deploy
```

Builds on Fly's remote builder, so local Docker isn't required. On boot the
container runs `python seed.py && python app.py` — seeding is idempotent, so it
populates the catalogue on the first (empty) volume and is a no-op afterwards.

## Verify

```bash
fly logs      # expect "Starting bot..." and no tracebacks
fly status    # exactly 1 running machine
```

Then message the bot on Telegram (**@personal_tweet_bot**) and run a scenario.

## Everyday ops

- **Redeploy after code changes:** `fly deploy` (the volume and its data persist).
- **Change the model:** edit `AGENT_MODEL` / `AGENT_FALLBACK_MODELS` in `fly.toml`
  `[env]`, then `fly deploy`. Provider keys stay in `fly secrets`.
- **Reset the store:** `fly ssh console -C "rm -f /data/store.db"`, then restart;
  the next boot re-seeds a fresh catalogue.
- **Never scale up:** `fly scale count 1`. See the one-instance note above.

## Notes

- **Only one host at a time.** If the bot is also running locally (the
  `local_deployment` branch sets it up as a Windows scheduled task), stop that
  first — two pollers on the same token conflict.
- **Migrating existing data:** the volume starts empty, so a Fly deploy begins
  with a freshly seeded catalogue and no history. To carry over a local
  `store.db`, copy it up with `fly sftp shell` before first use.
