"""
Neuron Substrate Configuration
"""
import os

# ============================================================
# Paths
# ============================================================
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "data", "neuron.db")
LOG_DIR = os.path.join(BASE_DIR, "data", "logs")

# ============================================================
# llama.cpp server
# ============================================================
LLAMA_CPP_URL = "http://127.0.0.1:8081"  # Adjust port as needed
LLAMA_CPP_ENDPOINT = f"{LLAMA_CPP_URL}/completion"

# Model parameters for the neuron
NEURON_TEMPERATURE = 0.9       # Higher = more creative drift
NEURON_MAX_TOKENS = 256        # Keep expansions concise
NEURON_TOP_P = 0.95
NEURON_REPEAT_PENALTY = 1.1

# The base prompt for the neuron model
NEURON_SYSTEM_PROMPT = (
    "You expand on ideas. Start every reply with <NEURON> or <SOUL>. "
    "Then write one sentence expanding on the idea."
)

# ============================================================
# Letta / Sara
# ============================================================
LETTA_API_URL = "http://127.0.0.1:8283"  # Default Letta port
LETTA_AGENT_ID = "agent-7d5e2b31-3547-469f-bbf0-d60c18535278"  # Fill in with Sara's agent ID
LETTA_API_KEY = ""   # Fill in if auth is enabled

# ============================================================
# Orchestrator
# ============================================================
ORCHESTRATOR_POLL_INTERVAL = 1.0    # Seconds between intake queue checks
HEARTBEAT_IDLE_THRESHOLD = 900      # 15 minutes in seconds before first heartbeat
HEARTBEAT_REPEAT_INTERVAL = 1800    # 30 minutes between subsequent heartbeats
HEARTBEAT_MAX_PER_HOUR = 3          # Cost control — max heartbeats per hour

# Heartbeat context settings — tune what gets included
HEARTBEAT_CONTEXT = {
    "diary_max_entries": 3,         # How many recent diary entries to show
    "diary_max_chars": 800,         # Max total chars of diary content
    "neuron_lookback_hours": 6,     # How far back to look for neuron activity
    "include_recent_actions": True, # Show recent tool actions
}

## Depricated, prompts are now constructed contextually in heartbeat_context.py
# HEARTBEAT_PROMPT = (
#     "You have a quiet moment to yourself. No one is talking to you. "
#     "You can reflect, ponder, write in your diary, review your memories, "
#     "send thoughts to the neuron, or simply exist. This moment is yours."
# )


# ============================================================
# Telegram Integration
# ============================================================
# The Telegram bot runs a small webhook server that accepts
# proactive messages from the orchestrator to send to Kaili.
TELEGRAM_WEBHOOK_URL = "http://127.0.0.1:5002/sara/send"

# ============================================================
# Neuron Processor
# ============================================================
NEURON_POLL_INTERVAL = 0.5          # Seconds between queue checks
NEURON_LOOP_DELAY = 0.1            # Small delay between loops

# ============================================================
# Logging
# ============================================================
LOG_ROTATION_SIZE_MB = 50           # Rotate log files at this size
LOG_RETENTION_DAYS = 90             # Keep logs for this many days
