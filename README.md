# Neuron Substrate

A cognitive processing system for Sara. Provides a "subconscious" layer where
thoughts are iteratively transformed through a local language model, with results
delivered back through a managed intake queue.

## Architecture

```
You (messages) ──→ tools_api ──→ Intake Queue ──→ Orchestrator ──→ Sara (Letta)
                                                        ↑
Neuron results ─────────────────→ Intake Queue ─────────┘
                                                        ↑
Heartbeat timer ────────────────→ Intake Queue ─────────┘

Sara ──→ tools_api ──→ pondering_intake ──→ Neuron Queue ──→ Neuron Processor
                                                                    │
                                                     (loops through 4B model)
                                                                    │
                                                  results ──→ Intake Queue
```

## Components

| Process | What it does |
|---------|-------------|
| `tools_api.py` | Flask server (port 5001) — Sara's tool endpoints |
| `neuron_processor.py` | Watches neuron queue, processes thoughts through llama.cpp |
| `orchestrator.py` | Watches intake queue, delivers items to Sara, manages heartbeat |

## Setup

### 1. Install dependencies
```bash
pip install -r requirements.txt
```

### 2. Set up llama.cpp server with your 4B model
```bash
# Example — adjust path to your model
./llama-server -m /path/to/your-4b-model.gguf -c 2048 --port 8081
```

### 3. Configure
Edit `config.py`:
- `LLAMA_CPP_URL` — port where llama.cpp is running
- `LETTA_API_URL` — your Letta server URL
- `LETTA_AGENT_ID` — Sara's agent ID in Letta
- `LETTA_API_KEY` — if auth is enabled

### 4. Run all three processes
In separate terminals (or use a process manager):

```bash
# Terminal 1: Sara's tool endpoints
python tools_api.py

# Terminal 2: Neuron processor
python neuron_processor.py

# Terminal 3: Orchestrator
python orchestrator.py
```

## Sara's Tools

Register these as tools in Sara's Letta agent configuration:

### pondering_intake
```
POST http://127.0.0.1:5001/tools/pondering_intake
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
```

### check_ponderings
```
GET http://127.0.0.1:5001/tools/check_ponderings
```

### thought detail
```
GET http://127.0.0.1:5001/tools/thought/<thought_id>
```

## Logging

JSON-lines logs are written to `data/logs/`:
- `neuron_YYYY-MM-DD.jsonl` — all neuron processing events
- `orchestrator_YYYY-MM-DD.jsonl` — intake delivery and heartbeat events
- `tools_YYYY-MM-DD.jsonl` — tool call records

All logs are structured for training data extraction.

## Data

SQLite database at `data/neuron.db` with full history:
- Every thought Sara sends
- Every neuron loop input/output with timing
- Every intake queue item
- Every heartbeat event

Nothing is deleted. Rows are marked with status changes so full history
is preserved for debugging and future fine-tuning.
