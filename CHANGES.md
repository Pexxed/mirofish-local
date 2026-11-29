# Changes in this fork (mirofish-local)

MiroFish is licensed under AGPL-3.0. This file records the modifications made
in this fork, as section 5 of the licence asks for prominent notices of changes.

## 2026-11-29 - package F7: findings of the first real runs

### Changed

- Pulse: only people answer the purchase question (individual leaders and the crowd); organisation
  accounts such as a rival company are left out of the sample. A world without any person keeps
  the old behaviour (every leader).
- Crowd names are unique within a world: after generation, a name already used (also by a leader)
  is replaced by rule from the first x last name lists (seeded, no model call).
- Empty feeds: the leaders' system prompt (`world/engine.system_with_note`) and the crowd's
  decision prompt say to write about the product or topic and never mention an empty or quiet feed.

## 2026-11-29 - package F6: the world's report works behind the model proxy

### Changed

- `POST /api/world/<id>/report` no longer runs upstream's report agent. That agent asks the model to
  call tools by writing `<tool_call>` blocks in plain text; a model that is told it has no tools of
  its own (as behind the game's model proxy) refuses instead, and every section became a refusal.
  The planning call also followed the request locale, so the title came out in Chinese.
- New `backend/app/world/report.py`: evidence is gathered by rule (the world's posts and comments,
  its pulses, facts from the local graph search, no model), then one `[task:report_plan]` JSON call
  (2 to 3 sections with search words, English) and one `[task:report_section]` call per section
  that has evidence. A section without evidence is one plain line and costs no call. At most 4
  calls; evidence is wrapped in boundary markers and capped. The report is saved with upstream's
  `ReportManager`, so the report pages read it.
- The report's calls are counted under `report` in the world's `usage.json` (before, they went to
  the simulation folder and were missing from the world's usage).

## 2026-11-29 - package F4a: the world API and the world's process

The continuous world of design note 13.1: a service API to build a world once and advance it a few rounds at a time,
and an OASIS process that stays alive between advances.

### Added

- `backend/app/world/store.py` - world state on disk (`world.json`, `pulses.jsonl`, ...), ids `w_<12 hex>`, the stage machine (`building`, `ready`, `advancing`, `paused`, `failed`), one advance at a time (409), repair of stages a dead process left, validation of the advance body.
- `backend/app/api/world.py` - every route of table 13.1 (create, read, advance, pulses, export, pause, resume, delete, report), registered under `/api/world`; `GET /api/meta` lists the capability `world`.
- `backend/app/world/builder.py` - the build: upstream's ontology generator, graph builder and entity reader, then the population (F4b), the simulation configuration (no model call) and the environment; stages reported as `progress_detail.stage`.
- `backend/app/world/runner.py` - starts the world's process (again after a restart, on the kept database), the IPC to it, new seeds as `seed` episodes, the advance (seeds, process, pulse), `run_state.json` for the upstream pages.
- `backend/app/world/engine.py` - pure helpers of the process: who acts, feeds from the platform database, a crowd decision as OASIS action arguments, counts, the memory note in a system prompt.
- `backend/scripts/run_world.py` - the world's OASIS process: events as Newswire posts, leaders on `LLMAction`, the crowd on `ManualAction`s from `crowd.decide`, round digests and memory notes after every round, the kept database with sign-up only for agents not yet in the user table, IPC commands `advance`, `batch_interview`, `close_env`.
- `backend/scripts/world_restart_check.py` - starts the real service, builds a world, advances, kills the service by port, starts it again, advances again, and prints calls per stage, seconds and the checks.
- Tests: `test_world_api.py`, `test_world_engine.py`, `test_world_process.py` (real OASIS, stub model), `fake_world_process.py` (stand-in process for the API tests).

### Changed

- `backend/app/api/consumer.py` - capability `world`; `backend/tests/test_consumer_api.py` follows.

## 2026-11-29 - package F4b: population, crowd decisions, pulse, memory notes

Modules for the world of the consumer simulation (design note 13.5); the service routes and the world's
process (package F4a) call them. All model calls use `world.llm.chat_json_stage` (stage models and usage of F5).

### Added

- `backend/app/world/population.py` - `build_population(world_dir, graph_entities, requirement, settings) -> Population`: one `[task:segments]` call (5 to 9 segments, shares sum to 1, fallback segments if the answer is unusable), one `[task:leader]` call per opinion leader (individuals first, then organisations; capped by `leaders_max` and the population), the crowd in `[task:crowd]` batches of `crowd_batch` per segment (counts by largest remainder; a seeded rule gives every batch its own age band, gender order, name pools and emphasis, passed as data; rule-based personas fill what the model leaves out so the counts are exact). Writes `population.json` (personas included) and the OASIS profile files (`reddit_profiles.json`, `twitter_profiles.csv` for the enabled platforms) with upstream's own writers; leaders have agent ids 0..L-1, the crowd follows, the "Newswire" account is last (`newswire_id`). `graph_entities`: `EntityNode` objects as `ZepEntityReader` returns them, or dicts with the same keys.
- `backend/app/world/crowd.py` - `decide(batch, action_names, scope_dir=None) -> (decisions, dropped)`: one `[task:decisions]` call per batch (stage `actions`); each persona's feed is labelled with its own agent id only; a decision is kept only if its action is allowed and its post and comment ids are in that persona's own feed (arguments per action are fixed in `ACTION_ARGS`, extra arguments are removed); everything else counts in `dropped` (the caller records it with `usage.record_dropped`).
- `backend/app/world/pulse.py` - `take_pulse(world_dir, round, settings, actions=None, scope_dir=None) -> dict` in the verdict shape plus `round`, `sample`, `method: "pulse"`; stratified sample (one leader at least, segments in proportion, seeded and repeatable), `pulse_batch` personas per `[task:pulse]` call (stage `pulse`), each from its own profile and memory note. The advance's action counts come as the optional keyword `actions`, the design signature having no input for them.
- `backend/app/world/memory.py` - `update_notes(world_dir, round_actions, feeds, round_num=None)`: rule-based, no model, `notes.json` by agent id, at most 400 characters, newest first, deterministic.
- `backend/app/world/settings.py` - the world settings of 13.3 (`MIROFISH_POPULATION`, `_LEADERS_MAX`, `_CROWD_BATCH`, `_ACT_SHARE`, `_PULSE_SAMPLE`, `_PULSE_BATCH`, `MIROFISH_PLATFORMS`), clamped; `backend/app/world/promptkit.py` - marker line, `INPUT_JSON` line, data wrapped in random boundaries and capped; `backend/app/world/llm.py` - `chat_json_stage` / `chat_stage` (package F5).
- `backend/tests/test_world_population.py` - stub model answering per marker, no network.

## 2026-11-29 - package F5: model per stage, usage, graph quality, round digests

### Added

- `backend/app/world/models.py` - stages `extraction`, `personas`, `actions`, `pulse`, `report`; `model_for(stage)` reads `LLM_MODEL_<STAGE>` at every call and falls back to `LLM_MODEL_NAME`; `stage_env()` for child processes. No dependency on the rest of the back end (the simulation scripts import it).
- `backend/app/world/usage.py` - `usage.json` per scope folder (project or simulation): calls, failed, tokens, ms and calls per model, per stage; atomic write under a lock file (threads and processes); `record_dropped()` counts `actions.dropped`; `instrument_model()` counts the OASIS agents' camel model calls.
- `backend/app/world/digests.py` - one plain-text digest per round and platform, queued as an episode marked as simulation material.
- `backend/app/world/graph_stats.py` - nodes, edges, edges per node, isolated nodes, components, edge types.
- `backend/app/api/stats.py` - `GET /api/simulation/<id>/usage`, `GET /api/graph/project/<id>/usage`, `GET /api/graph/<id>/stats`.
- `backend/scripts/stage_support.py` - stage model and usage counting for the simulation scripts.
- `backend/tests/test_stages.py`.

### Changed

- `backend/app/utils/llm_client.py`, `openai_chat_compat.py` - `LLMClient(stage=..., scope_dir=...)` picks the stage's model and counts each call (the scope defaults to the calling thread's, `usage.scope`); `chat_json(on_raw=...)` hands out the raw answer.
- Call sites use their stage: ontology and graph extraction (`extraction`), profile and configuration generation (`personas`), report agent and tools (`report`), verdict (`pulse`), simulation scripts (`actions`).
- `backend/app/local_graph/extract.py` - the extraction prompt demands relations between the listed entities and allows `RELATES_TO` when no listed type fits; with `MIROFISH_GRAPH_DEBUG=1` every raw answer is appended to `graph_extraction_raw.jsonl` in the project folder.
- `backend/scripts/run_*_simulation.py` - model per stage, usage counting, round digests.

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

## 2026-11-28 - package F3: embed mode of the front end

Goal: a host page can show one run (Graph, People, Feed, Report, Talk) in an iframe, read-only,
with a restrained theme. Nothing in `backend/` changed.

### Added

- `frontend/src/embed.js` - embed detection (`?embed=1` or the `/run` path), the in-memory token, and the allow-list of API calls (`checkEmbedRequest`).
- `frontend/src/views/EmbedRun.vue` - route `/run`: five tabs (buttons with `aria-selected`), read-only polling of the run status.
- `frontend/src/components/EmbedVerdict.vue` - verdict strip from `GET /api/consumer/verdict/<sim>` (nothing when there is none).
- `frontend/src/api/consumer.js` - the verdict call.
- `frontend/src/styles/embed.css` - the embed theme (graphite and paper white, system fonts, no gradients, glow or purple), active only under `html.embed`.
- `frontend/src/api/simulation.js`: `interviewAgent` (single interview). `frontend/src/api/report.js`: `getReportSections`, `getReportBySimulation`.
- English strings in `locales/en.json` under the new key `embed`.

### Modified

- `frontend/vite.config.js` - `base: '/consumers/'`; the dev proxy target comes from `VITE_DEV_PROXY_TARGET` (no host or port in the file); the dev server no longer opens a browser.
- `frontend/src/api/index.js` - relative base `/consumers/api` (`VITE_API_BASE_URL` overrides), header `X-Consumer-Token` from the in-memory token, `Accept-Language: en` in embed mode, embed requests checked against the allow-list. Request paths in `frontend/src/api/*.js` lost their `/api` prefix.
- `frontend/src/router/index.js` - history base `/consumers/`, route `/run`, other views loaded lazily, in embed mode every route redirects to `/run`.
- `frontend/src/i18n/index.js` - embed mode forces the English locale and does not read the stored one.
- `frontend/src/main.js`, `frontend/index.html` - embed class and page title; the Google Fonts link was removed (no outside request).
- `frontend/src/components/GraphPanel.vue`, `Step2EnvSetup.vue`, `Step3Simulation.vue`, `Step4Report.vue`, `Step5Interaction.vue` - new prop `embed` (default off, so the original pages behave as before): read-only variants (persona list only; feed that only polls; report read from the report sections; Talk without the report pane, survey and tool cards; graph with a muted node palette and no header tools).
- `README.md` - embed mode in the fork section.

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

### Package F2, follow-up after a real-model run (2026-11-28)

1. **Dead hours.** `backend/scripts/active_agents.py` (new, used by all three `run_*_simulation.py`) holds the agent selection; it is upstream's plus `time_config.min_active_agents` (at least that many agents act every round, topped up from the agents of the hour and then all agents). `simulation_config_generator.py`: `apply_flat_schedule()` (no peak/off-peak hours, multipliers 1, every agent active in all 24 hours, `min_active_agents`) runs after the agent configs are generated when `MIROFISH_FLAT_SCHEDULE` is on (default) and `MIROFISH_ROUNDS` is at most 24; `MIROFISH_MIN_ACTIVE_AGENTS` (default 5).
2. **Completion.** `simulation_runner.py`: `publish_completion_if_finished()` is called by the monitor loop and turns the run status to `completed` as soon as every platform the run was started with has logged `simulation_end`, while the process stays alive in its wait mode (interviews, env-status). With `platform: "parallel"` only the platforms the simulation was created with are marked running (upstream marked both). The graph-memory ingestion barrier is applied before `completed`. A later process exit (close-env, stop) leaves `completed` alone; `stop_simulation` of a completed run with a live process ends the process and keeps `completed`. The simulation subprocess runs with `PYTHONUNBUFFERED=1`. Only `run_parallel_simulation.py` writes `simulation_end`; the single-platform scripts still never report completion (use `platform: "parallel"`).
3. **Report gate.** No change in `api/report.py`: with a `completed` status it already accepts the request; a test covers verdict (interview) -> report -> close-env.
4. **Restart.** `/start` after `/stop` answered 400 "call /prepare first" because `_check_simulation_prepared` always required both `reddit_profiles.json` and `twitter_profiles.csv`; a reddit-only simulation never writes the latter. It now requires the profile files of the enabled platforms only (`api/simulation.py`). A stopped simulation has status `stopped`; `/stop` is idempotent.
5. **Report size.** `report_agent.py`: `interview_agents` (3 model calls plus one per interviewed agent and platform) is only offered with `MIROFISH_REPORT_INTERVIEWS=1` (default off; the tool list, the usage hints and the executor follow); a new tool `simulation_feed` (`services/simulation_feed.py`: the latest posts and comments of the simulation with reaction counts, from the action log, wrapped as data, no model call) is offered unless `MIROFISH_REPORT_FEED=0`; the prompt's "3-5 calls per section" now states the real limits. Worst case with the defaults: 1 (outline) + 2 x (3 tool calls + 1 answer) + 6 sub-query calls (every tool call an `insight_forge`) = 15 model calls (test).
6. **Personas.** `simulation_manager.py`: `is_organisation_type()` (words of the CamelCase type name: newspaper, retailer, institute, media, university ...) and `cap_filtered_entities()` keeps individuals first, then at most `MIROFISH_MAX_ORGANISATIONS` (default 2) organisations to fill what is left; graph order is kept.
7. **Language.** `utils/locale.py`: `localized(zh, en)`, `set_locale(None)` means the default language; the `locale='zh'` defaults of `_monitor_simulation`, the memory updater worker and the graph build worker are gone. `api/simulation.py`: English interview prefix unless the request language is Chinese. `zep_tools.py`: English instruction of the report agent's interview tool (answers start with "Question X:"; the parser accepts both). English default persona text and fallback report titles. The simulation subprocess builds no prompts of its own that were Chinese.

