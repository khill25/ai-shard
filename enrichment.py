"""
Sara Enrichment Layer
======================
Pre-cognitive enrichment pipeline. Runs BEFORE Sara's cognitive loop.

  Message → Tagger (structured JSON) → Lookups (memory → web) → Context Note (natural language) → Package

Two modes:
  1. Import as module:  from enrichment import Enrichment; e = Enrichment(); result = e.run(message)
  2. Run standalone:    python enrichment.py --demo

All calls are logged to JSONL for auditing and dataset creation.


## Integration Mode ##
from enrichment import Enrichment

enricher = Enrichment(
    memory_lookup_fn=your_chromadb_lookup,  # plug in real memory
    web_search_fn=your_search_function,     # plug in real search
)

result = enricher.run("What do you know about Star Trek?")
# result.context_package  → the string Sara's cognitive loop receives
# result.tags             → structured tagger output
# result.enrichments      → what was found and where
# result.context_note_raw → before coaching filter
# result.context_note_filtered → after coaching filter

"""

import json
import os
import re
import sys
import requests
from datetime import datetime
from dataclasses import dataclass, field, asdict
from typing import Optional

# ============================================================
# CONFIG
# ============================================================

# ── Endpoints ──
# LiteLLM (local VM, routes to various backends): localhost:4000
# llama.cpp (local VM, 4B gemma direct):          127.0.0.1:8081/v1
# Ollama (5090 box, various models):              192.168.50.181:11434
# vLLM/LiteLLM (5090 box, Sara model):           192.168.50.181:8099

OLLAMA_BASE_URL = "http://192.168.50.181:11434"
LITELLM_BASE_URL = "http://localhost:4000"
LITELLM_API_KEY = "sk-sara-local-dev-key"
LLAMA_CPP_BASE_URL = "http://127.0.0.1:8081/v1"

DEFAULT_TAGGER_BASE_URL = os.environ.get("TAGGER_BASE_URL", OLLAMA_BASE_URL)
DEFAULT_TAGGER_MODEL = os.environ.get("TAGGER_MODEL", "mistral-small3.1:latest")
DEFAULT_LOG_DIR = os.environ.get("SARA_LOG_DIR", "./data/logs")

# ============================================================
# DATA STRUCTURES
# ============================================================

@dataclass
class Enrichment_Result:
    """Result from the enrichment pipeline. This is what Sara's loop receives."""
    message: str
    tags: dict
    enrichments: list
    context_note_raw: str
    context_note_filtered: str
    context_package: str
    timestamp: str = ""

    def __post_init__(self):
        if not self.timestamp:
            self.timestamp = datetime.now().isoformat()

# ============================================================
# LOGGING
# ============================================================

class EnrichmentLogger:
    """JSONL logger. Every call, every output, raw and filtered."""

    def __init__(self, log_dir: str = DEFAULT_LOG_DIR):
        os.makedirs(log_dir, exist_ok=True)
        self.log_path = os.path.join(log_dir, "enrichment.jsonl")

    def log(self, event_type: str, data: dict):
        entry = {
            "timestamp": datetime.now().isoformat(),
            "event": event_type,
            **data,
        }
        with open(self.log_path, "a") as f:
            f.write(json.dumps(entry) + "\n")

# ============================================================
# LLM CLIENT
# ============================================================

def llm_call(prompt: str, system: str, model: str, temperature: float = 0.3,
             base_url: str = None, api_key: str = None, timeout: int = 120) -> str:
    """LLM call to any OpenAI-compatible endpoint."""
    base = (base_url or OLLAMA_BASE_URL).rstrip("/")
    if base.endswith("/v1"):
        url = f"{base}/chat/completions"
    elif "/v1/" in base:
        url = base
    else:
        url = f"{base}/v1/chat/completions"

    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    resp = requests.post(
        url,
        headers=headers,
        json={
            "model": model,
            "stream": False,
            "temperature": temperature,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": prompt},
            ],
        },
        timeout=timeout,
    )
    resp.raise_for_status()
    return resp.json()["choices"][0]["message"]["content"].strip()

# ============================================================
# CONTEXT NOTE FILTER
# ============================================================

COACHING_SIGNALS = [
    "you could", "you should", "you might", "you can",
    "try ", "consider ", "it would be",
    "respond ", "responding ", "to respond",
    "mention ", "mentioning",
    "ask them", "ask what", "ask if", "asking ",
    "a good starting", "starting point", "good approach",
    "info-dumping", "tailor", "gauge ",
    "helpful engagement", "to engage",
    "good way to", "might want to",
]

def filter_coaching(raw_note: str) -> str:
    """Strip coaching/advice sentences from context note. Keep observation only."""
    sentences = re.split(r'(?<=[.!?])\s+', raw_note.strip())
    kept = []
    for sentence in sentences:
        lower = sentence.lower()
        if any(signal in lower for signal in COACHING_SIGNALS):
            continue
        kept.append(sentence)
    return " ".join(kept).strip() if kept else raw_note

# ============================================================
# PROMPTS
# ============================================================

TAGGER_SYSTEM = "You are a message analyzer. Respond in JSON only. No preamble, no markdown backticks."

TAGGER_PROMPT = """{context_block}Analyze this message. List:
1. Terms or references that seem specific, niche, or unfamiliar
2. Emotional content or feelings expressed
Respond with ONLY this JSON structure, nothing else:
{{"specific_terms": [], "emotional_content": []}}
If a field has no items, use an empty list [].
Message: {message}"""

CONTEXT_NOTE_SYSTEM = "You are an observer. Summarize what you see. Do not give advice."

CONTEXT_NOTE_PROMPT = """Message: "{message}"
Terms identified: {terms}
Emotional tone detected: {emotions}
{lookup_block}

Summarize what you observe:
1. What is the speaker saying or asking?
2. What does the speaker appear to know or not know about the topic?
3. For any terms looked up, summarize what was found in one sentence."""

# ============================================================
# ENRICHMENT PIPELINE
# ============================================================

class Enrichment:
    """
    Pre-cognitive enrichment layer.

    Usage:
        e = Enrichment()
        result = e.run("What do you know about Star Trek?")
        print(result.context_package)  # what Sara receives
    """

    def __init__(
        self,
        tagger_model: str = DEFAULT_TAGGER_MODEL,
        tagger_base_url: str = DEFAULT_TAGGER_BASE_URL,
        tagger_api_key: str = None,
        log_dir: str = DEFAULT_LOG_DIR,
        memory_lookup_fn=None,
        web_search_fn=None,
        verbose: bool = False,
    ):
        self.model = tagger_model
        self.base_url = tagger_base_url
        self.api_key = tagger_api_key
        self.logger = EnrichmentLogger(log_dir)
        self.verbose = verbose

        # Pluggable backends — pass your real memory/search implementations
        self._memory_lookup = memory_lookup_fn or self._no_memory
        self._web_search = web_search_fn or self._no_search

    @staticmethod
    def _no_memory(term: str) -> Optional[dict]:
        return None

    @staticmethod
    def _no_search(query: str) -> Optional[str]:
        return None

    def _llm(self, prompt: str, system: str, temperature: float = 0.3) -> str:
        return llm_call(
            prompt, system,
            model=self.model,
            temperature=temperature,
            base_url=self.base_url,
            api_key=self.api_key,
        )

    def _vprint(self, msg: str):
        if self.verbose:
            print(msg)

    # ── Pass 1: Structured Tagger ──

    def _run_tagger(self, message: str, conversation_history: list = None) -> dict:
        context_block = ""
        if conversation_history:
            recent = conversation_history[-5:]
            lines = [f"  {role}: {text}" for role, text in recent]
            context_block = f"Recent conversation for context:\n{chr(10).join(lines)}\n\n"

        prompt = TAGGER_PROMPT.format(context_block=context_block, message=message)
        raw = self._llm(prompt, TAGGER_SYSTEM, temperature=0.1)

        self.logger.log("tagger_raw", {"message": message, "raw_output": raw})
        self._vprint(f"  Tagger raw: {raw}")

        # Clean and parse
        cleaned = raw.strip()
        cleaned = re.sub(r'<think>.*?</think>', '', cleaned, flags=re.DOTALL).strip()
        if cleaned.startswith("```"):
            cleaned = cleaned.split("\n", 1)[-1].rsplit("```", 1)[0].strip()
        if cleaned.startswith("```json"):
            cleaned = cleaned[7:].rsplit("```", 1)[0].strip()

        try:
            parsed = json.loads(cleaned)
        except json.JSONDecodeError:
            self.logger.log("tagger_error", {"message": message, "raw": raw, "cleaned": cleaned})
            self._vprint(f"  ⚠️  Invalid JSON from tagger")
            return {"specific_terms": [], "emotional_content": []}

        for key in ("specific_terms", "emotional_content"):
            if key in parsed:
                parsed[key] = [str(item) for item in parsed[key]] if isinstance(parsed[key], list) else []
            else:
                parsed[key] = []

        self.logger.log("tagger_parsed", {"message": message, "tags": parsed})
        return parsed

    # ── Lookups ──

    def _run_lookups(self, terms: list) -> list:
        enrichments = []
        for term in terms:
            # Memory first
            mem = self._memory_lookup(term)
            if mem:
                self._vprint(f"  ✓ {term}: found in memory")
                entry = {"term": term, "source": "memory", "content": mem.get("snippet", str(mem))}
                self.logger.log("lookup", entry)
                enrichments.append(entry)
                continue

            # Web fallback
            self._vprint(f"  ↳ {term}: not in memory, checking web...")
            web_result = self._web_search(term)
            if web_result:
                self._vprint(f"  ✓ {term}: found via web")
                entry = {"term": term, "source": "web", "content": web_result}
            else:
                self._vprint(f"  ✗ {term}: nothing found")
                entry = {"term": term, "source": "none", "content": None}

            self.logger.log("lookup", entry)
            enrichments.append(entry)

        return enrichments

    # ── Pass 2: Context Note ──

    def _run_context_note(self, message: str, tags: dict, enrichments: list) -> tuple[str, str]:
        """Returns (raw_note, filtered_note)."""
        terms_str = ", ".join(tags.get("specific_terms", [])) or "none identified"
        emotions_str = ", ".join(tags.get("emotional_content", [])) or "none detected"

        lookup_lines = []
        for e in enrichments:
            if e["source"] == "memory":
                lookup_lines.append(f'"{e["term"]}" — from memory: {e["content"]}')
            elif e["source"] == "web":
                lookup_lines.append(f'"{e["term"]}" — looked up just now: {e["content"]}')
            elif e["source"] == "none":
                lookup_lines.append(f'"{e["term"]}" — not found')

        lookup_block = ""
        if lookup_lines:
            lookup_block = "Lookup results:\n" + "\n".join(f"  {l}" for l in lookup_lines)

        prompt = CONTEXT_NOTE_PROMPT.format(
            message=message,
            terms=terms_str,
            emotions=emotions_str,
            lookup_block=lookup_block,
        )

        raw_note = self._llm(prompt, CONTEXT_NOTE_SYSTEM, temperature=0.3)
        filtered_note = filter_coaching(raw_note)

        self.logger.log("context_note", {
            "message": message,
            "raw": raw_note,
            "filtered": filtered_note,
            "coaching_stripped": raw_note != filtered_note,
        })

        self._vprint(f"  Context note (raw): {raw_note}")
        if raw_note != filtered_note:
            self._vprint(f"  Context note (filtered): {filtered_note}")

        return raw_note, filtered_note

    # ── Package Builder ──

    @staticmethod
    def _build_package(message: str, enrichments: list, context_note: str) -> str:
        sections = []
        sections.append(f'Message from user: "{message}"')

        for e in enrichments:
            if e["source"] == "memory":
                sections.append(f'You\'ve encountered "{e["term"]}" before: {e["content"]}')
            elif e["source"] == "web":
                sections.append(
                    f'You looked up "{e["term"]}" just now to orient yourself — '
                    f"this isn't something you know from experience: {e['content']}"
                )
            elif e["source"] == "none":
                sections.append(f'"{e["term"]}" came up but you couldn\'t find anything about it.')

        sections.append(f"Context: {context_note}")
        return "\n\n".join(sections)

    # ── Main Entry Point ──

    def run(self, message: str, conversation_history: list = None) -> Enrichment_Result:
        """
        Run the full enrichment pipeline.
        Returns an Enrichment_Result with everything Sara's loop needs.
        """
        self.logger.log("enrichment_start", {"message": message})

        # Pass 1: Tagger
        tags = self._run_tagger(message, conversation_history)

        # Lookups
        enrichments = self._run_lookups(tags.get("specific_terms", []))

        # Pass 2: Context note
        raw_note, filtered_note = self._run_context_note(message, tags, enrichments)

        # Package
        package = self._build_package(message, enrichments, filtered_note)

        result = Enrichment_Result(
            message=message,
            tags=tags,
            enrichments=enrichments,
            context_note_raw=raw_note,
            context_note_filtered=filtered_note,
            context_package=package,
        )

        self.logger.log("enrichment_complete", {
            "message": message,
            "tags": tags,
            "enrichments": enrichments,
            "context_note_raw": raw_note,
            "context_note_filtered": filtered_note,
            "context_package": package,
        })

        return result

# ============================================================
# SIMULATED BACKENDS (for demo mode)
# ============================================================

DEMO_MEMORY = {
    # Uncomment to test the "experienced it" path:
    # "star trek": {
    #     "snippet": "We talked about Star Trek last week — she mentioned it was "
    #                "a sci-fi franchise and she was curious about the philosophy in it.",
    #     "timestamp": "2025-02-20",
    # },
}

DEMO_WEB = {
    "star trek": "A long-running American science fiction media franchise. "
                 "Started as a TV show in 1966, created by Gene Roddenberry. "
                 "Set in the future, follows space exploration aboard starships. "
                 "Known for themes of diplomacy, diversity, and exploration.",
    "adventure time": "An American animated TV series that aired on Cartoon Network "
                      "from 2010 to 2018. Set in a post-apocalyptic fantasy world, "
                      "follows Finn the human and Jake the shape-shifting dog on surreal "
                      "adventures. Known for mixing absurd humor with surprisingly deep "
                      "emotional and philosophical themes.",
    "quantum computing": "A type of computation using quantum mechanics principles "
                        "like superposition and entanglement to process information "
                        "differently than classical computers.",
}


def demo_memory_lookup(term: str) -> Optional[dict]:
    key = term.lower().strip()
    for mem_key, mem_val in DEMO_MEMORY.items():
        if mem_key in key or key in mem_key:
            return mem_val
    return None


def demo_web_search(query: str) -> Optional[str]:
    for key, summary in DEMO_WEB.items():
        if key in query.lower():
            return summary
    return None

# ============================================================
# DEMO MODE
# ============================================================

def demo():
    """Interactive demo loop."""
    enricher = Enrichment(
        memory_lookup_fn=demo_memory_lookup,
        web_search_fn=demo_web_search,
        verbose=True,
    )

    print(f"""
╔══════════════════════════════════════════════════════════╗
║     Sara Enrichment Layer — Demo                          ║
╠══════════════════════════════════════════════════════════╣
║  Pass 1: Structured tagger (JSON — terms, emotions)      ║
║  Pass 2: Context note (natural language, filtered)       ║
║                                                          ║
║  All output logged to: {enricher.logger.log_path:<31s} ║
║                                                          ║
║  Commands:                                               ║
║    /models   — list available models                      ║
║    /swap     — change model (e.g. /swap qwen3:32b)       ║
║    /log      — show last 5 log entries                    ║
║    /quit     — exit                                      ║
╚══════════════════════════════════════════════════════════╝

  Model: {enricher.model}
  Endpoint: {enricher.base_url}
""")

    while True:
        try:
            user_input = input("\nTest message: ").strip()
        except (KeyboardInterrupt, EOFError):
            print("\nDone.")
            break

        if not user_input:
            continue
        if user_input == "/quit":
            break

        if user_input == "/models":
            print("\n  ── LiteLLM (localhost:4000) ──")
            try:
                resp = requests.get(
                    f"{LITELLM_BASE_URL}/v1/models",
                    headers={"Authorization": f"Bearer {LITELLM_API_KEY}"},
                    timeout=10,
                )
                if resp.ok:
                    for m in resp.json().get("data", []):
                        print(f"    {m.get('id', 'unknown')}")
                else:
                    print(f"    Error (status {resp.status_code})")
            except Exception as e:
                print(f"    Error: {e}")

            print(f"\n  ── Ollama (5090 box) ──")
            try:
                resp = requests.get(f"{OLLAMA_BASE_URL}/api/tags", timeout=10)
                if resp.ok:
                    for m in resp.json().get("models", []):
                        name = m.get("name", m.get("model", "unknown"))
                        size = m.get("size", 0)
                        size_gb = f"{size / 1e9:.1f}GB" if size else "?"
                        print(f"    {name} ({size_gb})")
                else:
                    print(f"    Error (status {resp.status_code})")
            except Exception as e:
                print(f"    Error: {e}")

            print(f"\n  Current: {enricher.model} via {enricher.base_url}")
            continue

        if user_input.startswith("/swap"):
            parts = user_input.split(maxsplit=1)
            if len(parts) < 2:
                print(f"  Current: {enricher.model}")
                print("  Usage: /swap model_name")
            else:
                enricher.model = parts[1].strip()
                print(f"  Model → {enricher.model}")
            continue

        if user_input == "/log":
            try:
                with open(enricher.logger.log_path, "r") as f:
                    lines = f.readlines()
                print(f"\n  {len(lines)} total events logged")
                for line in lines[-5:]:
                    entry = json.loads(line)
                    event = entry.get("event", "?")
                    ts = entry.get("timestamp", "?")[11:19]
                    # Show a useful preview depending on event type
                    if event == "context_note":
                        stripped = "yes" if entry.get("coaching_stripped") else "no"
                        print(f"  [{ts}] {event} (coaching stripped: {stripped})")
                    elif event == "tagger_parsed":
                        print(f"  [{ts}] {event} — terms: {entry.get('tags', {}).get('specific_terms', [])}")
                    else:
                        print(f"  [{ts}] {event}")
            except FileNotFoundError:
                print("  (no log file yet)")
            continue

        # ── Run enrichment ──
        print()
        result = enricher.run(user_input)

        print()
        print("  ╔══════════════════════════════════════════════════════╗")
        print("  ║  CONTEXT PACKAGE (what Sara would receive)           ║")
        print("  ╠══════════════════════════════════════════════════════╣")
        for line in result.context_package.split("\n"):
            print(f"  ║  {line}")
        print("  ╚══════════════════════════════════════════════════════╝")


if __name__ == "__main__":
    if "--demo" in sys.argv or len(sys.argv) == 1:
        demo()
    else:
        print("Usage: python enrichment.py --demo")
        print("Or import: from enrichment import Enrichment")