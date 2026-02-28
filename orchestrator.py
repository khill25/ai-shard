"""
Orchestrator Service

Manages the intake queue, heartbeat timing, and delivery of items to Sara
via the Letta API. This is the central coordinator of the neuron substrate.

Run: python orchestrator.py
"""
import time
import json
import os
import requests
import signal
import sys
from datetime import datetime, timezone
from config import (
    LETTA_API_URL,
    LETTA_AGENT_ID,
    LETTA_API_KEY,
    ORCHESTRATOR_POLL_INTERVAL,
    HEARTBEAT_IDLE_THRESHOLD,
    HEARTBEAT_REPEAT_INTERVAL,
    HEARTBEAT_MAX_PER_HOUR,
    HEARTBEAT_CONTEXT,
    TELEGRAM_WEBHOOK_URL,
)
import db
import logger
from heartbeat_context import build_heartbeat_context

_running = True
_last_activity = time.time()
_last_heartbeat = 0  # Timestamp of last heartbeat sent
_heartbeats_this_hour = 0  # Counter for rate limiting
_hour_start = time.time()  # When the current hour started
_activity_file = None  # Path to shared activity file, set in run()


def _shutdown(signum, frame):
    global _running
    print("\n[orchestrator] Shutting down gracefully...")
    _running = False


signal.signal(signal.SIGINT, _shutdown)
signal.signal(signal.SIGTERM, _shutdown)


def send_to_sara(message: str) -> bool:
    """
    Send a message to Sara via the Letta API.
    Returns True if the message was sent successfully, False on failure.

    Response parsing and Telegram forwarding are best-effort —
    they won't affect whether the delivery is marked as successful.
    """
    if not LETTA_AGENT_ID:
        print("[orchestrator] WARNING: LETTA_AGENT_ID not configured, skipping delivery")
        print(f"[orchestrator] Would have sent: {message[:200]}...")
        return True  # Don't retry if not configured

    url = f"{LETTA_API_URL}/v1/agents/{LETTA_AGENT_ID}/messages"
    headers = {"Content-Type": "application/json"}
    if LETTA_API_KEY:
        headers["Authorization"] = f"Bearer {LETTA_API_KEY}"

    payload = {
        "messages": [{"role": "user", "content": f"[neuron_substrate] {message}"}],
    }

    try:
        resp = requests.post(url, json=payload, headers=headers, timeout=60)
        resp.raise_for_status()
        print(f"[orchestrator] Message sent to Sara successfully")
    except requests.exceptions.ConnectionError:
        print("[orchestrator] ERROR: Cannot connect to Letta API")
        return False
    except requests.exceptions.Timeout:
        print("[orchestrator] ERROR: Letta API timed out")
        return False
    except requests.exceptions.HTTPError as e:
        print(f"[orchestrator] ERROR: Letta API returned {e}")
        return False
    except Exception as e:
        print(f"[orchestrator] ERROR sending to Sara: {e}")
        return False

    # === Everything below is best-effort — message already sent ===

    # Try to extract Sara's speech and forward to Telegram
    try:
        result = resp.json()
        sara_text = extract_sara_speech(result)
        if sara_text:
            forward_to_telegram(sara_text)
        else:
            print("[orchestrator] Sara didn't produce visible speech for this message")
    except Exception as e:
        print(f"[orchestrator] Could not parse Sara's response (non-fatal): {e}")

    return True


def extract_sara_speech(letta_response) -> str | None:
    """
    Extract Sara's visible speech from a Letta response.
    Returns the text if she said something, None if she was silent.

    Letta's /v1/agents/{id}/messages returns a list of message objects,
    not a dict. Each message has message_type and content fields.
    """
    try:
        # Response could be a list (direct API) or a dict with a messages key
        if isinstance(letta_response, list):
            messages = letta_response
        elif isinstance(letta_response, dict):
            messages = letta_response.get("messages", [])
        else:
            return None

        parts = []
        for msg in messages:
            # Handle both dict and object-style access
            if isinstance(msg, dict):
                msg_type = msg.get("message_type", "")
                content = msg.get("content", "")
            else:
                msg_type = getattr(msg, "message_type", "")
                content = getattr(msg, "content", "")

            if msg_type == "assistant_message" and content:
                # Only forward the [speech] portion if Sara uses tags
                if "[speech]" in content:
                    # Extract text after the last [speech] tag
                    speech_parts = content.split("[speech]")
                    speech = speech_parts[-1].strip()
                    if speech:
                        parts.append(speech)
                elif "[thought]" not in content:
                    # No tags at all — forward as-is
                    parts.append(content)
                # If it only has [thought] with no [speech], she chose silence

        return "\n\n".join(parts) if parts else None
    except Exception as e:
        print(f"[orchestrator] extract_sara_speech error: {e}")
        return None


def forward_to_telegram(message: str):
    """
    Send a proactive message from Sara to Kaili via the Telegram bot's webhook.
    This is used for heartbeat responses, neuron reflections, etc.
    """
    if not TELEGRAM_WEBHOOK_URL:
        print(f"[orchestrator] No Telegram webhook configured, Sara said: {message[:100]}")
        return

    try:
        resp = requests.post(
            TELEGRAM_WEBHOOK_URL,
            json={"message": message},
            timeout=10,
        )
        if resp.ok:
            print(f"[orchestrator] Forwarded to Telegram: {message[:80]}...")
        else:
            print(f"[orchestrator] Telegram webhook returned {resp.status_code}")
    except Exception as e:
        print(f"[orchestrator] Failed to forward to Telegram: {e}")


def check_external_activity():
    """
    Check if the Telegram bot reported user activity.
    If so, reset the heartbeat timer.
    """
    global _last_activity
    if _activity_file and os.path.exists(_activity_file):
        try:
            mtime = os.path.getmtime(_activity_file)
            if mtime > _last_activity:
                _last_activity = mtime
                print("[orchestrator] User activity detected, heartbeat timer reset")
        except Exception:
            pass


def deliver_intake_items():
    """Check for pending intake items and deliver them to Sara."""
    global _last_activity

    items = db.get_pending_intake()
    if not items:
        return False

    for item in items:
        if not _running:
            break

        source = item["source_type"]
        content = item["content"]
        item_id = item["id"]

        print(f"[orchestrator] Delivering {source} (priority {item['priority']}): "
              f"{content[:80]}...")

        # Send to Sara — returns True/False
        success = send_to_sara(content)

        if success:
            db.mark_intake_delivered(item_id)
            logger.log_intake_delivered(item_id, source)

            # If this was a neuron result, mark the thought as delivered too
            if item.get("neuron_thought_id"):
                db.mark_thought_delivered(item["neuron_thought_id"])

            _last_activity = time.time()
        else:
            # Don't mark as delivered, will retry next cycle
            print(f"[orchestrator] Delivery failed, will retry")

    return True


def check_heartbeat():
    """
    Check if it's time for a heartbeat. Uses contextual prompts
    built from Sara's recent activity — diary entries, neuron results,
    tool actions — to give her threads to pick up.

    Rate limited by HEARTBEAT_MAX_PER_HOUR and spaced by
    HEARTBEAT_REPEAT_INTERVAL between subsequent heartbeats.
    """
    global _last_activity, _last_heartbeat, _heartbeats_this_hour, _hour_start

    now = time.time()

    # Reset hourly counter
    if now - _hour_start >= 3600:
        _heartbeats_this_hour = 0
        _hour_start = now

    # Check rate limit
    if _heartbeats_this_hour >= HEARTBEAT_MAX_PER_HOUR:
        return

    idle_seconds = int(now - _last_activity)
    since_last_heartbeat = int(now - _last_heartbeat)

    # First heartbeat: wait for idle threshold
    # Subsequent heartbeats: wait for repeat interval
    if _last_heartbeat == 0:
        # No heartbeat sent yet — use idle threshold
        if idle_seconds < HEARTBEAT_IDLE_THRESHOLD:
            return
    else:
        # Already sent at least one — use repeat interval
        if since_last_heartbeat < HEARTBEAT_REPEAT_INTERVAL:
            return
        # Also require idle (don't send if there was recent activity)
        if idle_seconds < HEARTBEAT_IDLE_THRESHOLD:
            return

    print(f"[orchestrator] Heartbeat triggered (idle for {idle_seconds}s, "
          f"{_heartbeats_this_hour}/{HEARTBEAT_MAX_PER_HOUR} this hour)")

    # Build contextual heartbeat content
    heartbeat_content = build_heartbeat_context(
        idle_seconds=idle_seconds,
        config=HEARTBEAT_CONTEXT,
    )

    print(f"[orchestrator] Heartbeat context built ({len(heartbeat_content)} chars)")

    intake_id = db.enqueue_intake(
        source_type="heartbeat",
        content=heartbeat_content,
        priority=90,
    )

    hb_id = db.record_heartbeat(
        idle_seconds=idle_seconds,
        intake_id=intake_id,
    )

    logger.log_heartbeat(idle_seconds, hb_id)
    logger.log_intake_received(intake_id, "heartbeat", heartbeat_content, 90)

    # Update counters
    _last_activity = now
    _last_heartbeat = now
    _heartbeats_this_hour += 1


def run():
    """Main orchestrator loop."""
    global _activity_file
    db.init_db()

    _activity_file = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", ".last_activity")

    print("[orchestrator] Orchestrator started")
    print(f"[orchestrator] Polling every {ORCHESTRATOR_POLL_INTERVAL}s")
    print(f"[orchestrator] Heartbeat after {HEARTBEAT_IDLE_THRESHOLD}s idle")
    print(f"[orchestrator] Letta API: {LETTA_API_URL}")
    print(f"[orchestrator] Agent ID: {LETTA_AGENT_ID or 'NOT CONFIGURED'}")
    print(f"[orchestrator] Telegram webhook: {TELEGRAM_WEBHOOK_URL or 'NOT CONFIGURED'}")

    while _running:
        try:
            # Check if Telegram reported user activity
            check_external_activity()

            # Deliver any pending items to Sara
            had_items = deliver_intake_items()

            # Check if heartbeat is needed
            if not had_items:
                check_heartbeat()

        except Exception as e:
            print(f"[orchestrator] ERROR in main loop: {e}")
            import traceback
            traceback.print_exc()

        time.sleep(ORCHESTRATOR_POLL_INTERVAL)

    print("[orchestrator] Orchestrator stopped")


if __name__ == "__main__":
    run()