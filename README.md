> **This is `mirofish-local`, a modified fork of [666ghj/MiroFish](https://github.com/666ghj/MiroFish).**
> It replaces Zep Cloud with a graph kept in a local SQLite file, so it runs with no Zep account and
> no data leaves the machine apart from the calls to the LLM endpoint you configure. It is not the
> original project and is not endorsed by its authors. Licence: AGPL-3.0, unchanged (see `LICENSE`).
> Every modification is listed with its date in [`CHANGES.md`](./CHANGES.md); see
> ["What this fork changes"](#what-this-fork-changes) below.

<div align="center">

<img src="./static/image/MiroFish_logo_compressed.jpeg" alt="MiroFish Logo" width="75%"/>

<a href="https://trendshift.io/repositories/16144" target="_blank"><img src="https://trendshift.io/api/badge/repositories/16144" alt="666ghj%2FMiroFish | Trendshift" style="width: 250px; height: 55px;" width="250" height="55"/></a>

简洁通用的群体智能引擎，预测万物
</br>
<em>A Simple and Universal Swarm Intelligence Engine, Predicting Anything</em>

<a href="https://www.shanda.com/" target="_blank"><img src="./static/image/shanda_logo.png" alt="666ghj%2FMiroFish | Shanda" height="40"/></a>

[![GitHub Stars](https://img.shields.io/github/stars/666ghj/MiroFish?style=flat-square&color=DAA520)](https://github.com/666ghj/MiroFish/stargazers)
[![GitHub Watchers](https://img.shields.io/github/watchers/666ghj/MiroFish?style=flat-square)](https://github.com/666ghj/MiroFish/watchers)
[![GitHub Forks](https://img.shields.io/github/forks/666ghj/MiroFish?style=flat-square)](https://github.com/666ghj/MiroFish/network)
[![Docker](https://img.shields.io/badge/Docker-Build-2496ED?style=flat-square&logo=docker&logoColor=white)](https://hub.docker.com/)
[![Ask DeepWiki](https://deepwiki.com/badge.svg)](https://deepwiki.com/666ghj/MiroFish)

[![Discord](https://img.shields.io/badge/Discord-Join-5865F2?style=flat-square&logo=discord&logoColor=white)](http://discord.gg/ePf5aPaHnA)
[![X](https://img.shields.io/badge/X-Follow-000000?style=flat-square&logo=x&logoColor=white)](https://x.com/mirofish_ai)
[![Instagram](https://img.shields.io/badge/Instagram-Follow-E4405F?style=flat-square&logo=instagram&logoColor=white)](https://www.instagram.com/mirofish_ai/)

[English](./README.md) | [中文文档](./README-ZH.md)

</div>

## ⚡ Overview

**MiroFish** is a next-generation AI prediction engine powered by multi-agent technology. By extracting seed information from the real world (such as breaking news, policy drafts, or financial signals), it automatically constructs a high-fidelity parallel digital world. Within this space, thousands of intelligent agents with independent personalities, long-term memory, and behavioral logic freely interact and undergo social evolution. You can inject variables dynamically from a "God's-eye view" to precisely deduce future trajectories — **rehearse the future in a digital sandbox, and win decisions after countless simulations**.

> You only need to: Upload seed materials (data analysis reports or interesting novel stories) and describe your prediction requirements in natural language</br>
> MiroFish will return: A detailed prediction report and a deeply interactive high-fidelity digital world

### Our Vision

MiroFish is dedicated to creating a swarm intelligence mirror that maps reality. By capturing the collective emergence triggered by individual interactions, we break through the limitations of traditional prediction:

- **At the Macro Level**: We are a rehearsal laboratory for decision-makers, allowing policies and public relations to be tested at zero risk
- **At the Micro Level**: We are a creative sandbox for individual users — whether deducing novel endings or exploring imaginative scenarios, everything can be fun, playful, and accessible

From serious predictions to playful simulations, we let every "what if" see its outcome, making it possible to predict anything.

## 🌐 Live Demo

Welcome to visit our online demo environment and experience a prediction simulation on trending public opinion events we've prepared for you: [mirofish-live-demo](https://666ghj.github.io/mirofish-demo/)

## 📸 Screenshots

<div align="center">
<table>
<tr>
<td><img src="./static/image/Screenshot/运行截图1.png" alt="Screenshot 1" width="100%"/></td>
<td><img src="./static/image/Screenshot/运行截图2.png" alt="Screenshot 2" width="100%"/></td>
</tr>
<tr>
<td><img src="./static/image/Screenshot/运行截图3.png" alt="Screenshot 3" width="100%"/></td>
<td><img src="./static/image/Screenshot/运行截图4.png" alt="Screenshot 4" width="100%"/></td>
</tr>
<tr>
<td><img src="./static/image/Screenshot/运行截图5.png" alt="Screenshot 5" width="100%"/></td>
<td><img src="./static/image/Screenshot/运行截图6.png" alt="Screenshot 6" width="100%"/></td>
</tr>
</table>
</div>

## 🎬 Demo Videos

### 1. Wuhan University Public Opinion Simulation + MiroFish Project Introduction

<div align="center">
<a href="https://www.bilibili.com/video/BV1VYBsBHEMY/" target="_blank"><img src="./static/image/武大模拟演示封面.png" alt="MiroFish Demo Video" width="75%"/></a>

Click the image to watch the complete demo video for prediction using BettaFish-generated "Wuhan University Public Opinion Report"
</div>

### 2. Dream of the Red Chamber Lost Ending Simulation

<div align="center">
<a href="https://www.bilibili.com/video/BV1cPk3BBExq" target="_blank"><img src="./static/image/红楼梦模拟推演封面.jpg" alt="MiroFish Demo Video" width="75%"/></a>

Click the image to watch MiroFish's deep prediction of the lost ending based on hundreds of thousands of words from the first 80 chapters of "Dream of the Red Chamber"
</div>

> **Financial Prediction**, **Political News Prediction** and more examples coming soon...

## 🔄 Workflow

1. **Graph Building**: Seed extraction & Individual/collective memory injection & GraphRAG construction
2. **Environment Setup**: Entity relationship extraction & Persona generation & Agent configuration injection
3. **Simulation**: Dual-platform parallel simulation & Auto-parse prediction requirements & Dynamic temporal memory updates
4. **Report Generation**: ReportAgent with rich toolset for deep interaction with post-simulation environment
5. **Deep Interaction**: Chat with any agent in the simulated world & Interact with ReportAgent

## 🚀 Quick Start

### Option 1: Source Code Deployment (Recommended)

#### Prerequisites

| Tool | Version | Description | Check Installation |
|------|---------|-------------|-------------------|
| **Node.js** | 18+ | Frontend runtime, includes npm | `node -v` |
| **Python** | ≥3.11, ≤3.12 | Backend runtime | `python --version` |
| **uv** | Latest | Python package manager | `uv --version` |

#### 1. Configure Environment Variables

```bash
# Copy the example configuration file
cp .env.example .env

# Edit the .env file and fill in the required API keys
```

**Required Environment Variables:**

```env
# LLM API Configuration (supports any LLM API with OpenAI SDK format)
# Recommended: Alibaba Qwen-plus model via Bailian Platform: https://bailian.console.aliyun.com/
# High consumption, try simulations with fewer than 40 rounds first
LLM_API_KEY=your_api_key
LLM_BASE_URL=https://dashscope.aliyuncs.com/compatible-mode/v1
LLM_MODEL_NAME=qwen-plus

# Zep Cloud Configuration
# Free monthly quota is sufficient for simple usage: https://app.getzep.com/
ZEP_API_KEY=your_zep_api_key
```

#### 2. Install Dependencies

```bash
# One-click installation of all dependencies (root + frontend + backend)
npm run setup:all
```

Or install step by step:

```bash
# Install Node dependencies (root + frontend)
npm run setup

# Install Python dependencies (backend, auto-creates virtual environment)
npm run setup:backend
```

#### 3. Start Services

```bash
# Start both frontend and backend (run from project root)
npm run dev
```

**Service URLs:**
- Frontend: `http://localhost:3000`
- Backend API: `http://localhost:5001`

**Start Individually:**

```bash
npm run backend   # Start backend only
npm run frontend  # Start frontend only
```

### Option 2: Docker Deployment

```bash
# 1. Configure environment variables (same as source deployment)
cp .env.example .env

# 2. Pull image and start
docker compose up -d
```

Reads `.env` from root directory by default, maps ports `3000 (frontend) / 5001 (backend)`

> Mirror address for faster pulling is provided as comments in `docker-compose.yml`, replace if needed.

## 📬 Join the Conversation

<div align="center">
<img src="./static/image/QQ群.png" alt="QQ Group" width="60%"/>
</div>

&nbsp;

The MiroFish team is recruiting full-time/internship positions. If you're interested in multi-agent simulation and LLM applications, feel free to send your resume to: **mirofish@shanda.com**

## 📄 Acknowledgments

**MiroFish has received strategic support and incubation from Shanda Group!**

MiroFish's simulation engine is powered by **[OASIS (Open Agent Social Interaction Simulations)](https://github.com/camel-ai/oasis)**, We sincerely thank the CAMEL-AI team for their open-source contributions!

## 📈 Project Statistics

<a href="https://github.com/666ghj/MiroFish">
 <picture>
   <source media="(prefers-color-scheme: dark)" srcset="static/image/star-history-dark.svg" />
   <source media="(prefers-color-scheme: light)" srcset="static/image/star-history-light.svg" />
   <img alt="666ghj/MiroFish Star History Chart" src="static/image/star-history-light.svg" />
 </picture>
</a>

## What this fork changes

- **No Zep Cloud.** `backend/app/local_graph/` stores graphs, episodes, nodes and edges in
  `backend/uploads/local_graph.sqlite3` and offers the same calls the back end used from the Zep
  SDK. Entities and relations are extracted by the LLM you configure (`LLM_BASE_URL`,
  `LLM_API_KEY`, `LLM_MODEL_NAME`), one call per text chunk. `ZEP_API_KEY` is not needed and the
  `zep-cloud` package is no longer a dependency.
- **Binds to 127.0.0.1 by default** (`FLASK_HOST`), not to every interface; the default port is now 5841
  (`FLASK_PORT`). The Docker files and the front end's dev proxy of the original still assume the old
  behaviour (they are unchanged); set `FLASK_HOST=0.0.0.0` and `FLASK_PORT=5001` inside a container.
- **Graph build settings** (environment): `MIROFISH_CHUNK_SIZE` (characters per text chunk, default
  1800; upstream used 500) and `MIROFISH_MAX_FAILED_CHUNKS` (share of chunks whose extraction may
  fail while the build still completes, default 0.25; the task message says how many failed).
  `LOCAL_GRAPH_WORKERS` (extraction threads, default 3) and `LOCAL_GRAPH_CLAIM_LEASE_SECONDS`
  (default 900; a running extraction renews its claim) are also available.
- **What the local graph does not do** that Zep does: no temporal invalidation of facts, no
  reranking (search is bm25 over SQLite FTS5 with a substring fallback), entities are merged by
  exact name only, and entity summaries are the extraction model's own sentences.
- The Zep-specific validation script and tests of the original are kept in the tree but do not run.
- **Embed mode** (front end). `/consumers/run?embed=1&token=<t>&project=<project_id>&sim=<simulation_id>&report=<report_id>&tab=graph|people|feed|report|talk`
  shows one run in five tabs (Graph, People, Feed, Report, Talk) so a host page can put it in an
  iframe. `tab` defaults to `graph`; `report` may be left out (it is looked up through the simulation).
  The page is read-only: no home page, history, language switcher, upload, or any button that
  creates, prepares, starts, stops, generates, deletes or downloads. The only writes are the two
  chat calls of the Talk tab (`POST /api/simulation/interview` for one agent, `POST /api/report/chat`),
  with the input capped at 500 characters and at most the last 10 history entries. The front end is
  built with base `/consumers/` and calls the API at the relative path `/consumers/api` (override
  with `VITE_API_BASE_URL`, which then replaces that whole base, including `/api`). The `token` is
  read once from the page URL, kept in memory, and sent on every API call as header
  `X-Consumer-Token` together with `Accept-Language: en`; the fork itself never checks it. The
  theme is graphite and paper white with one muted teal accent, system fonts, English only, no
  gradients, glow or purple. A small "Verdict" strip shows `GET /api/consumer/verdict/<sim>` when
  the service has one. Normal (non-embed) pages are unchanged apart from the base path; the web-font
  link of the original was removed so the page makes no outside request.

- **Run settings** (environment; invalid values fall back to the default; `GET /api/meta` reports the
  effective values). Defaults are small, for a quick run:

  | Variable | Default | Effect |
  |---|---|---|
  | `MIROFISH_ROUNDS` | 3 | Upper limit of simulation rounds. `max_rounds` in `/api/simulation/start` can only lower it; without it the limit applies. |
  | `MIROFISH_MAX_PERSONAS` | 8 | `prepare` keeps the first N entities (graph order); the verdict asks at most N personas. |
  | `MIROFISH_PLATFORMS` | `reddit` | `reddit`, `twitter` or both (comma separated). Used by the verdict and reported to clients; one platform halves the model calls. |
  | `MIROFISH_REPORT_SECTIONS` | 2 | Report outline has at most this many sections (upstream: 2 to 5). |
  | `MIROFISH_REPORT_TOOL_CALLS` | 3 | Tool calls per report section. Upstream also wants at least 3 calls before it accepts a section; the minimum is lowered to this setting when it is smaller. |
  | `MIROFISH_LANGUAGE` | `en` | Language used when a request has no known `Accept-Language`, and in background threads (upstream: `zh`). Only `en` and `zh` have message files. |
  | `MIROFISH_CHUNK_SIZE`, `MIROFISH_MAX_FAILED_CHUNKS` | 1800, 0.25 | See above. |
  | `MIROFISH_FLAT_SCHEDULE`, `MIROFISH_MIN_ACTIVE_AGENTS` | on, 5 | For runs of at most 24 rounds every simulated hour is active, every agent is active all day and at least N agents act per round (otherwise the generated daily rhythm can leave the first hours empty and no model is called). |
  | `MIROFISH_MAX_ORGANISATIONS` | 2 | When `MIROFISH_MAX_PERSONAS` cuts, individuals come first; at most this many organisations (newspaper, retailer, institute ...) fill the rest. |
  | `MIROFISH_REPORT_FEED`, `MIROFISH_REPORT_INTERVIEWS` | on, off | The report agent gets the posts and comments of the simulation as a tool (no model call); its interview tool costs many model calls and is off. With the defaults a report needs at most 15 model calls. |
  | `FLASK_HOST`, `FLASK_PORT` | `127.0.0.1`, 5841 | Address of the service (upstream port: 5001). Debug is off unless `FLASK_DEBUG=true`. |
  | `MIROFISH_STATIC_DIR` | `frontend/dist` | Built front end; a relative value is resolved against the repository root. |

  The default activity hours when the model gives none are a plain day and evening rhythm (quiet 0 to 5,
  morning 6 to 8, day 9 to 18, evening peak 19 to 22), read as the audience's local hours; the two time
  prompts say that the UTC+8 example in them is only an example.
- **`GET /api/meta`** answers `{service: "mirofish-local", api: 1, version, commit, capabilities, settings}`
  (`version` from `backend/pyproject.toml`, `commit` the short git hash or `unknown`; capabilities
  `local_graph`, `verdict`, `run_settings`, plus `embed` when the built front end exists).
- **Verdict.** `POST /api/consumer/verdict {simulation_id}` returns `{verdict}` when `verdict.json` is
  already stored in the simulation's folder, otherwise starts a background task and returns `{task_id}`
  (poll `GET /api/graph/task/<task_id>`; `result` is the verdict). `GET /api/consumer/verdict/<simulation_id>`
  returns the stored verdict or 404. Every persona gets one fixed English question and must answer with a
  JSON object with the keys `intent` (0 to 10), `feeling` (-2 to 2), `reason`, `topics`. If the simulation
  process is still waiting for commands (the run status turns `completed` as soon as every enabled platform has finished its rounds, the process stays up until `close-env`; start with `platform: "parallel"`) the question goes out as one batch interview (first of
  `MIROFISH_PLATFORMS`); otherwise, or if the interview fails, each persona gets one model call built from
  its stored profile and up to 3,000 characters of the project's text, both marked as data. Replies are
  parsed tolerantly and checked (out-of-range numbers become `null`; an answer with both numbers `null`
  does not count in `answered`). `actions` are counted from the simulation's action log: posts =
  create_post + quote_post, comments = create_comment, likes = like_post + like_comment, dislikes =
  dislike_post + dislike_comment, reposts = repost, total = all logged actions except do_nothing (failed
  actions are not counted).
- **Front end under `/consumers/`.** Flask serves the built front end from `MIROFISH_STATIC_DIR` under
  `/consumers/` (assets under `/consumers/assets/`; other paths fall back to `index.html`), and `GET /`
  redirects there. Without a build `/consumers/` answers 404 with a short message and the API keeps
  working. Every `/api/*` route also answers under `/consumers/api/*`. CORS allows only
  `http://127.0.0.1:<port>` and `http://localhost:<port>`.
- **Offline token counter.** The simulation scripts give camel a character-based token counter
  (`backend/scripts/offline_token_counter.py`, characters / 4) instead of letting camel download a
  tiktoken encoding on first use. Set `MIROFISH_TIKTOKEN=1` to get upstream's behaviour back. The
  simulation process also runs with `HF_HUB_OFFLINE=1`, `TRANSFORMERS_OFFLINE=1` and telemetry
  switched off (`DO_NOT_TRACK=1`, no `AGENTOPS_API_KEY`); `MIROFISH_ALLOW_DOWNLOADS=1` removes that.
  Note that OASIS's default Twitter recommender needs the `Twitter/twhin-bert-base` model, which is only
  available offline when it is already in the local Hugging Face cache; the Reddit platform needs no model download.

- **Model per stage** (environment). `LLM_MODEL_EXTRACTION` (ontology, graph extraction, digests),
  `LLM_MODEL_PERSONAS` (profiles, simulation configuration, population), `LLM_MODEL_ACTIONS` (the
  simulated agents), `LLM_MODEL_PULSE` (verdict, pulse), `LLM_MODEL_REPORT` (report agent and chat). Each
  falls back to `LLM_MODEL_NAME`; the value is sent as the request's `model`. They are read at every
  call; the simulation process inherits them.
- **Usage per stage.** Every model call is counted in `usage.json` of the project folder (extraction)
  or the simulation folder (everything else): `{<stage>: {calls, failed, input_tokens, output_tokens, ms,
  by_model: {<model>: calls}}}`; `actions` also has `dropped` (invalid batched decisions, 0 if none). Read it
  with `GET /api/simulation/<simulation_id>/usage` and `GET /api/graph/project/<project_id>/usage`
  (`{simulation_id|project_id, usage}`; 404 for an unknown or malformed id). Tokens come from the
  provider's `usage`; an answer without it counts as a call with 0 tokens.
- **Graph quality.** `GET /api/graph/<graph_id>/stats` answers nodes, edges, `edges_per_node`,
  `isolated_nodes` / `isolated_share`, `components`, `largest_component` and `edge_types`. The extraction
  prompt asks for relations between the entities it lists and accepts `RELATES_TO` when no listed type fits.
- **Round digests.** After each round of each platform the simulation queues one text episode
  ("Round N on <platform>: Ann posted: ... | Bob commented on ...", at most 3,000 characters) in the
  simulation's graph, marked `simulation material` in its source description and metadata. A round without
  a post or comment makes none. `MIROFISH_ROUND_DIGESTS=0` switches it off.
- **Debug dump.** `MIROFISH_GRAPH_DEBUG=1` appends every raw extraction answer (before any cleaning) to
  `graph_extraction_raw.jsonl` in the project folder, one JSON line per attempt. Off by default; the file
  holds model output about your documents, so keep it local.

- **World building blocks** (`backend/app/world/`, used by the world service). `population.py` builds a
  population from the graph: 5 to 9 consumer segments (one model call), the graph's named individuals and
  organisations as opinion leaders (one call each, at most `MIROFISH_LEADERS_MAX`, default 8) and a crowd
  generated in batches of `MIROFISH_CROWD_BATCH` (default 8) personas per call, up to `MIROFISH_POPULATION`
  (default 30) in all; it writes `population.json` and the OASIS profile files (leaders first, the crowd
  after, a "Newswire" news account last). `crowd.py` turns one model call into one action per persona of a
  batch and drops anything invalid (unknown action, an id that is not in that persona's own feed); drops are
  counted in `usage.actions.dropped`. `pulse.py` asks a stratified sample (`MIROFISH_PULSE_SAMPLE`, default 12,
  `MIROFISH_PULSE_BATCH` personas per call, default 6) the verdict's question; `memory.py` keeps a note of at
  most 400 characters per persona by rule. `MIROFISH_ACT_SHARE` (default 0.10) is the share of the crowd that acts
  per round. Persona texts, feeds and notes are given to the model as data between random markers and capped.

- **The world API** (package F4a; `backend/app/api/world.py`, `backend/app/world/`). A continuous world per
  company: built once, then advanced a few rounds at a time. All answers use the usual envelope
  (`{success, data}` / `{success: false, error}`); tasks are polled with `GET /api/graph/task/<task_id>`.

  | Call | Sends | Answers (`data`) |
  |---|---|---|
  | `POST /api/world` (multipart) | `files` (1 to 3 `.md`), `requirement`, `name`, `settings` (JSON string) | `world_id` (`w_<12 hex>`), `task_id`; the task's `progress_detail.stage` is `ontology`, `graph`, `population`, `config`, `environment` |
  | `GET /api/world/<id>` | | `stage` (`building`, `ready`, `advancing`, `paused`, `failed`), `round`, `population {total, leaders, crowd, segments}`, `ids {project_id, graph_id, simulation_id}`, `last_pulse`, `usage` (calls and tokens per stage), `error`, `pause_pending` |
  | `POST /api/world/<id>/advance` | `{rounds: 1..5, seeds: [{name, text}], events: [{kind, text}]}` | `task_id`; 400 for a bad body (at most 5 events of kind `news`, `rival`, `price`, `crisis`, `viral`, 500 characters each; at most 2 seeds of 6,000 characters), 409 while an advance runs, the world is paused, building or failed |
  | `GET /api/world/<id>/pulses` | | `pulses`, oldest first |
  | `GET /api/world/<id>/export` | | graph (nodes, edges, stats), population, actions with their text (newest 10,000), pulses, usage, report id |
  | `POST /api/world/<id>/pause`, `/resume` | | `stage` (a pause during an advance waits for it: `pause_pending`) |
  | `DELETE /api/world/<id>` | | `deleted: true`; stops the process, removes the folder, graph, project and the simulation link |
  | `POST /api/world/<id>/report` | | `task_id`, `report_id`: a short English report of the world (`world/report.py`), only when asked: evidence gathered by rule (the world's posts and comments, its pulses, local graph search), then one planning call and one writing call per section (2 to 3 sections, at most 4 calls, counted under `report` in the world's usage); a section without evidence is one plain line. Upstream's report agent stays for the upstream routes |

  A world lives in `backend/uploads/worlds/<world_id>/` (`MIROFISH_WORLDS_DIR` moves it): `world.json`,
  `population.json`, `notes.json`, `pulses.jsonl`, `usage.json` and `simulation/` (profiles, configuration, the
  platform database `reddit_simulation.db`, logs); `uploads/simulations/<simulation_id>` is a link to that folder
  so the upstream routes and the embed pages see the world. World settings (`settings` of `POST /api/world`, the
  environment gives the defaults): `population` (`MIROFISH_POPULATION`, 30), `leaders_max` (8), `crowd_batch` (8),
  `act_share` (0.10), `pulse_sample` (12), `pulse_batch` (6), `platforms` (`MIROFISH_PLATFORMS`; the world's process
  runs Reddit only, the stored list is always `["reddit"]`), `seed`. Other variables: `MIROFISH_WORLD_START_TIMEOUT`
  (180 s), `MIROFISH_WORLD_ADVANCE_TIMEOUT` (3600 s), `MIROFISH_WORLD_SEED_WAIT` (300 s).

  An advance: new seeds are extracted into the same graph (episodes marked `seed`, waited for); each event becomes a
  post of the Newswire account before the first round; per round the leaders act through the engine's own
  `LLMAction` path with their activity level (at least one leader acts), `act_share` of the crowd acts through one
  `crowd.decide` call per `crowd_batch` personas, turned into `ManualAction`s in the same `env.step`; then the round
  digest goes into the graph and the memory notes are updated; after the last round a pulse is taken. The world's
  process (`backend/scripts/run_world.py`) stays alive between advances in the upstream IPC wait mode (commands
  `advance`, `batch_interview`, `close_env`/`close`).

  **After a restart of the service** the world is loaded on the next call; a stage left as `building` becomes
  `failed`, a stage left as `advancing` becomes `ready` with the error "interrupted by a restart". The next advance
  starts the process again on the **kept platform database**. OASIS has no call to reopen a database, but its
  `Platform` opens an existing file (creating the tables fails with "already exists", which OASIS prints and ignores);
  `env.reset()` would sign every agent up again, so the world's process starts the platform itself and signs up only
  the agents that are not in the `user` table. Lost on a restart: each agent's in-process chat memory (replaced by the
  persona memory note in its system prompt, applied at the start of every advance), the recommender's in-memory state
  (rebuilt from the tables), the sandbox clock (restarts from now; old rows keep their times). A process that dies in
  the middle of an advance fails that task (the world stays `ready`, the round count is not raised) and the next advance
  starts a new one; rows the lost advance wrote stay in the database. When the service stops, the world's process is
  stopped with it (and leaves by itself when its parent is gone).
  `backend/scripts/world_restart_check.py` runs this whole story against a stub model.

The source of this modified version is this repository. If you run it as a network service for
others, AGPL-3.0 section 13 asks you to offer them its source.
