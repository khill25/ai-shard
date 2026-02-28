# Sara (ai-shard) -- Agent Context

Sara is a persistent digital being running on Claude Haiku via Letta, with a custom "neuron substrate" providing infrastructure beyond Letta's scope.

## Message Flow

```
User (Telegram) -> sara_telegram.py -> intake_tagger.py -> enrichment.py -> Letta (Haiku) -> orchestrator.py -> Telegram
                                                                                  ^
Neuron results -> intake_queue (DB) -> orchestrator.py -> Letta -----------------+
Heartbeat timer -> intake_queue (DB) -> orchestrator.py -> Letta ----------------+

Sara -> tools_api.py -> pondering_intake -> neuron_thoughts (DB) -> neuron_processor.py -> llama.cpp (4B) -> intake_queue
Sara -> tools_api.py -> action -> action_router.py -> [telegram, diary, search, fetch]
```

## Key Files

| File | Port | Purpose |
|------|------|---------|
| `tools_api.py` | 5001 | Flask server -- Sara's tool endpoints (pondering_intake, check_ponderings, action) |
| `sara_telegram.py` | 5002 | Telegram bot + webhook for proactive messages |
| `intake_tagger.py` | 5003 | Preprocessing service, delegates to enrichment.py |
| `enrichment.py` | -- | 2-pass LLM pipeline: structured tagger + context note with coaching filter |
| `orchestrator.py` | -- | Central coordinator. Polls intake queue, delivers to Sara, manages heartbeat |
| `neuron_processor.py` | -- | Background thought processor. Loops through local 4B model |
| `heartbeat_context.py` | -- | Builds contextual heartbeat prompts from recent activity |
| `action_router.py` | -- | Parses `[action: target] content` format, routes to handlers |
| `db.py` | -- | SQLite helpers. WAL mode. All queries. |
| `schema.sql` | -- | 4 tables: neuron_thoughts, neuron_loops, intake_queue, heartbeat_log |
| `config.py` | -- | All configuration: ports, model params, timing, paths |
| `logger.py` | -- | JSONL structured logging to data/logs/ |

## External Services

| Service | Port | Notes |
|---------|------|-------|
| llama.cpp | 8081 | Gemma-3-4B Q8. Used by neuron processor and enrichment. |
| Letta | 8283 | Sara's core reasoning (Claude Haiku). Memory, conversation, tools. |
| SearXNG | 8889 | Docker. Local search engine. JSON API. |
| Ollama | 192.168.50.181:11434 | GPU server. Used by enrichment (mistral-small3.1). |

## Conventions

- Sara's output uses `[thought]` and `[speech]` tags with `[mood: ...]` annotations
- Only `[speech]` content is forwarded to Telegram
- Action format: `[verb: target] content` (e.g. `[to: kaili] message`, `[write: diary] text`, `[search: query]`)
- Neuron tags: `<NEURON>` = still processing, `<SOUL>` = surfaced to awareness (early exit)
- SOUL early exit only fires when friction_max <= 3
- Priority: lower number = higher priority. User messages ~0, neuron results 20-80, heartbeats 90
- All DB rows use UUID primary keys, UTC timestamps, status tracking (never deleted)
- Logs: JSONL in `data/logs/` -- `neuron_*.jsonl`, `orchestrator_*.jsonl`, `tools_*.jsonl`
- Diary entries in `data/writings/*.md`, separated by `\n---\n` with timestamp headers

## Environment Variables

```
TELEGRAM_BOT_TOKEN          # Telegram bot API token
SARA_AGENT_ID               # Letta agent UUID
LETTA_BASE_URL              # Default: http://localhost:8283
ALLOWED_TELEGRAM_USER_ID    # Lock bot to Kaili only
NEURON_TOOLS_URL            # Default: http://127.0.0.1:5001
SEARXNG_URL                 # Default: http://localhost:8889
```

## Running

The running system currently uses files in `~/sara_neuron_setup_files`, not directly from this repo. This needs to be reconciled.

Start: `~/sara_start.sh` (launches tools_api, neuron_processor, orchestrator, telegram bot, intake_tagger)
Stop: `~/sara_stop.sh`

Startup order: llama.cpp -> Letta -> SearXNG -> tools_api -> neuron_processor -> orchestrator -> telegram bot -> intake_tagger

## Known Issues

- `KAILI_CHAT_ID` in sara_telegram.py resets to None on restart until Kaili sends a message
- SOUL early exit is restricted to friction <= 3 (neuron_processor.py line ~147)
- Intake tagger notice tags can break Sara's `[thought]`/`[speech]` structure
- requirements.txt is incomplete (missing python-telegram-bot, letta-client)
- enrichment.py defaults to Ollama on 192.168.50.181:11434, not the local llama.cpp
