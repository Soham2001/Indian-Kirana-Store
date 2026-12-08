"""Telegram bot entrypoint. This is the entire "UI" -- there is no other
surface. Each incoming message becomes one agent.run() call; the model
decides what tools to call, we execute them against the DB, and whatever it
generates (an invoice PDF, a sales deck) gets sent back as a document.
"""
import asyncio
import logging
import os
import re
from pathlib import Path

from pydantic_ai.exceptions import FallbackExceptionGroup, ModelHTTPError
from telegram import Update
from telegram.error import Conflict
from telegram.ext import Application, CommandHandler, ContextTypes, MessageHandler, filters

from agent import store_agent
from agent_deps import AgentDeps
from config import BASE_DIR, OWNER_USER_IDS, TELEGRAM_BOT_TOKEN
from db.database import Base, engine, session_scope
from prompts.system_prompt import build_system_prompt
from services.idempotency import claim_update

# Back off and retry on a 429 before surfacing it -- one message can cost
# several model round-trips, so free-tier quotas are easy to brush.
RATE_LIMIT_BACKOFFS = [5, 15, 30]

# A provider failure arrives in one of two shapes. A single model raises
# ModelHTTPError directly; a FallbackModel (any AGENT_FALLBACK_MODELS chain)
# instead raises FallbackExceptionGroup once every entry has failed, with the
# real errors as sub-exceptions. Both are caught together everywhere below --
# matching only ModelHTTPError meant that with a fallback chain configured a
# rate-limited run never hit the backoff and the owner was told "something
# went wrong" instead of that we were being throttled.
MODEL_FAILURES = (ModelHTTPError, FallbackExceptionGroup)


def _is_rate_limited(exc: BaseException) -> bool:
    """True if this failure was (or contains) a provider 429."""
    if isinstance(exc, ModelHTTPError):
        return exc.status_code == 429
    return any(_is_rate_limited(sub) for sub in getattr(exc, "exceptions", ()))

# Some models write a tool call out as literal text (varying malformed shapes)
# instead of actually invoking it, so nothing runs. Matched loosely.
FAKE_TOOL_CALL_RE = re.compile(r"<function[=_]\w+", re.IGNORECASE)
MAX_FAKE_CALL_RETRIES = 2


class _FakeToolCallInText(Exception):
    """Raised *inside* the agent's transaction when the model wrote a tool call
    out as text, so that session_scope rolls that attempt back.

    Rolling back is the whole point. By the time a fake call shows up in the
    final output, the model may already have executed real tool calls in the
    same turn. Committing those and then re-running the same message from
    scratch applies them twice -- a stock-in counted double, two finalized
    bills for one order, two khata credits on a credit sale, with the owner
    seeing a single confirmation. The retry is only safe if the attempt it
    replaces left nothing behind.
    """

    def __init__(self, output: str):
        self.output = output
        super().__init__("model wrote a tool call out as text")


def _strip_fake_tool_call(output: str) -> str:
    """Keep whatever precedes the fake call, drop the garbage from there on.

    Splits on the same case-insensitive pattern that detected it: a literal
    lowercase "<function" would match "<FUNCTION=..." in the regex above but
    fail to strip it, leaving the raw garbage in the owner's reply.
    """
    return FAKE_TOOL_CALL_RE.split(output, maxsplit=1)[0].strip()

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("supermarket-agent")

# Silence per-HTTP-request INFO spam (httpx logs every long-poll getUpdates and
# leaks the token in each URL). Real failures still surface at WARNING+.
for _noisy in ("httpx", "httpcore", "telegram.ext.Updater", "telegram.ext.Application"):
    logging.getLogger(_noisy).setLevel(logging.WARNING)

# Plain human-readable transcript of every message and reply, separate from the
# operational log above.
LOG_DIR = BASE_DIR / "logs"
LOG_DIR.mkdir(exist_ok=True)
conversation_logger = logging.getLogger("conversation")
conversation_logger.setLevel(logging.INFO)
_conv_handler = logging.FileHandler(LOG_DIR / "conversations.log", encoding="utf-8")
_conv_handler.setFormatter(logging.Formatter("%(asctime)s [chat %(chat_id)s] %(role)s: %(message)s"))
conversation_logger.addHandler(_conv_handler)
conversation_logger.propagate = False  # don't also dump these onto the console handler above


def _log_turn(chat_id: int, role: str, message: str) -> None:
    conversation_logger.info(message, extra={"chat_id": chat_id, "role": role})

# Short-range conversation continuity only -- all durable state is in the DB,
# so this can be bounded. Stored per-turn (not a flat list) and trimmed to the
# last few turns to cap the token cost of resending history each request;
# dropping whole turns avoids leaving a tool_use without its tool_result.
MAX_HISTORY_TURNS = 3
CHAT_HISTORIES: dict[int, list[list]] = {}


def _flatten_history(chat_id: int) -> list:
    turns = CHAT_HISTORIES.get(chat_id, [])
    return [msg for turn in turns[-MAX_HISTORY_TURNS:] for msg in turn]


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.effective_message.reply_text(
        "Kirana Ops Agent online. Tell me what you need in plain English -- "
        "receive stock, cut a bill, check stock, khata, or ask for a report."
    )


async def new_chat(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    CHAT_HISTORIES.pop(update.effective_chat.id, None)
    await update.effective_message.reply_text(
        "Started a fresh conversation. Standing preferences (payment default, "
        "preferred brands, shop details) still apply."
    )


async def _run_one_turn(text: str, chat_id: int, history: list):
    """One agent turn, retried on a fake-tool-call reply (no backoff -- it's
    nondeterministic and usually self-corrects).

    Each attempt is its own transaction. A clean reply commits it; a fake tool
    call raises _FakeToolCallInText, which rolls it back, so the retry cannot
    double-apply whatever the previous attempt wrote.
    """
    last_output = ""
    for fake_call_attempt in range(MAX_FAKE_CALL_RETRIES + 1):
        try:
            with session_scope() as session:
                instructions = build_system_prompt(session)
                deps = AgentDeps(session=session, chat_id=str(chat_id))
                result = await store_agent.run(
                    text, deps=deps, instructions=instructions, message_history=history
                )
                if FAKE_TOOL_CALL_RE.search(result.output):
                    raise _FakeToolCallInText(result.output)
                # Session commits on the `with` block's normal exit.
                return result.output, list(deps.pending_files), result.new_messages()
        except _FakeToolCallInText as fake:
            last_output = fake.output
            logger.info(
                "Model wrote a tool call out as text instead of calling it "
                "(attempt %s/%s); rolled that attempt back, retrying",
                fake_call_attempt + 1, MAX_FAKE_CALL_RETRIES + 1,
            )

    # Every attempt was rolled back, so nothing was written and the apology can
    # say so truthfully. Deliberately no pending_files: an invoice or deck
    # generated during a rolled-back attempt describes rows that no longer
    # exist. Deliberately no history either -- banking the garbage turn would
    # only prime the model to repeat it on the next message.
    cleaned = _strip_fake_tool_call(last_output)
    fallback = "Something didn't go through cleanly there -- nothing was changed. Please try again."
    return (f"{cleaned}\n\n{fallback}" if cleaned else fallback), [], []


async def _run_agent_with_retry(text: str, chat_id: int, history: list):
    """_run_one_turn plus a 429 backoff. A failed attempt commits nothing, so
    retrying from scratch is safe.
    """
    backoffs = [0, *RATE_LIMIT_BACKOFFS]
    for attempt, backoff in enumerate(backoffs):
        if backoff:
            logger.info(
                "Rate-limited by the model provider; retrying in %ss (attempt %s/%s)",
                backoff, attempt, len(backoffs) - 1,
            )
            await asyncio.sleep(backoff)
        try:
            return await _run_one_turn(text, chat_id, history)
        except MODEL_FAILURES as e:
            if _is_rate_limited(e) and attempt < len(RATE_LIMIT_BACKOFFS):
                continue
            raise


async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    # Read effective_message (the filter matched on it, not update.message).
    message = update.effective_message
    if message is None or not message.text:
        return

    chat_id = update.effective_chat.id
    text = message.text

    # Telegram redelivers un-acked updates -- claim the update_id first so a
    # duplicate delivery is a silent no-op.
    with session_scope() as dedup_session:
        if not claim_update(dedup_session, update.update_id):
            logger.info("Skipping duplicate update_id=%s", update.update_id)
            return

    _log_turn(chat_id, "USER", text)

    try:
        history = _flatten_history(chat_id)
        reply_text, files_to_send, new_turn = await _run_agent_with_retry(text, chat_id, history)
        # Empty when every attempt was rolled back -- don't bank a dead turn.
        if new_turn:
            CHAT_HISTORIES.setdefault(chat_id, []).append(new_turn)
            del CHAT_HISTORIES[chat_id][:-MAX_HISTORY_TURNS]

        if reply_text:
            await message.reply_text(reply_text)
        for path in files_to_send:
            await message.reply_document(document=path, filename=path.name)

        log_line = reply_text or ""
        if files_to_send:
            log_line += (" " if log_line else "") + " ".join(f"[sent {p.name}]" for p in files_to_send)
        _log_turn(chat_id, "BOT", log_line)

    except MODEL_FAILURES as e:
        logger.exception("Model provider error for chat_id=%s", chat_id)
        if _is_rate_limited(e):
            error_reply = "Still getting rate-limited after a few retries -- please try again in a minute."
        else:
            error_reply = "Something went wrong on my end and nothing was changed. Please try again."
        await message.reply_text(error_reply)
        _log_turn(chat_id, "BOT", f"[error] {error_reply}")

    except Exception:
        logger.exception("Failed to handle message for chat_id=%s", chat_id)
        error_reply = "Something went wrong on my end and nothing was changed. Please try again."
        await message.reply_text(error_reply)
        _log_turn(chat_id, "BOT", f"[error] {error_reply}")


async def log_rejected(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Anything that failed the owner filter lands here (handler group 1).

    Strangers get no reply on purpose: answering confirms the bot is live and
    worth probing. The attempt is logged instead -- the user_id is exactly what
    goes into OWNER_USER_IDS, so this doubles as how the owner finds their own
    ID the first time (start with a placeholder, message the bot, read the log).

    Only identifiers are logged, never the message text: logs/bot.log is not
    the place for a stranger's content.
    """
    user = update.effective_user
    chat = update.effective_chat
    logger.warning(
        "Ignoring update from non-owner: user_id=%s username=%s chat_id=%s chat_type=%s. "
        "Add that user_id to OWNER_USER_IDS if it should be allowed.",
        getattr(user, "id", None),
        getattr(user, "username", None),
        getattr(chat, "id", None),
        getattr(chat, "type", None),
    )


async def on_error(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Telegram hands a `Conflict` to every instance when a second consumer
    calls getUpdates on the same token. python-telegram-bot does not recover
    from it: the polling loop stops for good while the process stays alive, so
    the bot goes silently deaf and no supervisor notices -- the process is
    still there, nothing crashed, nothing to restart.

    Exiting turns that silent failure into a loud one. Whatever is supervising
    (a Fly machine restart policy, or run_bot.cmd's loop when self-hosted)
    brings up a single clean instance that re-establishes polling. os._exit is
    deliberate over sys.exit: this runs inside the asyncio event loop, where a
    SystemExit would just be swallowed as a task exception.
    """
    if isinstance(context.error, Conflict):
        logger.error(
            "Another getUpdates consumer took over this token -- exiting so the "
            "supervisor restarts a single clean instance."
        )
        os._exit(1)
    logger.exception("Unhandled error while processing an update", exc_info=context.error)


def main() -> None:
    if not TELEGRAM_BOT_TOKEN:
        raise SystemExit("TELEGRAM_BOT_TOKEN is not set -- copy .env.example to .env and fill it in.")

    # Fail closed. An unset allowlist would otherwise mean "anyone who finds
    # the bot can reprice stock, cut bills and read the khata", so refuse to
    # start instead -- a config slip must never be the permissive case.
    if not OWNER_USER_IDS:
        raise SystemExit(
            "OWNER_USER_IDS is not set -- refusing to start rather than accept commands "
            "from anyone who finds this bot. Set it to your numeric Telegram user ID, "
            "comma-separated for more than one: OWNER_USER_IDS=123456789\n"
            "Don't know yours? Set OWNER_USER_IDS=0, start the bot, send it any message, "
            "and read the 'Ignoring update from non-owner: user_id=...' line in logs/bot.log."
        )

    # Creates missing tables, leaves existing data untouched (no migrations).
    Base.metadata.create_all(engine)

    # The allowlist is enforced as a filter on every handler, not as a check
    # inside the callbacks, so an unguarded handler added later cannot quietly
    # become a way in. ChatType.PRIVATE on top of it means even the owner's own
    # messages in a group are ignored -- the till never runs where others can
    # see it, and a group's other members can't reply into an owner's turn.
    owner_only = filters.User(user_id=list(OWNER_USER_IDS)) & filters.ChatType.PRIVATE

    application = Application.builder().token(TELEGRAM_BOT_TOKEN).build()
    application.add_handler(CommandHandler("start", start, filters=owner_only))
    application.add_handler(CommandHandler("new", new_chat, filters=owner_only))
    application.add_handler(
        MessageHandler(filters.TEXT & ~filters.COMMAND & owner_only, handle_message)
    )
    # Group 1 runs after group 0, and only matches what group 0 refused, so an
    # owner's message never reaches it.
    application.add_handler(MessageHandler(~owner_only, log_rejected), group=1)
    application.add_error_handler(on_error)

    logger.info("Owner allowlist active for %s user id(s), private chats only.", len(OWNER_USER_IDS))

    logger.info("Starting bot...")
    application.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
