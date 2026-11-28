# Changes in this fork (mirofish-local)

MiroFish is licensed under AGPL-3.0. This file records the modifications made
in this fork, as section 5 of the licence asks for prominent notices of changes.

## 2026-11-28 - local graph store replaces Zep Cloud

Goal: run the back end with no Zep key and with nothing leaving the machine.
The graph is kept in one SQLite file (`backend/uploads/local_graph.sqlite3`,
WAL mode, FTS5 search); entities and relations are extracted by the configured
OpenAI-compatible LLM (`LLM_BASE_URL`), one call per episode.

### Added

- `backend/app/local_graph/__init__.py` - package exports.
- `backend/app/local_graph/store.py` - SQLite schema, thread-safe access, FTS5 tables, episode claiming.
- `backend/app/local_graph/extract.py` - LLM extraction prompt, defensive JSON parsing, entity/edge merge.
- `backend/app/local_graph/worker.py` - background worker threads that process queued episodes.
- `backend/app/local_graph/client.py` - `LocalZep`, a duck-typed replacement for the part of the `zep_cloud` SDK the back end calls.
- `backend/app/local_graph/compat.py` - local stand-ins for the names previously imported from `zep_cloud`.
- `backend/app/local_graph/search.py` - query tokenising, bm25 search over FTS5, LIKE fallback.
- `backend/tests/test_local_graph.py` - tests for the above (no network, fake extractor).
- `CHANGES.md` - this file.

### Modified

- `backend/app/utils/zep.py` - `get_zep_client()` returns the process-wide `LocalZep` (arguments ignored); `zep_cloud` imports replaced; retry helpers kept.
- `backend/app/utils/zep_paging.py` - type import now from `app.local_graph`.
- `backend/app/config.py` - `ZEP_API_KEY` defaults to the placeholder `local`; `validate()` no longer requires it and no longer rejects `ZEP_API_URL`.
- `backend/app/api/graph.py`, `backend/app/services/graph_builder.py`, `backend/app/services/zep_entity_reader.py`, `backend/app/services/zep_tools.py` - `zep_cloud` imports replaced by `app.local_graph.compat`.
- `backend/app/services/ontology_generator.py` - generated ontology code string imports the base classes from `app.local_graph.compat`.
- `backend/app/__init__.py` - on start-up, resume episodes left unprocessed by a dead process.
- `backend/run.py` - `FLASK_HOST` now defaults to `127.0.0.1` (was `0.0.0.0`).
- `backend/pyproject.toml`, `backend/requirements.txt`, `backend/uv.lock` - `zep-cloud` removed.
- `.env.example` - `ZEP_API_KEY` no longer needed.

### Left unchanged on purpose

- `backend/scripts/validate_zep_cloud_integration.py` and the tests that import `zep_cloud` (`test_zep_cloud_contracts.py`, `test_zep_cloud_validation_script.py`, `test_zep_retry_and_client.py`, `test_zep_entity_reader_edges.py`, `test_ontology_attributes.py`) are specific to Zep Cloud and no longer run.

### Documentation

- `README.md` - a notice at the top that this is a modified fork, and a section "What this fork changes".

## 2026-11-28 - package F1: graph build hardening

### Changed

- `backend/app/services/graph_builder.py` - `_wait_for_batch` accepts a batch that ends as `partial` when the share of failed chunks is at most `max_failed_share` (default `Config.MAX_FAILED_CHUNK_SHARE`, env `MIROFISH_MAX_FAILED_CHUNKS`, default 0.25). Only the succeeded episodes are returned; the count is kept in `last_failed_chunks` / `last_total_chunks`; `chunk_failure_note()` gives the message "Graph built; N of M chunks could not be read". Above the share, or when every chunk failed, it raises as before. `build_graph_async` defaults its chunk size to `Config.DEFAULT_CHUNK_SIZE`.
- `backend/app/api/graph.py` - the build request uses `Config.DEFAULT_CHUNK_SIZE` when it carries no `chunk_size` (the project's stored value was always upstream's 500 and could not tell "chosen" from "never set"); the task message carries the failed-chunk note; the task result gains `failed_chunk_count`. Chunk overlap is unchanged (50).
- `backend/app/config.py` - `DEFAULT_CHUNK_SIZE` reads `MIROFISH_CHUNK_SIZE` (default 1800, was 500); new `MAX_FAILED_CHUNK_SHARE`. Invalid or out-of-range values fall back to the defaults.
- `backend/app/local_graph/store.py` - episode claims carry a token (`claim_token` column, added to older databases on start-up). New `renew_claim`, `owns_claim`; `finish_episode` can be limited to the holder of a token and then returns False when the claim was lost. The lease is configurable (`LOCAL_GRAPH_CLAIM_LEASE_SECONDS`, default 900).
- `backend/app/local_graph/extract.py` - `process_episode` renews the claim from a timer thread (every lease/15, 60 s by default) while the model call runs, and discards its result (writes nothing) if the claim was lost in the meantime. The extraction answer is read more tolerantly: relation lists named `relationships`/`edges`/`links`/`triples`, endpoints named `from`/`to`/`subject`/`object` etc. (also as `{"name": ...}`), entity lists named `nodes`; dropped relations are logged. Relation endpoints are matched by the entity key, then by a looser key (punctuation and a leading article ignored), then in the graph; an endpoint that is still unknown becomes a bare `Entity` node; unknown relation types and type/endpoint mismatches stay as `RELATES_TO`.
- `backend/app/local_graph/worker.py` - `LOCAL_GRAPH_WORKERS` now defaults to 3 (was 1).
- `backend/tests/test_ontology_attributes.py`, `test_zep_cloud_contracts.py`, `test_zep_cloud_validation_script.py`, `test_zep_entity_reader_edges.py`, `test_zep_retry_and_client.py` - skipped with a reason when `zep_cloud` is not installed (tests unchanged).

### Added

- `backend/tests/test_local_graph_build.py` - tests for all of the above (fake extractors, no network).

## 2026-11-28 - package F2: run settings, verdict, meta, serving, offline token counter

### Added

- `backend/app/api/consumer.py` - `GET /api/meta` (service, api version 1, version from `pyproject.toml`, git short hash read once at start-up or `unknown`, capabilities, effective settings; capability `embed` when the built front end exists) and the verdict endpoints `POST /api/consumer/verdict`, `GET /api/consumer/verdict/<simulation_id>`.
- `backend/app/services/consumer_verdict.py` - the fixed English question, tolerant parsing and validation of answers, action counts, `verdict.json` storage (atomic write), the `interview` path (one batch interview through the simulation's IPC, same call as `/api/simulation/interview/batch`, without the Chinese prompt prefix) and the `direct` path (one model call per persona, persona and project text as data between random markers, at most 3,000 characters of project text). A failed interview falls back to `direct`.
- `backend/app/serving.py` - serves the built front end under `/consumers/` (index fallback for unknown paths, 404 text without a build, no path traversal), `GET /` redirects, WSGI middleware answering `/consumers/api/*` as `/api/*`.
- `backend/scripts/offline_token_counter.py` - camel token counter estimating characters / 4, no download.
- `backend/tests/test_consumer_api.py` - tests for all of the above (no network, fake model and IPC).

### Changed

- `backend/app/config.py` - run settings `MIROFISH_ROUNDS` (3), `MIROFISH_MAX_PERSONAS` (8), `MIROFISH_PLATFORMS` (`reddit`), `MIROFISH_REPORT_SECTIONS` (2), `MIROFISH_REPORT_TOOL_CALLS` (3), `MIROFISH_LANGUAGE` (`en`), `MIROFISH_STATIC_DIR`; `FLASK_HOST` / `FLASK_PORT` moved here (default port 5841, was 5001). Invalid values fall back to the defaults.
- `backend/run.py` - host and port from `Config`.
- `backend/app/__init__.py` - CORS only for `http://127.0.0.1:<port>` and `http://localhost:<port>` (was `*`); registers the new blueprints, the front end and the alias.
- `backend/app/api/__init__.py` - new blueprints `consumer_bp`, `meta_bp`.
- `backend/app/api/simulation.py` - `/start` applies the rounds cap (`max_rounds_applied` reports the effective value).
- `backend/app/services/simulation_runner.py` - `effective_max_rounds()`: `MIROFISH_ROUNDS` is a cap that a caller's `max_rounds` can only lower, also when none is sent; the simulation process runs with `HF_HUB_OFFLINE=1`, `TRANSFORMERS_OFFLINE=1`, `DO_NOT_TRACK=1` and without `AGENTOPS_API_KEY` unless `MIROFISH_ALLOW_DOWNLOADS=1`.
- `backend/app/services/simulation_manager.py` - `prepare_simulation` keeps the first `MIROFISH_MAX_PERSONAS` entities (graph order is by row id, so stable) before profiles and config are generated; `entities_count` and the entity types follow.
- `backend/app/services/report_agent.py` - the outline is capped at `MIROFISH_REPORT_SECTIONS` sections (the system prompt also says so; the fallback outline is capped too); `tool_call_limits()` returns (min, max) with max = `MIROFISH_REPORT_TOOL_CALLS` and min = `min(3, max)`: upstream demands 3 tool calls before it accepts a section, which a maximum below 3 could never satisfy (the loop would burn its iterations on refusals and end in the forced final answer); the iteration limit is `max(5, max + 2)`.
- `backend/app/utils/locale.py` - `default_locale()` (`MIROFISH_LANGUAGE`, `en` if unknown) replaces the fixed `zh` for a missing or unknown `Accept-Language` header (the first language tag's primary subtag is now recognised, e.g. `zh-CN`), in background threads, and as the fallback for missing locale data.
- `backend/app/services/simulation_config_generator.py` - fallback reasoning text in English and neutral wording in comments; the default hours were already a plain day/evening rhythm and are unchanged; one sentence added to the time and agent system prompts saying that hours are the audience's local hours and that the UTC+8 mention is only an example. The Chinese prompts are otherwise untouched.
- `backend/scripts/run_parallel_simulation.py`, `run_reddit_simulation.py`, `run_twitter_simulation.py` - `ModelFactory.create(...)` gets `token_counter=` the offline counter (`MIROFISH_TIKTOKEN=1` opts out).
- `README.md` - settings table, `/api/meta`, verdict, `/consumers/` serving, offline token counter.

