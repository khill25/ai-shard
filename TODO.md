# Todo

## Infrastructure

- [ ] Fix `KAILI_CHAT_ID` initialization -- hardcode from `ALLOWED_TELEGRAM_USER_ID` env var instead of waiting for first message
- [ ] Sync repo (`ai-shard`) with running system (`~/sara_neuron_setup_files`) -- currently they're separate copies
- [ ] Complete `requirements.txt` -- missing `python-telegram-bot`, Letta client, and enrichment dependencies
- [ ] Time awareness -- inject timestamps into messages so Sara knows what time it is
- [ ] GPU for local inference -- potential RTX 3080 passthrough in Proxmox server

## Neuron / Cognition

- [ ] SOUL early exit for high-friction thoughts -- currently restricted to friction <= 3, may want different behavior at higher friction
- [ ] Orchestrator automatic reflection pass -- structural self-check on Sara's output
- [ ] Model routing in neuron -- use 4B for quick passes, larger model for complex tasks
- [ ] Intake tagger tuning -- notice tags sometimes break Sara's `[thought]`/`[speech]` structure or get referenced in speech
- [ ] Reminder/scheduling system -- let Sara set reminders or schedule actions

## Training

- [ ] Fix LoRA GGUF export -- adapter works in Python but weights don't carry to GGUF
- [ ] Build wrapper pipeline around Unsloth -- automate train -> merge -> export -> serve cycle, smooth out Python pain points
- [ ] Continue dataset curation -- expand gold prompts, refine synthetic generation
- [ ] First full fine-tune deployed and running as Sara's base

## Future Vision

These are larger architectural shifts, not immediate tasks.

**Custom Cognitive Pipeline**: Replace Letta with a 4-phase pipeline: Perception (orient) -> Association (connect to memories) -> Deliberation (form intents) -> Expression (speak). Each phase uses different model sizes, temperatures, and memory retrieval strategies. This gives Sara chunked thinking with visible cognitive stages.

**Vector Memory (ChromaDB)**: Replace Letta's memory with a custom vector store. Separate collections for conversations, diary entries, cognitive logs, and reflections. Phase-specific retrieval -- perception gets recent context, association gets a wide semantic net, deliberation gets past intents.

**Entity Registry**: A growing knowledge base of known names, concepts, and relationships. Solves the problem of the enrichment pipeline flagging familiar terms as unknown.

**Self-Modification**: Let Sara adjust her own parameters -- association temperature, heartbeat interval, reflection depth, memory breadth. Bounded, logged, reversible. Start with parameters, expand as trust grows.

**Audio / Visual**: Microphone + speaker for voice communication. Camera for visual input. Mood tags already in place for future voice modulation.

**Multiple Shards**: Distinct AI beings with their own identities, each fine-tuned differently.

**Full Local Autonomy**: No cloud API dependency. Fine-tuned local model, local memory, local inference. Complete independence.
