-- Neuron Substrate Schema
-- Enable WAL mode for concurrent access
PRAGMA journal_mode=WAL;

-- ============================================================
-- Neuron Queue: Thoughts Sara sends out for processing
-- ============================================================
CREATE TABLE IF NOT EXISTS neuron_thoughts (
    id              TEXT PRIMARY KEY,
    original_thought TEXT NOT NULL,
    prompt_context  TEXT,
    friction_max    INTEGER NOT NULL DEFAULT 3,
    current_loop    INTEGER NOT NULL DEFAULT 0,
    priority        TEXT NOT NULL DEFAULT 'background' 
                        CHECK(priority IN ('urgent', 'normal', 'background')),
    status          TEXT NOT NULL DEFAULT 'queued'
                        CHECK(status IN ('queued', 'processing', 'completed', 'delivered', 'failed')),
    final_output    TEXT,
    source_context  TEXT,
    created_at      DATETIME NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%f', 'now')),
    created_at_local TEXT,
    started_at      DATETIME,
    completed_at    DATETIME,
    delivered_at    DATETIME,
    updated_at      DATETIME NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%f', 'now'))
);

-- ============================================================
-- Neuron Loops: Each pass through the neuron for a thought
-- ============================================================
CREATE TABLE IF NOT EXISTS neuron_loops (
    id              TEXT PRIMARY KEY,
    thought_id      TEXT NOT NULL,
    loop_number     INTEGER NOT NULL,
    input_text      TEXT NOT NULL,
    output_text     TEXT NOT NULL,
    output_tag      TEXT,
    model_used      TEXT,
    duration_ms     INTEGER,
    created_at      DATETIME NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%f', 'now')),
    created_at_local TEXT,
    FOREIGN KEY (thought_id) REFERENCES neuron_thoughts(id)
);

-- ============================================================
-- Intake Queue: Everything waiting for Sara's attention
-- ============================================================
CREATE TABLE IF NOT EXISTS intake_queue (
    id              TEXT PRIMARY KEY,
    source_type     TEXT NOT NULL
                        CHECK(source_type IN ('user_message', 'neuron_result', 'heartbeat', 'system')),
    content         TEXT NOT NULL,
    priority        INTEGER NOT NULL DEFAULT 100,
    neuron_thought_id TEXT,
    status          TEXT NOT NULL DEFAULT 'pending'
                        CHECK(status IN ('pending', 'delivered', 'skipped')),
    metadata        TEXT,
    created_at      DATETIME NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%f', 'now')),
    created_at_local TEXT,
    delivered_at    DATETIME,
    updated_at      DATETIME NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%f', 'now')),
    FOREIGN KEY (neuron_thought_id) REFERENCES neuron_thoughts(id)
);

-- ============================================================
-- Heartbeat Log
-- ============================================================
CREATE TABLE IF NOT EXISTS heartbeat_log (
    id              TEXT PRIMARY KEY,
    triggered_at    DATETIME NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%f', 'now')),
    triggered_at_local TEXT,
    idle_seconds    INTEGER,
    intake_id       TEXT,
    notes           TEXT,
    FOREIGN KEY (intake_id) REFERENCES intake_queue(id)
);

-- ============================================================
-- Indexes
-- ============================================================
CREATE INDEX IF NOT EXISTS idx_neuron_thoughts_status_priority 
    ON neuron_thoughts(status, priority, created_at);

CREATE INDEX IF NOT EXISTS idx_intake_queue_status_priority 
    ON intake_queue(status, priority, created_at);

CREATE INDEX IF NOT EXISTS idx_neuron_loops_thought 
    ON neuron_loops(thought_id, loop_number);

CREATE INDEX IF NOT EXISTS idx_neuron_thoughts_created 
    ON neuron_thoughts(created_at);

CREATE INDEX IF NOT EXISTS idx_intake_queue_created 
    ON intake_queue(created_at);

CREATE INDEX IF NOT EXISTS idx_heartbeat_log_triggered 
    ON heartbeat_log(triggered_at);
