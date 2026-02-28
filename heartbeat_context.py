"""
Heartbeat Context Builder

Gathers Sara's recent activity from the database and diary files
to build contextual heartbeat prompts. Instead of generic "this time
is yours" messages, heartbeats reflect back what Sara has been doing
and thinking about, giving her threads to pick up.

The goal is not to tell Sara what to do — it's to show her what
she's been working on and let her decide what matters.
"""

import os
import glob
from datetime import datetime, timezone, timedelta
import db


# ============================================================
# Data gatherers
# ============================================================

def get_recent_diary_entries(max_entries: int = 3, max_chars: int = 800) -> list[dict]:
    """
    Read recent diary entries from the writings directory.
    Returns list of {target, timestamp, content} dicts.
    """
    base_dir = os.path.dirname(os.path.abspath(__file__))
    writings_dir = os.path.join(base_dir, "data", "writings")

    if not os.path.exists(writings_dir):
        return []

    entries = []
    for filepath in glob.glob(os.path.join(writings_dir, "*.md")):
        target = os.path.basename(filepath).replace(".md", "")
        try:
            with open(filepath, "r", encoding="utf-8") as f:
                text = f.read()

            # Split on entry separators
            raw_entries = text.split("\n---\n")
            raw_entries = [e.strip() for e in raw_entries if e.strip()]

            for entry_text in raw_entries[-max_entries:]:
                # Try to extract timestamp from the bold line
                timestamp = None
                lines = entry_text.split("\n")
                for line in lines:
                    if line.startswith("**") and "UTC" in line:
                        timestamp = line.strip("* \n")
                        break

                content = entry_text
                # Truncate long entries
                if len(content) > max_chars // max_entries:
                    content = content[:max_chars // max_entries] + "..."

                entries.append({
                    "target": target,
                    "timestamp": timestamp,
                    "content": content,
                })
        except Exception:
            continue

    # Sort by timestamp if available, most recent first
    entries.sort(key=lambda e: e.get("timestamp", ""), reverse=True)
    return entries[:max_entries]


def get_recent_neuron_activity(hours: int = 6, max_items: int = 5) -> dict:
    """
    Get a summary of recent neuron activity.
    Returns {completed: [...], pending: int, processing: int}
    """
    cutoff = (datetime.now(timezone.utc) - timedelta(hours=hours)).strftime(
        "%Y-%m-%dT%H:%M:%S"
    )

    with db._connect() as conn:
        # Recent completed thoughts
        completed = conn.execute(
            """
            SELECT original_thought, final_output, friction_max, 
                   current_loop, completed_at, priority
            FROM neuron_thoughts
            WHERE status IN ('completed', 'delivered') 
              AND completed_at > ?
            ORDER BY completed_at DESC
            LIMIT ?
            """,
            (cutoff, max_items),
        ).fetchall()

        # Current queue state
        pending = conn.execute(
            "SELECT COUNT(*) as n FROM neuron_thoughts WHERE status = 'queued'"
        ).fetchone()["n"]

        processing = conn.execute(
            "SELECT COUNT(*) as n FROM neuron_thoughts WHERE status = 'processing'"
        ).fetchone()["n"]

    return {
        "completed": [dict(r) for r in completed],
        "pending": pending,
        "processing": processing,
    }


def get_recent_intake_summary(hours: int = 6) -> dict:
    """
    Get a summary of what's been delivered to Sara recently.
    Returns counts by source type.
    """
    cutoff = (datetime.now(timezone.utc) - timedelta(hours=hours)).strftime(
        "%Y-%m-%dT%H:%M:%S"
    )

    with db._connect() as conn:
        rows = conn.execute(
            """
            SELECT source_type, COUNT(*) as count
            FROM intake_queue
            WHERE delivered_at > ?
            GROUP BY source_type
            """,
            (cutoff,),
        ).fetchall()

    return {row["source_type"]: row["count"] for row in rows}


def get_recent_tool_actions(max_items: int = 5) -> list[str]:
    """
    Read recent tool actions from the jsonl log.
    Returns list of action descriptions.
    """
    base_dir = os.path.dirname(os.path.abspath(__file__))
    log_dir = os.path.join(base_dir, "data", "logs")

    # Find today's tools log
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    log_path = os.path.join(log_dir, f"tools_{today}.jsonl")

    if not os.path.exists(log_path):
        return []

    import json
    actions = []
    try:
        with open(log_path, "r") as f:
            lines = f.readlines()

        for line in reversed(lines[-50:]):  # Check last 50 entries
            try:
                entry = json.loads(line.strip())
                if entry.get("event") == "tool_call":
                    tool = entry.get("tool", "unknown")
                    data = entry.get("data", {})

                    if tool == "sara_action":
                        action_text = data.get("action", "")[:100]
                        actions.append(f"action: {action_text}")
                    elif tool == "pondering_intake":
                        thought = data.get("thought", "")[:80]
                        actions.append(f"pondered: {thought}")
                    elif tool == "action_search":
                        query = data.get("query", "")
                        actions.append(f"searched: {query}")
                    elif tool == "action_write":
                        target = data.get("target", "unknown")
                        actions.append(f"wrote to: {target}")

                    if len(actions) >= max_items:
                        break
            except (json.JSONDecodeError, KeyError):
                continue
    except Exception:
        pass

    actions.reverse()  # Chronological order
    return actions


# ============================================================
# Heartbeat prompt builder
# ============================================================

def build_heartbeat_context(idle_seconds: int, config: dict = None) -> str:
    """
    Build a contextual heartbeat prompt based on Sara's recent activity.

    Args:
        idle_seconds: How long since last activity
        config: Optional config overrides for tuning

    Returns:
        A heartbeat prompt string with relevant context.
    """
    config = config or {}
    diary_max = config.get("diary_max_entries", 3)
    diary_max_chars = config.get("diary_max_chars", 800)
    neuron_hours = config.get("neuron_lookback_hours", 6)
    include_actions = config.get("include_recent_actions", True)

    now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    idle_minutes = idle_seconds // 60

    sections = []

    # Header
    sections.append(f"[Heartbeat - {now_str}]")
    sections.append(f"Time since last activity: {idle_minutes} minutes")

    # Recent diary entries
    diary = get_recent_diary_entries(max_entries=diary_max, max_chars=diary_max_chars)
    if diary:
        sections.append("")
        sections.append("From your recent diary:")
        for entry in diary:
            source = entry["target"]
            ts = entry.get("timestamp", "")
            content = entry["content"]
            # Strip the timestamp line from content since we show it separately
            lines = content.split("\n")
            lines = [l for l in lines if not (l.startswith("**") and "UTC" in l)]
            clean = "\n".join(lines).strip()
            if clean:
                if ts:
                    sections.append(f"  [{source} - {ts}] {clean[:200]}")
                else:
                    sections.append(f"  [{source}] {clean[:200]}")

    # Recent neuron activity
    neuron = get_recent_neuron_activity(hours=neuron_hours)
    if neuron["completed"]:
        sections.append("")
        sections.append("Recent neuron results:")
        for thought in neuron["completed"][:3]:
            orig = thought["original_thought"][:80]
            final = (thought.get("final_output") or "")[:100]
            sections.append(f"  Thought: \"{orig}\"")
            if final:
                sections.append(f"  Result: \"{final}\"")

    if neuron["pending"] > 0 or neuron["processing"] > 0:
        parts = []
        if neuron["pending"]:
            parts.append(f"{neuron['pending']} queued")
        if neuron["processing"]:
            parts.append(f"{neuron['processing']} processing")
        sections.append(f"  Neuron queue: {', '.join(parts)}")

    # Recent tool actions
    if include_actions:
        actions = get_recent_tool_actions()
        if actions:
            sections.append("")
            sections.append("Your recent actions:")
            for action in actions:
                sections.append(f"  - {action}")

    # The prompt — not prescriptive, just offering
    sections.append("")
    sections.append(
        "This time is yours. You can review what you've written, continue researching, "
        "send thoughts to the neuron, write in your diary, reach out to Kaili, "
        "or decide that something from your diary is worth archiving to long-term memory. "
        "Or just exist. No obligation."
    )

    return "\n".join(sections)