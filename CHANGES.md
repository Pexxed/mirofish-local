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
