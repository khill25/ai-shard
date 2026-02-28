"""
Structured JSON-lines logging for the neuron substrate.
Each log event is a single JSON line with a timestamp, event type, and payload.
"""
import json
import os
from datetime import datetime, timezone
from config import LOG_DIR


def _ensure_log_dir():
    os.makedirs(LOG_DIR, exist_ok=True)


def _log_file(name: str) -> str:
    """Get log file path for today, named by category."""
    _ensure_log_dir()
    date_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    return os.path.join(LOG_DIR, f"{name}_{date_str}.jsonl")


def _write(name: str, event_type: str, payload: dict):
    """Write a single log entry."""
    entry = {
        "timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3],
        "local_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3],
        "event": event_type,
        **payload,
    }
    filepath = _log_file(name)
    with open(filepath, "a") as f:
        f.write(json.dumps(entry) + "\n")


# ============================================================
# Neuron Events
# ============================================================

def log_thought_enqueued(thought_id: str, original_thought: str, friction_max: int,
                          priority: str, prompt_context: str = None, 
                          source_context: str = None):
    _write("neuron", "thought_enqueued", {
        "thought_id": thought_id,
        "original_thought": original_thought,
        "friction_max": friction_max,
        "priority": priority,
        "prompt_context": prompt_context,
        "source_context": source_context,
    })


def log_neuron_loop(thought_id: str, loop_number: int, input_text: str,
                     output_text: str, output_tag: str = None, duration_ms: int = None):
    _write("neuron", "neuron_loop", {
        "thought_id": thought_id,
        "loop_number": loop_number,
        "input_text": input_text,
        "output_text": output_text,
        "output_tag": output_tag,
        "duration_ms": duration_ms,
    })


def log_thought_completed(thought_id: str, final_output: str, total_loops: int):
    _write("neuron", "thought_completed", {
        "thought_id": thought_id,
        "final_output": final_output,
        "total_loops": total_loops,
    })


def log_thought_failed(thought_id: str, error: str):
    _write("neuron", "thought_failed", {
        "thought_id": thought_id,
        "error": error,
    })


# ============================================================
# Orchestrator Events
# ============================================================

def log_intake_received(item_id: str, source_type: str, content: str, priority: int):
    _write("orchestrator", "intake_received", {
        "item_id": item_id,
        "source_type": source_type,
        "content": content[:500],  # Truncate for logging, full content in DB
        "priority": priority,
    })


def log_intake_delivered(item_id: str, source_type: str):
    _write("orchestrator", "intake_delivered", {
        "item_id": item_id,
        "source_type": source_type,
    })


def log_heartbeat(idle_seconds: int, heartbeat_id: str):
    _write("orchestrator", "heartbeat", {
        "idle_seconds": idle_seconds,
        "heartbeat_id": heartbeat_id,
    })


def log_sara_response(context: str, response_summary: str):
    """Log Sara's response to an intake delivery (truncated for size)."""
    _write("orchestrator", "sara_response", {
        "context": context[:200],
        "response_summary": response_summary[:500],
    })


# ============================================================
# Tool Call Events (from Sara)
# ============================================================

def log_tool_call(tool_name: str, parameters: dict):
    _write("tools", "tool_call", {
        "tool_name": tool_name,
        "parameters": parameters,
    })


def log_tool_response(tool_name: str, response: dict):
    _write("tools", "tool_response", {
        "tool_name": tool_name,
        "response": response,
    })
