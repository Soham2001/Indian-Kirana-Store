# Deploying the bot — self-hosted on Windows

The bot uses **long polling**, so it needs no public URL, no open ports, and no
TLS — just one always-on process with outbound internet. It runs directly from
the local `.venv` as a Windows scheduled task; there is no container and no
build step.

Config comes from `.env`, so `DATABASE_URL=sqlite:///data/store.db` keeps the DB
on ordinary local disk — nothing to provision, and no redeploy can wipe it.

> **One instance only.** Telegram allows a single `getUpdates` consumer per bot
> token — a second running copy would 409-conflict and break polling. The task is
> registered with `MultipleInstances = IgnoreNew` so a second copy can't start.

## Moving parts

| File / object | Role |
|---|---|
| `run_bot.cmd` | Seeds the DB once, then runs `app.py` in a supervisor loop, restarting it 10s after any exit. All output is appended to `logs\bot.log` (a background task has no console, so without this redirect tracebacks are lost). |
| `run_bot_hidden.vbs` | Windowless shim. A task run as the interactive user gets a visible console that would sit open on the desktop for the life of the bot; `wscript` has no console, so it launches the batch file hidden and waits for it. |
| Task `KiranaBot` | Trigger: at logon. No execution time limit, `MultipleInstances = IgnoreNew`. Restart-on-crash is handled by the loop in `run_bot.cmd`, not by the task's failure policy. |

Restarts are supervised in the batch file on purpose: Task Scheduler's "restart
on failure" only fires on a non-zero exit code, which is easy to lose in batch —
any successful command in between, even an `echo`, resets `ERRORLEVEL`. The loop
has no such footgun and recovers in ~10s instead of the 1-minute minimum the
task policy allows.

## Ops

```powershell
Get-ScheduledTask     -TaskName KiranaBot   # Ready = stopped, Running = up
Get-ScheduledTaskInfo -TaskName KiranaBot   # LastRunTime / LastTaskResult
Start-ScheduledTask   -TaskName KiranaBot
Stop-ScheduledTask    -TaskName KiranaBot
Get-Content .\logs\bot.log -Tail 30 -Wait   # live log
```

### Restarting (read this — `Stop-ScheduledTask` alone is not enough)

Task Scheduler reliably terminates only the process it launched (`wscript`); the
`cmd` and `python` descendants survive it. Stopping the task and starting it
again therefore leaves the *old* interpreter running, silently serving stale
code.

**To pick up code or `.env` changes**, don't stop the task at all — just kill the
interpreter and let the supervisor loop in `run_bot.cmd` relaunch it (~10s) with
the new code:

```powershell
Get-CimInstance Win32_Process -Filter "Name='python.exe'" |
  Where-Object CommandLine -like '*app.py*' |
  ForEach-Object { Stop-Process -Id $_.ProcessId -Force }
```

Filter on `Name='python.exe'` at the CIM level as above. A looser filter that
matches on `run_bot` across *all* processes will also match the command line of
the PowerShell window you are typing in, and kill your own shell.

**To stop the bot completely**, stop the task and then the leftovers:

```powershell
Stop-ScheduledTask -TaskName KiranaBot
Get-CimInstance Win32_Process | Where-Object {
    ($_.Name -eq 'python.exe'  -and $_.CommandLine -like '*app.py*') -or
    ($_.Name -eq 'cmd.exe'     -and $_.CommandLine -like '*run_bot.cmd*') -or
    ($_.Name -eq 'wscript.exe' -and $_.CommandLine -like '*run_bot_hidden.vbs*')
} | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }
```

Confirm it's really down: the connection check below should return no rows.
- **Reset the store:** stop the task, delete `data\store.db*`, start it again;
  the next launch re-seeds a fresh catalogue.

### Verifying it's actually up

The count that matters is the number of *interpreters*, not processes.
`.venv\Scripts\python.exe` is a launcher stub that re-execs
`C:\Python312\python.exe`, so a healthy bot shows **two** `python.exe` entries
with only the child holding the connection to Telegram:

```powershell
Get-NetTCPConnection -State Established |
  Where-Object RemoteAddress -like '149.154.*'
```

One or more rows means the bot is connected and polling.

## Limitations to know about

- **Uptime tracks the machine.** Sleep, hibernate, shutdown, or losing Wi-Fi
  stops the bot; it resumes on wake and restarts at next logon. Current power
  plan: never sleeps on AC, sleeps after 10 min on battery — so keep it plugged
  in.
- **Starts at logon, not at boot.** Registering it to run at startup under
  `SYSTEM` (so it comes up before anyone logs in) requires an elevated shell:
  re-register the same action with
  `New-ScheduledTaskPrincipal -UserId SYSTEM -LogonType ServiceAccount` and an
  `-AtStartup` trigger.
- **`logs\bot.log` and `logs\conversations.log` grow without bound.** Nothing
  rotates them; truncate occasionally if the bot runs for months.
- **Secrets sit in plaintext `.env`** on the machine, which is why `.gitignore`
  excludes it. Rotate the Telegram token if it ever leaks — it grants full
  control of the bot.

## Hosting it elsewhere later

`Dockerfile` and `.dockerignore` are still in the repo, so the bot can be run as
a container on any host that supports an always-on worker. Two caveats if you go
that route: the host must not sleep or scale to zero (this bot holds an outbound
connection and serves no HTTP, so idle-based hosts kill it), and you'd want a
persistent volume for `store.db` or the data resets on redeploy.
