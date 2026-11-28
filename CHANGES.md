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

