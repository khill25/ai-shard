"""
Intake Tagger

A standalone preprocessing service that analyzes incoming messages
before Sara sees them. Uses a local LLM to identify:
- Specific/unfamiliar terms Sara should ask about
- Emotional content she should acknowledge
- Questions the sender might expect her to ask

Runs as an independent Flask service that can be enabled/disabled
without affecting the rest of the pipeline.

Usage:
    POST /tag
    {"message": "I just built some Dreamdumper64s for customers"}

    Returns:
    {
        "tagged": true,
        "terms": ["Dreamdumper64"],
        "emotional": ["built... for customers"],
        "questions": ["What is a Dreamdumper64?"],
        "raw_analysis": "...",
        "model": "4b-local",
        "processing_ms": 234
    }

Run: python intake_tagger.py
Config: intake_tagger_config.py or environment variables
"""

import os
import json
import time
import re
import requests
from flask import Flask, request, jsonify
import logging

from enrichment import Enrichment

enricher = Enrichment(
    memory_lookup_fn=None,  # plug in real memory
    web_search_fn=None,     # plug in real search
)

# ── Config ─────────────────────────────────────────────────────────────────────

# LLM endpoint (llama.cpp server — chat completions)
LLM_URL = os.environ.get(
    "INTAKE_TAGGER_LLM_URL",
    "http://127.0.0.1:8081/v1/chat/completions"
)

# Service port
PORT = int(os.environ.get("INTAKE_TAGGER_PORT", "5003"))

# Enable/disable the actual LLM analysis.
# When disabled, returns empty tags (pass-through mode).
ENABLED = os.environ.get("INTAKE_TAGGER_ENABLED", "true").lower() == "true"

# LLM parameters
LLM_TEMPERATURE = float(os.environ.get("INTAKE_TAGGER_TEMPERATURE", "0.3"))
LLM_MAX_TOKENS = int(os.environ.get("INTAKE_TAGGER_MAX_TOKENS", "256"))
LLM_TOP_P = float(os.environ.get("INTAKE_TAGGER_TOP_P", "0.9"))

# Timeout for LLM call
LLM_TIMEOUT = int(os.environ.get("INTAKE_TAGGER_TIMEOUT", "15"))

# ── Logging ────────────────────────────────────────────────────────────────────

logging.basicConfig(
    format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger("intake_tagger")

# ── Flask App ──────────────────────────────────────────────────────────────────

app = Flask(__name__)

# ── System Prompt ──────────────────────────────────────────────────────────────

TAGGER_SYSTEM = "You are a message analyzer. Respond in JSON only. No preamble, no markdown backticks."

TAGGER_USER_TEMPLATE = """Analyze this message. List:
1. Terms or references that seem specific, niche, or unfamiliar
2. Emotional content or feelings expressed
3. Questions the sender might expect you to ask

Respond with ONLY this JSON structure, nothing else:
{{"specific_terms": [], "emotional_content": [], "potential_questions": []}}

If a field has no items, use an empty list [].

Message: {message}"""


# ── LLM Call ───────────────────────────────────────────────────────────────────

def call_llm(message: str) -> str | None:
    """Send message to local LLM for analysis via chat completions. Returns raw response text."""
    try:
        resp = requests.post(
            LLM_URL,
            json={
                "messages": [
                    {"role": "system", "content": TAGGER_SYSTEM},
                    {"role": "user", "content": TAGGER_USER_TEMPLATE.format(message=message)},
                ],
                "temperature": LLM_TEMPERATURE,
                "max_tokens": LLM_MAX_TOKENS,
                "top_p": LLM_TOP_P,
            },
            timeout=LLM_TIMEOUT,
        )
        resp.raise_for_status()
        data = resp.json()

        # Extract content from chat completions response
        choices = data.get("choices", [])
        if choices:
            content = choices[0].get("message", {}).get("content", "")
            return content.strip()

        logger.warning(f"No choices in LLM response: {data}")
        return None
    except requests.exceptions.Timeout:
        logger.warning("LLM call timed out")
        return None
    except Exception as e:
        logger.error(f"LLM call failed: {e}")
        return None


# ── Response Parser ────────────────────────────────────────────────────────────

def parse_tags(raw: str) -> dict:
    """
    Parse LLM response into structured tags.
    Handles schema inconsistencies from small models gracefully.
    """
    empty = {
        "terms": [],
        "emotional": [],
        "questions": [],
    }

    if not raw:
        return empty

    # Try to extract JSON from response
    # Sometimes the model wraps it in backticks or adds preamble
    json_match = re.search(r'\{.*\}', raw, re.DOTALL)
    if not json_match:
        logger.warning(f"No JSON found in LLM response: {raw[:100]}")
        return empty

    try:
        data = json.loads(json_match.group())
    except json.JSONDecodeError:
        logger.warning(f"Failed to parse JSON: {json_match.group()[:100]}")
        return empty

    # Handle nested "analysis" wrapper some models produce
    if "analysis" in data and isinstance(data["analysis"], dict):
        data = data["analysis"]

    # Extract terms - flexible key matching
    terms = (
        data.get("specific_terms")
        or data.get("terms")
        or data.get("unknown_terms")
        or []
    )
    if isinstance(terms, str):
        terms = [terms]
    # Filter out non-answers
    terms = [
        t for t in terms
        if isinstance(t, str)
        and "none" not in t.lower()
        and len(t) < 200
    ]

    # Extract emotional content - flexible key matching
    emotional = (
        data.get("emotional_content")
        or data.get("emotional")
        or data.get("emotions")
        or []
    )
    if isinstance(emotional, str):
        emotional = [emotional]
    emotional = [
        e for e in emotional
        if isinstance(e, str)
        and "none" not in e.lower()
        and "neutral" not in e.lower()
    ]

    # Extract questions - flexible key matching
    questions = (
        data.get("potential_questions")
        or data.get("expected_questions")
        or data.get("questions")
        or data.get("follow_up_questions")
        or []
    )
    if isinstance(questions, str):
        questions = [questions]
    questions = [
        q for q in questions
        if isinstance(q, str)
        and len(q) < 300
    ]

    return {
        "terms": terms,
        "emotional": emotional,
        "questions": questions,
    }


# ── Endpoints ──────────────────────────────────────────────────────────────────

@app.route("/tag", methods=["POST"])
def tag_message():
    """
    Analyze an incoming message and return tags.

    POST /tag
    {"message": "text to analyze"}

    Returns tagged analysis or empty tags if disabled.
    """
    data = request.get_json()
    if not data or "message" not in data:
        return jsonify({"error": "Missing 'message' field"}), 400

    message = data["message"]

    # Pass-through mode when disabled
    # if not ENABLED:
    #     return jsonify({
    #         "tagged": False,
    #         "terms": [],
    #         "emotional": [],
    #         "questions": [],
    #         "raw_analysis": None,
    #         "model": None,
    #         "processing_ms": 0,
    #     })

    start = time.time()

    result = enricher.run(message)
    # result.context_package  → the string Sara's cognitive loop receives
    # result.tags             → structured tagger output
    # result.enrichments      → what was found and where
    # result.context_note_raw → before coaching filter
    # result.context_note_filtered → after coaching filter

    return jsonify({
        "context_package": result.context_package
    })

    # Call LLM
    # raw = call_llm(message)
    # tags = parse_tags(raw)

    # processing_ms = int((time.time() - start) * 1000)

    # logger.info(
    #     f"Tagged message ({processing_ms}ms): "
    #     f"terms={len(tags['terms'])}, "
    #     f"emotional={len(tags['emotional'])}, "
    #     f"questions={len(tags['questions'])}"
    # )

    # return jsonify({
    #     "tagged": True,
    #     "terms": tags["terms"],
    #     "emotional": tags["emotional"],
    #     "questions": tags["questions"],
    #     "raw_analysis": raw,
    #     "model": "4b-local",
    #     "processing_ms": processing_ms,
    # })


@app.route("/health", methods=["GET"])
def health():
    """Health check endpoint."""
    # Check if LLM is reachable
    llm_ok = False
    try:
        resp = requests.get(
            LLM_URL.replace("/completion", "/health"),
            timeout=2,
        )
        llm_ok = resp.ok
    except Exception:
        pass

    return jsonify({
        "status": "ok",
        "enabled": ENABLED,
        "llm_url": LLM_URL,
        "llm_reachable": llm_ok,
        "port": PORT,
    })


@app.route("/enable", methods=["POST"])
def enable():
    """Enable the tagger."""
    global ENABLED
    ENABLED = True
    logger.info("Intake tagger ENABLED")
    return jsonify({"enabled": True})


@app.route("/disable", methods=["POST"])
def disable():
    """Disable the tagger (pass-through mode)."""
    global ENABLED
    ENABLED = False
    logger.info("Intake tagger DISABLED (pass-through mode)")
    return jsonify({"enabled": False})


# ── Main ───────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    print(f"[intake_tagger] Starting on port {PORT}")
    print(f"[intake_tagger] LLM endpoint: {LLM_URL}")
    print(f"[intake_tagger] Enabled: {ENABLED}")
    app.run(host="127.0.0.1", port=PORT, debug=False)