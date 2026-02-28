#!/usr/bin/env python3
"""
sara_telegram.py — Telegram interface for Sara

Bridges messages between Telegram and Sara's Letta agent.
Also integrates with the neuron substrate orchestrator for:
  - Notifying the orchestrator of user activity (resets heartbeat timer)
  - Receiving proactive messages from Sara (neuron results, heartbeat thoughts)

Setup:
  1. Talk to @BotFather on Telegram, create a bot, get the token
  2. Set environment variables (or edit the config below):
       export TELEGRAM_BOT_TOKEN="your-token-here"
       export SARA_AGENT_ID="agent-a23b071b-8dbf-44c4-97b4-1391a8c57e6a"
       export LETTA_BASE_URL="http://localhost:8283"
       export ALLOWED_TELEGRAM_USER_ID="your-telegram-user-id"
  3. Install dependencies:
       pip install python-telegram-bot letta-client --break-system-packages
  4. Run:
       python3 sara_telegram.py

To find your Telegram user ID, message @userinfobot on Telegram.
"""

import os
import logging
import asyncio
import threading
from flask import Flask, request, jsonify
from telegram import Update
from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    filters,
    ContextTypes,
)
from letta_client import Letta

# ── Config ─────────────────────────────────────────────────────────────────────

TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "YOUR_TOKEN_HERE")
SARA_AGENT_ID = os.environ.get(
    "SARA_AGENT_ID", "agent-7d5e2b31-3547-469f-bbf0-d60c18535278"
)
LETTA_BASE_URL = os.environ.get("LETTA_BASE_URL", "http://localhost:8283")
NEURON_TOOLS_URL = os.environ.get("NEURON_TOOLS_URL", "http://127.0.0.1:5001")

# Lock to Kaili's Telegram account only. Set to None to allow anyone (not recommended).
ALLOWED_USER_ID = os.environ.get("ALLOWED_TELEGRAM_USER_ID", None)
if ALLOWED_USER_ID is not None:
    ALLOWED_USER_ID = int(ALLOWED_USER_ID)

# Chat ID for proactive messages from Sara.
# This gets set automatically when Kaili first messages the bot.
KAILI_CHAT_ID = None

# Port for the incoming webhook from the orchestrator
WEBHOOK_PORT = int(os.environ.get("SARA_WEBHOOK_PORT", "5002"))

# ── Logging ────────────────────────────────────────────────────────────────────

logging.basicConfig(
    format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger("sara_telegram")

# ── Letta Client ───────────────────────────────────────────────────────────────

letta = Letta(base_url=LETTA_BASE_URL)


# ── Helpers ────────────────────────────────────────────────────────────────────


def extract_sara_response(response) -> str:
    """
    Extract Sara's visible response text from Letta's message response.
    Letta returns multiple message types — we only want assistant_message content.

    Parsing priority:
    1. If [speech] tag exists, return everything after the last [speech] tag
    2. If only [thought] tags exist with no [speech], return nothing (she chose silence)
    3. If no tags at all, return the full content

    Mood tags in speech are kept — they're intentional for voice output.
    """
    raw_parts = []
    for msg in response.messages:
        if msg.message_type == "assistant_message" and msg.content:
            raw_parts.append(msg.content)

    if not raw_parts:
        return ""

    full_content = "\n\n".join(raw_parts)

    # If there's a [speech] tag, extract everything after the last one
    if "[speech]" in full_content:
        speech_section = full_content.split("[speech]")[-1].strip()
        if speech_section:
            return speech_section
        # [speech] tag was there but empty — she chose silence
        return ""

    # If there are [thought] tags but no [speech], she's thinking but not speaking
    if "[thought]" in full_content:
        return ""

    # No tags at all — return as-is (shouldn't normally happen with Sara)
    return full_content


def is_authorized(update: Update) -> bool:
    """Check if the message is from Kaili."""
    if ALLOWED_USER_ID is None:
        return True
    return update.effective_user.id == ALLOWED_USER_ID


def notify_orchestrator_activity():
    """
    Tell the orchestrator that user activity happened.
    This resets the heartbeat idle timer so Sara doesn't get a
    heartbeat in the middle of a conversation.
    """
    try:
        import requests
        requests.post(
            f"{NEURON_TOOLS_URL}/tools/user_activity",
            json={"event": "telegram_message"},
            timeout=2,
        )
    except Exception as e:
        logger.debug(f"Could not notify orchestrator of activity: {e}")


# ── Telegram Handlers ─────────────────────────────────────────────────────────


async def start_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle /start — first contact."""
    if not is_authorized(update):
        await update.message.reply_text("Sorry, Sara only talks to Kaili.")
        return

    global KAILI_CHAT_ID
    KAILI_CHAT_ID = update.effective_chat.id

    await update.message.reply_text(
        "Hey, Kaili. I'm here. Talk to me whenever."
    )


async def status_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle /status — check if Sara and Letta are reachable."""
    if not is_authorized(update):
        return

    try:
        agent = letta.agents.retrieve(agent_id=SARA_AGENT_ID)

        # Also check neuron substrate
        neuron_status = "offline"
        try:
            import requests
            resp = requests.get(f"{NEURON_TOOLS_URL}/tools/check_ponderings", timeout=2)
            if resp.ok:
                data = resp.json()
                queued = data.get("queue_summary", {}).get("neuron_queue", {}).get("queued", 0)
                processing = data.get("queue_summary", {}).get("neuron_queue", {}).get("processing", 0)
                neuron_status = f"online (queued: {queued}, processing: {processing})"
        except Exception:
            neuron_status = "offline"

        await update.message.reply_text(
            f"Systems check:\n"
            f"  Letta server: online\n"
            f"  Agent: {agent.name} ({SARA_AGENT_ID[:20]}...)\n"
            f"  Model: {agent.model}\n"
            f"  Neuron substrate: {neuron_status}\n"
            f"  Status: ready"
        )
    except Exception as e:
        await update.message.reply_text(
            f"Something's wrong — I can't reach my backend.\n\nError: {e}"
        )


async def memory_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle /memory — show Sara's current memory blocks."""
    if not is_authorized(update):
        return

    try:
        blocks = letta.agents.blocks.list(agent_id=SARA_AGENT_ID)
        text = ""
        for block in blocks:
            label = block.label if hasattr(block, "label") else "unknown"
            value = block.value if hasattr(block, "value") else ""
            preview = value[:300] + "..." if len(value) > 300 else value
            text += f"── {label} ──\n{preview}\n\n"
        await update.message.reply_text(text or "No memory blocks found.")
    except Exception as e:
        await update.message.reply_text(f"Couldn't read memory blocks: {e}")


async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle regular messages — send to Sara via Letta, relay response."""
    if not is_authorized(update):
        return

    user_text = update.message.text
    if not user_text:
        return

    # Capture chat ID for proactive messages
    global KAILI_CHAT_ID
    KAILI_CHAT_ID = update.effective_chat.id

    logger.info(f"Kaili: {user_text[:100]}")

    # Notify orchestrator so it resets heartbeat timer
    notify_orchestrator_activity()

    # Show typing indicator while Sara thinks
    await update.message.chat.send_action("typing")

    # tagging_information = "[self-awareness note — not from Kaili, from your own intake processing]"
    tagging_information = ""
    # Run message through a tagger
    try:
        import requests as req
        logger.info("Sending message to tagger...")
        enrichment = req.post("http://127.0.0.1:5003/tag", json={"message": user_text}, timeout=120).json()
        
        tagging_information += enrichment['context_package'] + "\n\n"
        # if tags.get("terms"):
        #     tagging_information += f"\n[context: unfamiliar terms detected: {', '.join(tags['terms'])}]"
        # if tags.get("questions"):
        #     tagging_information += f"\n[context: questions worth considering: {', '.join(tags['questions'])}]"
        # logger.info(f"Tagger: terms={tags.get('terms')}, questions={tags.get('questions')}")
    except Exception as e:
        logger.info(f"Intake tagger unavailable: {e}")

    user_text = tagging_information
    # user_text = tagging_information + "[end note]\n" + user_text
    logger.info(f"Would send: {user_text}")

    try:
        # Send message to Sara via Letta (direct, for immediate response)
        response = letta.agents.messages.create(
            agent_id=SARA_AGENT_ID,
            messages=[{"role": "user", "content": user_text}],
        )

        sara_text = extract_sara_response(response)

        # If Sara produced speech, send it
        if sara_text:
            logger.info(f"Sara: {sara_text[:100]}")

            # Telegram has a 4096 character limit per message
            if len(sara_text) <= 4096:
                await update.message.reply_text(sara_text)
            else:
                for i in range(0, len(sara_text), 4096):
                    await update.message.reply_text(sara_text[i : i + 4096])
                    await asyncio.sleep(0.3)
        else:
            # Sara is thinking but hasn't spoken — she might be using tools
            # and will respond in a subsequent step. Don't send anything.
            logger.info("Sara: (thinking, no speech yet)")

    except Exception as e:
        logger.error(f"Error talking to Letta: {e}")
        await update.message.reply_text(
            f"I'm having trouble reaching my backend. Error: {str(e)[:200]}"
        )


async def error_handler(update: object, context: ContextTypes.DEFAULT_TYPE):
    """Log errors."""
    logger.error(f"Exception while handling update: {context.error}")


# ── Proactive Message Webhook ──────────────────────────────────────────────────
# The orchestrator and sara_action tool call this to send proactive messages
# to Kaili outside of a direct conversation.

webhook_app = Flask("sara_webhook")


@webhook_app.route("/sara/send", methods=["POST"])
def receive_proactive_message():
    """
    Orchestrator calls this to send a proactive message to Kaili.
    Payload: {"message": "text to send"}
    """
    data = request.get_json()
    if not data or "message" not in data:
        return jsonify({"error": "missing message"}), 400

    message = data["message"]

    KAILI_CHAT_ID = os.environ.get("ALLOWED_TELEGRAM_USER_ID", None)
    if KAILI_CHAT_ID is not None:
        KAILI_CHAT_ID = int(KAILI_CHAT_ID)

    if KAILI_CHAT_ID is None:
        logger.warning("Can't send proactive message — no chat ID yet. "
                       "Kaili needs to message the bot first.")
        return jsonify({"error": "no chat id, user hasn't messaged yet"}), 503

    try:
        # Use raw Telegram HTTP API — no asyncio, no event loop issues
        import requests as req
        telegram_url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"

        if len(message) <= 4096:
            resp = req.post(telegram_url, json={
                "chat_id": KAILI_CHAT_ID,
                "text": message,
            }, timeout=10)
            resp.raise_for_status()
        else:
            for i in range(0, len(message), 4096):
                resp = req.post(telegram_url, json={
                    "chat_id": KAILI_CHAT_ID,
                    "text": message[i:i+4096],
                }, timeout=10)
                resp.raise_for_status()

        logger.info(f"Proactive message sent: {message[:100]}")
        return jsonify({"status": "sent"})
    except Exception as e:
        logger.error(f"Failed to send proactive message: {e}")
        return jsonify({"error": str(e)}), 500


def run_webhook_server():
    """Run the Flask webhook server in a background thread."""
    webhook_app.run(host="127.0.0.1", port=WEBHOOK_PORT, debug=False, use_reloader=False)


# ── Main ───────────────────────────────────────────────────────────────────────


def main():
    if TELEGRAM_BOT_TOKEN == "YOUR_TOKEN_HERE":
        print("ERROR: Set TELEGRAM_BOT_TOKEN environment variable first.")
        print("Talk to @BotFather on Telegram to create a bot and get a token.")
        return

    print("Starting Sara's Telegram interface...")
    print(f"  Letta server: {LETTA_BASE_URL}")
    print(f"  Agent ID: {SARA_AGENT_ID}")
    print(f"  Neuron tools: {NEURON_TOOLS_URL}")
    print(f"  Webhook port: {WEBHOOK_PORT}")
    print(
        f"  Locked to user: {ALLOWED_USER_ID or 'anyone (set ALLOWED_TELEGRAM_USER_ID!)'}"
    )
    print()

    # Start the webhook server for proactive messages in a background thread
    webhook_thread = threading.Thread(target=run_webhook_server, daemon=True)
    webhook_thread.start()
    print(f"Proactive message webhook listening on port {WEBHOOK_PORT}")

    app = Application.builder().token(TELEGRAM_BOT_TOKEN).build()

    # Commands
    app.add_handler(CommandHandler("start", start_command))
    app.add_handler(CommandHandler("status", status_command))
    app.add_handler(CommandHandler("memory", memory_command))

    # All other text messages go to Sara
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))

    # Error handling
    app.add_error_handler(error_handler)

    print("Sara is listening on Telegram. Press Ctrl+C to stop.")
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
