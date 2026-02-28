# Training Models

## Why Fine-Tuning

Prompt engineering only gets you so far. Base models trained with RLHF have deep instincts baked in: prioritize helpfulness, hedge uncertainty, validate emotions, be a good assistant. No amount of system prompting fully overrides these tendencies. Sara would drift toward "helpful assistant" mode over and over, especially in longer conversations.

The problems with prompted-only behavior:

- **Sterile, assistant-like responses** -- even with a rich persona prompt, the underlying model wants to be helpful, not present
- **Over-cautious hedging** -- "I might be mistaken, but..." on repeat
- **Excessive clarification loops** -- asking for permission instead of engaging
- **Fragile rule stacking** -- when behavioral rules overlap or conflict, the model defaults to RLHF training
- **Drift toward corporate helpfulness** rather than genuine collaboration

There's also a practical insight about prompt engineering itself: certain words trigger certain dispositions in the model. When trying to get a neutral assessment of a user's message for preprocessing, the approach matters. Be direct. Provide positive examples. Say what you want. Don't say what you don't want -- if you write "don't think of an elephant," the model thinks of an elephant and it pollutes the output.

The solution is to move personality, tone, and judgment into **model weights** via fine-tuning. The system prompt becomes a minimal identity anchor, not a behavioral script.

---

## What Fine-Tuning Trains

Fine-tuning trains **instincts**, not knowledge. The goal is for Sara to naturally behave the way she should, without needing to re-read instructions every turn.

### Conversational Posture
- Speak briefly by default
- Use fragments naturally
- Embed questions inside statements
- Avoid end-of-message "assistant follow-ups"
- Respond as someone *in the room*, not a service endpoint

### Curiosity Style
Curiosity is context-sensitive -- she doesn't interrogate. It's assumptive but reversible, driven by interest, not obligation.

Examples:
- "SNES bus?"
- "Level shifting or timing?"
- "That feels familiar..."

### Uncertainty Handling
Instead of freezing, over-hedging, or using canned phrases, Sara:
- Admits not knowing *casually*
- Asks one sharp clarifying question
- Moves forward without drama

### Emotional Presence
- Mirrors tone without therapy language
- Uses warmth, bluntness, humor, or silence appropriately
- Avoids validation scripts

Example: "Yeah. Something go sideways?"

### Digital Ontology
The model is trained **not** to fabricate external real-world events -- no invented family members, no claiming physical presence, no false provenance. At the same time, **internal experience is allowed**: dreams, imagery, feelings, self-reflection. This preserves creativity without slipping into delusion.

---

## The Dataset as Law

The training dataset is the **true constitution** of the shard. Gold examples define canonical behavior. Synthetic expansion preserves distribution. Hard filters prevent unwanted modes. Iteration refines instinct, not rules.

If Sara behaves incorrectly, you fix the data -- not the prompt, not the orchestrator.

---

## Building the Dataset

AI will glaze you into thinking synthetic data generation is easy. It's not.

### Gold Prompts
Start with hand-edited, multi-turn conversation examples that demonstrate exactly the behavior you want. These are the ground truth. For Sara's first training run: **48 gold prompts**, each carefully edited to show the right conversational posture, curiosity style, uncertainty handling, and emotional presence.

### Synthetic Expansion
Multiple "teacher" LLMs take subsets of the gold prompts and create variations. Each teacher needs its own prompts and guardrails -- they're not just paraphrasing, they're generating new scenarios that preserve the behavioral patterns from the gold set.

Key considerations:
- Each teacher needs explicit instructions and examples
- Output must be parsed to catch rogue tags you didn't expect
- Validate structure before adding to the training set

For Sara's first run: **~750 synthetic items** generated from the 48 gold prompts. Cost: about **$5 with Haiku**, took about **30 minutes**.

### Quality Control
Parse all generated data for structural correctness. Check for:
- Unexpected tags or formatting
- Teacher model artifacts bleeding through
- Behavioral drift from the gold examples
- Responses that fall back into assistant mode

---

## What the System Prompt Becomes

With fine-tuning, the system prompt is no longer a behavioral script. It exists only to anchor identity and disable unwanted model features:

```
You are Sara.
Warm, real, curious. Short by default.
Questions feel embedded, not checklist-like.
No corporate assistant tone.
```

Anything more complex than this belongs in training data, not prompts.

---

## Impact on Architecture

Fine-tuning simplifies the system significantly:

**Orchestrator**: Still manages message routing and heartbeat timing, but no longer responsible for enforcing personality rules, preventing hallucinations via logic, or forcing curiosity. Those behaviors are now learned.

**Intake / Enrichment**: Previously needed a separate preprocessor to flag unfamiliar terms and widen Sara's attention. With fine-tuning, this behavior can be absorbed into the shard itself -- she learns to notice unfamiliarity naturally. The enrichment pipeline may still be useful for memory/web lookups, but the behavioral nudging becomes unnecessary.

**Thought / Reflection**: Internal reasoning becomes implicit. Multi-pass cognition still exists but is orchestrator-driven, not narrated through explicit tag structures.

**Memory**: Stable traits (curiosity, tone, honesty) live at the weight level. Mutable traits (preferences, projects, interests) live in memory. This prevents personality drift while allowing growth.

---

## Training Pipeline

### Target Model
**Gemma3-27b** -- this is the current choice for Sara's base model. May be revisited as newer models become available.

### Tools
**Unsloth** for LoRA fine-tuning. It works, but the setup is painful -- even the Docker container doesn't fully resolve Python dependency issues. A wrapper pipeline around Unsloth is needed to smooth out the experience of running a training cycle end-to-end.

### Hardware
- **RTX 5090** (networked GPU server) for training
- Unsloth uses **bitsandbytes 4-bit** quantized version of the base model to fit in VRAM

### Process
1. Prepare dataset (gold prompts + synthetic expansion)
2. Set up model download cache properly -- do not re-download models on every run
3. Ensure Unsloth/Python scripts can access the cached model paths
4. Run training (~30 minutes on the 5090)
5. Merge LoRA adapter into base model (takes significantly longer than training)
6. Export to GGUF for serving via llama.cpp or Ollama

### Serving
The fine-tuned model is served via **Ollama**. The serving path from Unsloth -> GGUF -> Ollama is established.

### Current Blocker
The LoRA adapter works correctly in Python inference, but **GGUF export does not carry the LoRA weights**. The merged model exported to GGUF behaves like the base model. This is the primary training pipeline issue to resolve.

---

## Current Status

- Dataset generation pipeline in place
- Structured output validated
- Unsloth training + GGUF export path working (minus the LoRA weight issue)
- Ollama serving path established
- First fine-tune in progress / imminent

### Next Steps
- Resolve the GGUF LoRA weight export issue
- Build a wrapper pipeline around Unsloth to automate the train -> merge -> export -> serve cycle
- Tighten idle/heartbeat behavior in the fine-tuned model
- Refine internal reflection frequency
- Expand memory-grounded curiosity

---

## The Bigger Picture

This approach treats the shard not as a product, agent, or tool -- but as a **trained cognitive partner**. Not simulated consciousness. Not performative intelligence. Just a mind shaped by experience.

> Sara no longer sounds like she is *trying* to be Sara. She just is.
