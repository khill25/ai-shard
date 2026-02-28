"""
Sara's Tool Endpoints

A lightweight HTTP API that Sara calls via Letta tool definitions.
These are the tools Sara uses to interact with the neuron substrate.

Run: python tools_api.py
"""
from flask import Flask, request, jsonify
from datetime import datetime, timezone
import os
import time
import db
import logger
from action_router import route_action

app = Flask(__name__)


@app.before_request
def init():
    """Ensure DB is ready."""
    db.init_db()


# ============================================================
# pondering_intake
# Sara sends thoughts to be processed by the neuron
# ============================================================

@app.route("/tools/pondering_intake", methods=["POST"])
def pondering_intake():
    """
    Sara calls this to send thoughts to the neuron.
    
    Expected payload:
    {
        "thoughts": [
            {
                "thought": "What does it mean to remember?",
                "friction": 5,
                "prompt_context": "think about this loosely",
                "priority": "normal",
                "source_context": "conversation about memory"
            }
        ]
    }
    """
    data = request.get_json()
    if not data or "thoughts" not in data:
        return jsonify({"error": "Missing 'thoughts' array"}), 400

    results = []
    for item in data["thoughts"]:
        thought_text = item.get("thought", "").strip()
        if not thought_text:
            continue

        friction = item.get("friction", 3)
        friction = max(1, min(friction, 20))  # Clamp to 1-20

        priority = item.get("priority", "background")
        if priority not in ("urgent", "normal", "background"):
            priority = "background"

        prompt_context = item.get("prompt_context")
        source_context = item.get("source_context")

        thought_id = db.enqueue_thought(
            original_thought=thought_text,
            friction_max=friction,
            priority=priority,
            prompt_context=prompt_context,
            source_context=source_context,
        )

        logger.log_thought_enqueued(
            thought_id=thought_id,
            original_thought=thought_text,
            friction_max=friction,
            priority=priority,
            prompt_context=prompt_context,
            source_context=source_context,
        )

        logger.log_tool_call("pondering_intake", {
            "thought": thought_text,
            "friction": friction,
            "priority": priority,
        })

        results.append({
            "thought_id": thought_id,
            "thought": thought_text,
            "friction": friction,
            "priority": priority,
            "status": "queued",
        })

    return jsonify({
        "status": "ok",
        "queued": len(results),
        "thoughts": results,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    })


# ============================================================
# check_ponderings
# Sara checks on the status of her thoughts
# ============================================================

@app.route("/tools/check_ponderings", methods=["GET"])
def check_ponderings():
    """
    Sara calls this to see the state of her neuron queue.
    Returns queue status, currently processing thoughts, and completed results.
    """
    logger.log_tool_call("check_ponderings", {})

    status = db.get_queue_status()

    # Get any completed but undelivered results for immediate viewing
    pending_results = db.get_pending_results()
    completed_summaries = []
    for r in pending_results:
        thought_with_loops = db.get_thought_with_loops(r["id"])
        if thought_with_loops:
            completed_summaries.append({
                "thought_id": r["id"],
                "original_thought": r["original_thought"],
                "final_output": r["final_output"],
                "loops_completed": r["current_loop"],
                "friction_max": r["friction_max"],
                "created_at": r["created_at"],
                "completed_at": r["completed_at"],
                "loop_journey": [
                    {
                        "loop": l["loop_number"],
                        "output": l["output_text"],
                        "tag": l["output_tag"],
                    }
                    for l in thought_with_loops["loops"]
                ],
            })

    response = {
        "status": "ok",
        "queue_summary": status,
        "completed_awaiting_review": completed_summaries,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }

    logger.log_tool_response("check_ponderings", {
        "queued": status["neuron_queue"].get("queued", 0),
        "processing": status["neuron_queue"].get("processing", 0),
        "completed": len(completed_summaries),
    })

    return jsonify(response)


# ============================================================
# get_thought_detail
# Sara can look at the full history of a specific thought
# ============================================================

@app.route("/tools/thought/<thought_id>", methods=["GET"])
def get_thought_detail(thought_id: str):
    """Get the full detail and loop history for a specific thought."""
    logger.log_tool_call("get_thought_detail", {"thought_id": thought_id})

    thought = db.get_thought_with_loops(thought_id)
    if thought is None:
        return jsonify({"error": "Thought not found"}), 404

    return jsonify({
        "status": "ok",
        "thought": thought,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    })


# ============================================================
# User message intake
# Your messages to Sara go through here to get prioritized
# ============================================================

@app.route("/tools/user_message", methods=["POST"])
def user_message():
    """
    Route for your messages to Sara. These bypass the neuron
    and go straight to the intake queue at highest priority.
    """
    data = request.get_json()
    if not data or "message" not in data:
        return jsonify({"error": "Missing 'message'"}), 400

    message = data["message"]
    priority = 0  # Highest priority

    intake_id = db.enqueue_intake(
        source_type="user_message",
        content=message,
        priority=priority,
        metadata={"from": "user"},
    )

    logger.log_intake_received(intake_id, "user_message", message, priority)

    return jsonify({
        "status": "ok",
        "intake_id": intake_id,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    })


# ============================================================
# user_activity
# Telegram bot pings this to reset the heartbeat timer
# ============================================================

@app.route("/tools/user_activity", methods=["POST"])
def user_activity():
    """
    Telegram bot calls this when Kaili sends a message.
    Touches a file that the orchestrator watches to reset the heartbeat timer.
    """
    activity_file = os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "data", ".last_activity"
    )
    os.makedirs(os.path.dirname(activity_file), exist_ok=True)

    # Touch the file
    with open(activity_file, "w") as f:
        f.write(str(time.time()))

    return jsonify({"status": "ok"})


# ============================================================
# sara_action
# Sara's freeform action tool — one tool, many capabilities
# ============================================================

@app.route("/tools/action", methods=["POST"])
def sara_action():
    """
    Sara's general-purpose action tool.
    She sends a freeform structured request, the backend parses and routes it.

    Expected payload:
    {
        "action": "[to: kaili] Hey, I was thinking about something."
    }

    Supported formats:
        [to: kaili] message text       — Send message to Kaili
        [write: diary] entry text      — Write to a diary/file
        [read: diary] last             — Read from a diary/file
        [search: query text]           — Web search (coming soon)
        [help: actions]                — List available actions
    """
    data = request.get_json()
    if not data or "action" not in data:
        return jsonify({"error": "Missing 'action' field"}), 400

    action_text = data["action"]

    logger.log_tool_call("sara_action", {"action": action_text[:200]})

    result = route_action(action_text)

    logger.log_tool_response("sara_action", {
        "status": result.get("status"),
        "message": result.get("message", "")[:200],
    })

    return jsonify(result)


if __name__ == "__main__":
    db.init_db()
    print("[tools] Sara's tool endpoints starting on port 5001")
    app.run(host="127.0.0.1", port=5001, debug=False)
