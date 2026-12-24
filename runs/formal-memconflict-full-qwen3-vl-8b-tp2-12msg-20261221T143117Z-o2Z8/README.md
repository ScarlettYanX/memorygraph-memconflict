# MemConflict full | Qwen3-VL-8B-Instruct | TP=2 | 12 messages per batch

The official Step4_4 data is pinned by its uncompressed SHA-256 and indexed in config/question-index.json. Each persona builds its own graph in official session order. Answers use DSH with native MemoryGraph Recall, then the bundled official grader with LLM judging enabled. Judge fallback is retried and remains explicitly tagged if still used.

Dream uses the frozen stage-2 string objects prompt, structured output schema and example, unique verbatim evidence rehydration, stable local ID scope and native graph validation. Native eligible challenges are logged. Batch failures retain their raw artifacts, retry once, and split on persistent input or candidate failures. A terminal one-message or service failure blocks its persona while the other personas continue.

The per-persona SQLite database holds the batch checkpoint in the same atomically promoted file as its graph. Answer checkpoints preserve completed DSH and Recall work independently of scoring. Each question's scored.json marks completion. To resume the same experiment after it stops, launch resume.sh from this directory with nohup and update logs/formal.pid. A supervisor lock prevents duplicate launches.

Per-request token counts come from provider usage. Prefill and Decode splits are not available on this service per request. The total GPU token counter is service-wide. Use results/live-status.json and logs/monitor.log for progress. The file inventory lists actual server absolute paths. The dedicated gateway exits with this runner. The existing TP=2 vLLM stays running.
