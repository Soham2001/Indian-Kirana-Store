@echo off
REM Launcher + supervisor for running the bot as an always-on background task on
REM Windows (see DEPLOY.md, Option C). Task Scheduler starts this once at logon;
REM this script then keeps the bot alive itself and never exits on its own.
REM
REM Supervising here rather than leaning on Task Scheduler's "restart on failure"
REM is deliberate: that policy only fires when the action reports a non-zero exit
REM code, which is easy to lose in batch (any successful command in between --
REM even an echo -- resets ERRORLEVEL). A plain loop has no such footgun, and it
REM restarts in seconds instead of the 1-minute minimum the task policy allows.
REM
REM Everything is appended to logs\bot.log because a background task has no
REM console -- without this redirect, tracebacks would be lost entirely.

setlocal
cd /d "%~dp0"
if not exist "logs" mkdir "logs"

REM Seed once per launch, not per restart loop: it is idempotent (skips rows that
REM already exist), so it populates an empty DB and is a no-op afterwards. A
REM seeding failure is fatal on purpose -- better to stop loudly than to run the
REM bot against a half-built catalogue.
echo.>> "logs\bot.log"
echo === launcher started %DATE% %TIME% >> "logs\bot.log"
".venv\Scripts\python.exe" seed.py >> "logs\bot.log" 2>&1
if errorlevel 1 (
    echo === seeding FAILED - not starting the bot >> "logs\bot.log"
    exit /b 1
)

:loop
".venv\Scripts\python.exe" app.py >> "logs\bot.log" 2>&1
REM Capture immediately: the echo below would otherwise clobber ERRORLEVEL.
set "RC=%ERRORLEVEL%"
echo === bot exited with code %RC% at %DATE% %TIME% - restarting in 10s >> "logs\bot.log"
REM Brief pause so a hard-failing config (bad token, missing key) crash-loops at
REM a readable rate in the log instead of spinning the CPU.
timeout /t 10 /nobreak > nul
goto loop
