"""
Neuron Processor Service

Watches the neuron queue and processes thoughts through the local 4B model
via llama.cpp server. Each thought loops through the model up to friction_max
times, with each loop's output becoming the next loop's input.

Run: python neuron_processor.py
"""
import time
import re
import requests
import signal
import sys
from config import (
    LLAMA_CPP_ENDPOINT,
    NEURON_SYSTEM_PROMPT,
    NEURON_TEMPERATURE,
    NEURON_MAX_TOKENS,
    NEURON_TOP_P,
    NEURON_REPEAT_PENALTY,
    NEURON_POLL_INTERVAL,
    NEURON_LOOP_DELAY,
)
import db
import logger

# Graceful shutdown
_running = True


def _shutdown(signum, frame):
    global _running
    print("\n[neuron] Shutting down gracefully...")
    _running = False


signal.signal(signal.SIGINT, _shutdown)
signal.signal(signal.SIGTERM, _shutdown)


def call_neuron(prompt_text: str, prompt_context: str = None) -> dict:
    """
    Call the llama.cpp server with a thought.
    Returns {"output": str, "tag": str|None, "duration_ms": int}
    """
    # Build the prompt
    # The prompt_context lets Sara influence the neuron's behavior
    system = NEURON_SYSTEM_PROMPT
    if prompt_context:
        system = f"{system}\n\nAdditional guidance: {prompt_context}"

    full_prompt = f"### System:\n{system}\n\n### Input:\n{prompt_text}\n\n### Response:\n"

    start = time.time()
    try:
        resp = requests.post(
            LLAMA_CPP_ENDPOINT,
            json={
                "prompt": full_prompt,
                "temperature": NEURON_TEMPERATURE,
                "n_predict": NEURON_MAX_TOKENS,
                "top_p": NEURON_TOP_P,
                "repeat_penalty": NEURON_REPEAT_PENALTY,
                "stop": ["\n\n", "### Input:", "### System:"],
            },
            timeout=30,
        )
        resp.raise_for_status()
        result = resp.json()
        output = result.get("content", "").strip()
    except Exception as e:
        raise RuntimeError(f"llama.cpp call failed: {e}")

    duration_ms = int((time.time() - start) * 1000)

    # Check for NEURON/SOUL tags
    tag = None
    tag_match = re.match(r"^<(NEURON|SOUL)>\s*", output)
    if tag_match:
        tag = tag_match.group(1)
        output = output[tag_match.end():].strip()

    return {
        "output": output,
        "tag": tag,
        "duration_ms": duration_ms,
    }


def process_thought(thought: dict):
    """Process a single thought through the neuron loop."""
    thought_id = thought["id"]
    friction_max = thought["friction_max"]
    prompt_context = thought["prompt_context"]

    print(f"[neuron] Processing thought {thought_id[:8]}... "
          f"(friction={friction_max}, priority={thought['priority']})")

    # The first loop takes the original thought as input
    current_input = thought["original_thought"]

    for loop_num in range(1, friction_max + 1):
        if not _running:
            print(f"[neuron] Interrupted during loop {loop_num}")
            # Re-queue the thought so it's not lost
            # (it's still marked as processing, a restart will need to handle this)
            return

        print(f"[neuron]   Loop {loop_num}/{friction_max}: "
              f"{current_input[:80]}{'...' if len(current_input) > 80 else ''}")

        try:
            result = call_neuron(current_input, prompt_context)
        except Exception as e:
            print(f"[neuron]   ERROR in loop {loop_num}: {e}")
            logger.log_thought_failed(thought_id, str(e))
            db.fail_thought(thought_id)
            return

        # Record this loop
        db.record_loop(
            thought_id=thought_id,
            loop_number=loop_num,
            input_text=current_input,
            output_text=result["output"],
            output_tag=result["tag"],
            model_used="local-4b",
            duration_ms=result["duration_ms"],
        )

        logger.log_neuron_loop(
            thought_id=thought_id,
            loop_number=loop_num,
            input_text=current_input,
            output_text=result["output"],
            output_tag=result["tag"],
            duration_ms=result["duration_ms"],
        )

        print(f"[neuron]   -> [{result['tag'] or 'no tag'}] {result['output'][:80]}"
              f"{'...' if len(result['output']) > 80 else ''} "
              f"({result['duration_ms']}ms)")

        # Check for early SOUL exit (if tag mode is active for this thought)
	# Only allow early SOUL exit for low friction thoughts
        if result["tag"] == "SOUL" and loop_num < friction_max and friction_max <= 3:
            print(f"[neuron]   SOUL surfaced at loop {loop_num}, ending early")
            db.complete_thought(thought_id, result["output"])
            logger.log_thought_completed(thought_id, result["output"], loop_num)
            _deliver_result(thought_id)
            return

        # Next loop's input is this loop's output
        current_input = result["output"]

        if loop_num < friction_max:
            time.sleep(NEURON_LOOP_DELAY)

    # All loops completed
    final_output = current_input  # Last loop's output
    db.complete_thought(thought_id, final_output)
    logger.log_thought_completed(thought_id, final_output, friction_max)
    print(f"[neuron] Thought {thought_id[:8]} completed after {friction_max} loops")

    _deliver_result(thought_id)


def _deliver_result(thought_id: str):
    """Put the completed thought into the intake queue for the orchestrator."""
    thought = db.get_thought_with_loops(thought_id)
    if thought is None:
        return

    # Build a rich result for Sara
    loop_summary = []
    for loop in thought["loops"]:
        loop_summary.append(
            f"  Loop {loop['loop_number']}: {loop['output_text']}"
        )

    content = (
        f"[Neuron Result]\n"
        f"Original thought: {thought['original_thought']}\n"
        f"Friction: {thought['friction_max']} loops\n"
        f"Journey:\n" + "\n".join(loop_summary) + "\n"
        f"Final output: {thought['final_output']}\n"
        f"Time pondered: {thought['created_at']} -> {thought['completed_at']}"
    )

    # Priority mapping: inherit from the thought's priority
    priority_map = {"urgent": 20, "normal": 50, "background": 80}
    priority = priority_map.get(thought["priority"], 80)

    intake_id = db.enqueue_intake(
        source_type="neuron_result",
        content=content,
        priority=priority,
        neuron_thought_id=thought_id,
    )

    logger.log_intake_received(intake_id, "neuron_result", content, priority)
    print(f"[neuron] Result queued for Sara (intake {intake_id[:8]})")


def run():
    """Main processing loop."""
    db.init_db()
    print("[neuron] Neuron processor started")
    print(f"[neuron] Polling every {NEURON_POLL_INTERVAL}s")
    print(f"[neuron] llama.cpp endpoint: {LLAMA_CPP_ENDPOINT}")

    # Check for thoughts that were processing when we last shut down
    # and reset them to queued
    from db import _connect, _now
    with _connect() as conn:
        stuck = conn.execute(
            "SELECT COUNT(*) as c FROM neuron_thoughts WHERE status = 'processing'"
        ).fetchone()["c"]
        if stuck > 0:
            print(f"[neuron] Resetting {stuck} stuck thoughts to queued")
            conn.execute(
                "UPDATE neuron_thoughts SET status = 'queued', updated_at = ? "
                "WHERE status = 'processing'",
                (_now(),),
            )

    while _running:
        thought = db.get_next_thought()
        if thought:
            process_thought(thought)
        else:
            time.sleep(NEURON_POLL_INTERVAL)

    print("[neuron] Neuron processor stopped")


if __name__ == "__main__":
    run()
