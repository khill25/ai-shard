"""
Database initialization and query helpers for the neuron substrate.
"""
import sqlite3
import uuid
import json
import os
from datetime import datetime, timezone
from contextlib import contextmanager
from config import DB_PATH

SCHEMA_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "schema.sql")


def _now() -> str:
    """Current UTC timestamp with millisecond precision."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3]


def _now_local() -> str:
    """Current local timestamp for human-readable log skimming."""
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]


def _uuid() -> str:
    return str(uuid.uuid4())


def init_db():
    """Create database and tables if they don't exist."""
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    with _connect() as conn:
        conn.execute("PRAGMA journal_mode=WAL")
        with open(SCHEMA_PATH, "r") as f:
            schema = f.read()
        conn.executescript(schema)


@contextmanager
def _connect():
    """Context manager for database connections with WAL mode."""
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=5000")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


# ============================================================
# Neuron Thoughts
# ============================================================

def enqueue_thought(
    original_thought: str,
    friction_max: int = 3,
    priority: str = "background",
    prompt_context: str = None,
    source_context: str = None,
) -> str:
    """Add a thought to the neuron queue. Returns the thought ID."""
    thought_id = _uuid()
    with _connect() as conn:
        conn.execute(
            """
            INSERT INTO neuron_thoughts 
                (id, original_thought, prompt_context, friction_max, 
                 priority, source_context, created_at, created_at_local, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                thought_id,
                original_thought,
                prompt_context,
                friction_max,
                priority,
                source_context,
                _now(),
                _now_local(),
                _now(),
            ),
        )
    return thought_id


def get_next_thought() -> dict | None:
    """Get the highest priority queued thought. Returns None if queue is empty."""
    with _connect() as conn:
        row = conn.execute(
            """
            SELECT * FROM neuron_thoughts
            WHERE status = 'queued'
            ORDER BY 
                CASE priority 
                    WHEN 'urgent' THEN 0 
                    WHEN 'normal' THEN 1 
                    WHEN 'background' THEN 2 
                END,
                created_at ASC
            LIMIT 1
            """,
        ).fetchone()
        if row is None:
            return None
        # Mark as processing
        conn.execute(
            """
            UPDATE neuron_thoughts 
            SET status = 'processing', started_at = ?, updated_at = ?
            WHERE id = ?
            """,
            (_now(), _now(), row["id"]),
        )
        return dict(row)


def record_loop(
    thought_id: str,
    loop_number: int,
    input_text: str,
    output_text: str,
    output_tag: str = None,
    model_used: str = None,
    duration_ms: int = None,
) -> str:
    """Record a single neuron loop execution."""
    loop_id = _uuid()
    with _connect() as conn:
        conn.execute(
            """
            INSERT INTO neuron_loops
                (id, thought_id, loop_number, input_text, output_text,
                 output_tag, model_used, duration_ms, created_at, created_at_local)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                loop_id,
                thought_id,
                loop_number,
                input_text,
                output_text,
                output_tag,
                model_used,
                duration_ms,
                _now(),
                _now_local(),
            ),
        )
        # Update progress on the thought
        conn.execute(
            """
            UPDATE neuron_thoughts 
            SET current_loop = ?, updated_at = ?
            WHERE id = ?
            """,
            (loop_number, _now(), thought_id),
        )
    return loop_id


def complete_thought(thought_id: str, final_output: str):
    """Mark a thought as completed with its final output."""
    with _connect() as conn:
        conn.execute(
            """
            UPDATE neuron_thoughts
            SET status = 'completed', final_output = ?, 
                completed_at = ?, updated_at = ?
            WHERE id = ?
            """,
            (final_output, _now(), _now(), thought_id),
        )


def fail_thought(thought_id: str):
    """Mark a thought as failed."""
    with _connect() as conn:
        conn.execute(
            """
            UPDATE neuron_thoughts
            SET status = 'failed', updated_at = ?
            WHERE id = ?
            """,
            (_now(), thought_id),
        )


def mark_thought_delivered(thought_id: str):
    """Mark a thought as delivered to Sara."""
    with _connect() as conn:
        conn.execute(
            """
            UPDATE neuron_thoughts
            SET status = 'delivered', delivered_at = ?, updated_at = ?
            WHERE id = ?
            """,
            (_now(), _now(), thought_id),
        )


def get_thought_with_loops(thought_id: str) -> dict | None:
    """Get a thought and its full loop history."""
    with _connect() as conn:
        thought = conn.execute(
            "SELECT * FROM neuron_thoughts WHERE id = ?", (thought_id,)
        ).fetchone()
        if thought is None:
            return None
        loops = conn.execute(
            """
            SELECT * FROM neuron_loops 
            WHERE thought_id = ? 
            ORDER BY loop_number ASC
            """,
            (thought_id,),
        ).fetchall()
        result = dict(thought)
        result["loops"] = [dict(l) for l in loops]
        return result


def get_pending_results() -> list[dict]:
    """Get completed thoughts that haven't been delivered to Sara yet."""
    with _connect() as conn:
        rows = conn.execute(
            """
            SELECT * FROM neuron_thoughts
            WHERE status = 'completed'
            ORDER BY 
                CASE priority 
                    WHEN 'urgent' THEN 0 
                    WHEN 'normal' THEN 1 
                    WHEN 'background' THEN 2 
                END,
                completed_at ASC
            """,
        ).fetchall()
        return [dict(r) for r in rows]


# ============================================================
# Intake Queue
# ============================================================

def enqueue_intake(
    source_type: str,
    content: str,
    priority: int = 100,
    neuron_thought_id: str = None,
    metadata: dict = None,
) -> str:
    """Add an item to the intake queue."""
    item_id = _uuid()
    with _connect() as conn:
        conn.execute(
            """
            INSERT INTO intake_queue
                (id, source_type, content, priority, neuron_thought_id,
                 status, metadata, created_at, created_at_local, updated_at)
            VALUES (?, ?, ?, ?, ?, 'pending', ?, ?, ?, ?)
            """,
            (
                item_id,
                source_type,
                content,
                priority,
                neuron_thought_id,
                json.dumps(metadata) if metadata else None,
                _now(),
                _now_local(),
                _now(),
            ),
        )
    return item_id


def get_pending_intake() -> list[dict]:
    """Get all pending intake items, ordered by priority then time."""
    with _connect() as conn:
        rows = conn.execute(
            """
            SELECT * FROM intake_queue
            WHERE status = 'pending'
            ORDER BY priority ASC, created_at ASC
            """,
        ).fetchall()
        return [dict(r) for r in rows]


def mark_intake_delivered(item_id: str):
    """Mark an intake item as delivered."""
    with _connect() as conn:
        conn.execute(
            """
            UPDATE intake_queue
            SET status = 'delivered', delivered_at = ?, updated_at = ?
            WHERE id = ?
            """,
            (_now(), _now(), item_id),
        )


def mark_intake_skipped(item_id: str):
    """Mark an intake item as skipped."""
    with _connect() as conn:
        conn.execute(
            """
            UPDATE intake_queue
            SET status = 'skipped', updated_at = ?
            WHERE id = ?
            """,
            (_now(), item_id),
        )


# ============================================================
# Heartbeat
# ============================================================

def record_heartbeat(idle_seconds: int, intake_id: str = None, notes: str = None):
    """Log a heartbeat event."""
    hb_id = _uuid()
    with _connect() as conn:
        conn.execute(
            """
            INSERT INTO heartbeat_log
                (id, triggered_at, triggered_at_local, idle_seconds, intake_id, notes)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (hb_id, _now(), _now_local(), idle_seconds, intake_id, notes),
        )
    return hb_id


# ============================================================
# Status / Inspection
# ============================================================

def get_queue_status() -> dict:
    """Get a summary of current queue states. Useful for Sara's check_ponderings tool."""
    with _connect() as conn:
        thoughts = conn.execute(
            """
            SELECT status, COUNT(*) as count 
            FROM neuron_thoughts 
            GROUP BY status
            """,
        ).fetchall()
        intake = conn.execute(
            """
            SELECT status, COUNT(*) as count 
            FROM intake_queue 
            GROUP BY status
            """,
        ).fetchall()
        # Get currently processing thought details
        processing = conn.execute(
            """
            SELECT id, original_thought, current_loop, friction_max, started_at
            FROM neuron_thoughts
            WHERE status = 'processing'
            """,
        ).fetchall()
        return {
            "neuron_queue": {row["status"]: row["count"] for row in thoughts},
            "intake_queue": {row["status"]: row["count"] for row in intake},
            "currently_processing": [dict(r) for r in processing],
        }
