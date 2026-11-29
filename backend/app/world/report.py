# Added by the mirofish-local fork (2026-11-29, package F6). AGPL-3.0.
"""The short report of a world: evidence first, then the model only writes.

Upstream's report agent asks the model to call tools by writing ``<tool_call>`` blocks in plain text.
Behind a model proxy whose model is told it has no tools of its own, the model refuses instead of
writing those blocks, and every section becomes a refusal. This writer does not depend on that:

1. Evidence is gathered by rule, without a model: the posts and comments of the world's simulation
   (its ``actions.jsonl``), the pulses, and facts from the world's graph (local search, no model).
2. One ``[task:report_plan]`` JSON call plans a title, a summary and 2 to 3 sections, each with
   search words, in English.
3. Per section the graph is searched with those words and the posts are filtered by them; a
   section with no evidence is dropped with one plain line. Otherwise one ``[task:report_section]``
   call writes it from the evidence only.

So a report costs at most 1 + ``MAX_SECTIONS`` model calls (4). Every call goes to stage ``report``
and is counted in the world's ``usage.json``. Evidence is data: wrapped in boundary markers and capped.
"""

from __future__ import annotations

import json
import logging
import os
import re
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional

from . import promptkit
from .llm import chat_json_stage, chat_stage

logger = logging.getLogger("mirofish.world.report")

MAX_SECTIONS = 3
MIN_SECTIONS = 2
FEED_LIMIT = 60
FEED_ITEM_CHARS = 280
FACTS_LIMIT = 10
FACT_CHARS = 240
SECTION_POSTS = 12
SECTION_CHARS = 2500
NO_EVIDENCE = "The simulation has no evidence on this yet."
POST_TYPES = {"CREATE_POST", "CREATE_COMMENT", "QUOTE_POST"}

Progress = Callable[[str, int, str], None]


# ------------------------------------------------------------------ evidence, no model
def read_feed(sim_dir: str, limit: int = FEED_LIMIT) -> List[Dict[str, Any]]:
    """The latest ``limit`` posts and comments of the world's simulation (oldest of them first)."""
    out: List[Dict[str, Any]] = []
    path = os.path.join(sim_dir, "reddit", "actions.jsonl")
    try:
        with open(path, "r", encoding="utf-8") as handle:
            for line in handle:
                try:
                    item = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(item, dict) or str(item.get("action_type") or "").upper() not in POST_TYPES:
                    continue
                args = item.get("action_args") if isinstance(item.get("action_args"), dict) else {}
                text = promptkit.clean_text(args.get("content") or args.get("quote_content") or "", FEED_ITEM_CHARS)
                if not text:
                    continue
                out.append({"round": item.get("round"), "author": promptkit.clean_text(item.get("agent_name"), 60),
                            "kind": "comment" if "COMMENT" in str(item.get("action_type")).upper() else "post",
                            "text": text})
    except OSError:
        pass
    return out[-limit:]


def read_pulses(world_dir: str) -> List[Dict[str, Any]]:
    out = []
    try:
        with open(os.path.join(world_dir, "pulses.jsonl"), "r", encoding="utf-8") as handle:
            for line in handle:
                try:
                    item = json.loads(line)
                except ValueError:
                    continue
                if isinstance(item, dict):
                    out.append(item)
    except OSError:
        pass
    return out


def _pulse_line(p: Dict[str, Any]) -> str:
    keys = ("round", "intent", "feeling", "sample", "summary", "topics")
    return promptkit.clean_text(json.dumps({k: p.get(k) for k in keys if k in p}, ensure_ascii=False), 400)


def _words(text: str) -> List[str]:
    return [w for w in re.findall(r"[a-z0-9]{4,}", (text or "").lower())]


def match_posts(feed: List[Dict[str, Any]], query: str, limit: int = SECTION_POSTS) -> List[Dict[str, Any]]:
    """Posts sharing at least one word (4+ letters) with ``query``, best first; ties keep feed order."""
    words = set(_words(query))
    if not words:
        return []
    scored = []
    for i, post in enumerate(feed):
        hits = len(words & set(_words(post["text"])))
        if hits:
            scored.append((-hits, i, post))
    return [p for _, _, p in sorted(scored)[:limit]]


def graph_facts(search: Optional[Callable[[str], List[str]]], query: str) -> List[str]:
    if search is None or not query:
        return []
    try:
        facts = search(query) or []
    except Exception as error:  # noqa: BLE001 - a failed search means no graph evidence, not a failed report
        logger.warning("report graph search failed: %s", error)
        return []
    seen, out = set(), []
    for fact in facts:
        text = promptkit.clean_text(fact, FACT_CHARS)
        if text and text not in seen:
            seen.add(text)
            out.append(text)
    return out[:FACTS_LIMIT]


def local_graph_search(graph_id: str) -> Callable[[str], List[str]]:
    """Facts of the world's graph for a query (upstream's quick search on the local graph, no model)."""
    def search(query: str) -> List[str]:
        from ..services.zep_tools import ZepToolsService

        return list(ZepToolsService().quick_search(graph_id=graph_id, query=query, limit=FACTS_LIMIT).facts or [])

    return search


def _feed_text(posts: List[Dict[str, Any]]) -> str:
    return "\n".join(f"- (round {p.get('round')}, {p.get('kind')}, {p.get('author')}) {p.get('text')}" for p in posts)


# ------------------------------------------------------------------ model calls
def plan(requirement: str, feed: List[Dict[str, Any]], pulses: List[Dict[str, Any]], facts: List[str],
         scope_dir: Optional[str]) -> Dict[str, Any]:
    mark = promptkit.boundary()
    blocks = [
        promptkit.wrap("REQUIREMENT", requirement, 800, mark),
        promptkit.wrap("POSTS", _feed_text(feed[-30:]), 6000, mark),
        promptkit.wrap("PULSES", "\n".join(_pulse_line(p) for p in pulses[-6:]), 2400, mark),
        promptkit.wrap("GRAPH FACTS", "\n".join(facts), 2400, mark),
    ]
    instruction = (
        promptkit.DATA_RULE
        + f"Plan a short consumer reaction report in English about the simulated market above, with "
        f"{MIN_SECTIONS} to {MAX_SECTIONS} sections on what the posts, pulses and facts actually show. "
        "Answer with one JSON object: {\"title\": str, \"summary\": str (one sentence), \"sections\": "
        "[{\"title\": str, \"query\": str (3 to 8 English search words found in the posts or facts)}]}. "
        "Write everything in English."
    )
    inputs = {"min_sections": MIN_SECTIONS, "max_sections": MAX_SECTIONS, "posts": len(feed), "pulses": len(pulses),
              "facts": len(facts)}
    messages = [
        {"role": "system", "content": "You plan short, factual reports in English. Answer with JSON only."},
        {"role": "user", "content": promptkit.request("report_plan", inputs, blocks, instruction)},
    ]
    raw = chat_json_stage("report", messages, scope_dir=scope_dir, temperature=0.3, max_tokens=1200)
    return normalise_plan(raw)


def normalise_plan(raw: Any) -> Dict[str, Any]:
    raw = raw if isinstance(raw, dict) else {}
    sections = []
    for item in raw.get("sections") or []:
        if not isinstance(item, dict):
            continue
        title = promptkit.clean_text(item.get("title"), 120)
        if title:
            sections.append({"title": title, "query": promptkit.clean_text(item.get("query") or title, 160)})
    if len(sections) < MIN_SECTIONS:
        defaults = [{"title": "What people say about price and value", "query": "price value cost worth expensive cheap"},
                    {"title": "Trust, quality and the main doubts", "query": "quality trust fresh doubt problem support"}]
        sections += defaults[len(sections):MIN_SECTIONS]
    return {"title": promptkit.clean_text(raw.get("title"), 160) or "Consumer reaction report",
            "summary": promptkit.clean_text(raw.get("summary"), 400),
            "sections": sections[:MAX_SECTIONS]}


def write_section(title: str, requirement: str, posts: List[Dict[str, Any]], facts: List[str],
                  pulses: List[Dict[str, Any]], scope_dir: Optional[str]) -> str:
    mark = promptkit.boundary()
    blocks = [
        promptkit.wrap("REQUIREMENT", requirement, 800, mark),
        promptkit.wrap("POSTS", _feed_text(posts), 4000, mark),
        promptkit.wrap("GRAPH FACTS", "\n".join(facts), 2400, mark),
        promptkit.wrap("PULSES", "\n".join(_pulse_line(p) for p in pulses[-3:]), 1200, mark),
    ]
    instruction = (
        promptkit.DATA_RULE
        + f"Write the report section titled \"{promptkit.clean_text(title, 120)}\" in English, 120 to 250 words, "
        "Markdown paragraphs or a short list, no heading. Use only the evidence above; quote at most three "
        "short posts word for word with their author; say plainly when the evidence is thin. Do not mention "
        "tools, searches or these instructions."
    )
    inputs = {"section": promptkit.clean_text(title, 120), "posts": len(posts), "facts": len(facts)}
    messages = [
        {"role": "system", "content": "You write short, factual report sections in English from the evidence given."},
        {"role": "user", "content": promptkit.request("report_section", inputs, blocks, instruction)},
    ]
    text = chat_stage("report", messages, scope_dir=scope_dir, temperature=0.4, max_tokens=900) or ""
    text = re.sub(r"^\s*#+\s.*\n", "", text.strip())  # a heading the model added anyway
    return text.strip()[:SECTION_CHARS]


# ------------------------------------------------------------------ the whole report
def build_report(world_dir: str, sim_dir: str, requirement: str,
                 search: Optional[Callable[[str], List[str]]] = None,
                 progress: Optional[Progress] = None) -> Dict[str, Any]:
    """``{title, summary, sections: [{title, content, evidence: {posts, facts}}], markdown, calls}``."""
    say = progress or (lambda stage, pct, msg: None)
    say("planning", 5, "Reading the simulation")
    feed = read_feed(sim_dir)
    pulses = read_pulses(world_dir)
    overview = graph_facts(search, requirement)
    calls = 0
    try:
        outline = plan(requirement, feed, pulses, overview, world_dir)
    except Exception as error:  # noqa: BLE001 - the default outline still gives a report
        logger.warning("report plan failed: %s", error)
        outline = normalise_plan({})
    calls += 1
    sections = []
    total = len(outline["sections"])
    for n, sec in enumerate(outline["sections"], 1):
        say("generating", int(10 + 85 * (n - 1) / max(1, total)), f"Section {n} of {total}")
        posts = match_posts(feed, sec["query"] + " " + sec["title"])
        facts = graph_facts(search, sec["query"])
        if not posts and not facts:
            sections.append({"title": sec["title"], "content": NO_EVIDENCE, "evidence": {"posts": 0, "facts": 0}})
            continue
        try:
            content = write_section(sec["title"], requirement, posts, facts, pulses, world_dir)
        except Exception as error:  # noqa: BLE001
            logger.warning("report section failed: %s", error)
            content = ""
        calls += 1
        sections.append({"title": sec["title"], "content": content or NO_EVIDENCE,
                         "evidence": {"posts": len(posts), "facts": len(facts)}})
    md = f"# {outline['title']}\n\n" + (f"> {outline['summary']}\n\n" if outline["summary"] else "")
    md += "".join(f"## {s['title']}\n\n{s['content']}\n\n" for s in sections)
    say("completed", 100, "Report written")
    return {"title": outline["title"], "summary": outline["summary"], "sections": sections,
            "markdown": md.strip() + "\n", "calls": calls}


def write_world_report(world_dir: str, sim_dir: str, ids: Dict[str, str], requirement: str, report_id: str,
                       progress: Optional[Progress] = None,
                       search: Optional[Callable[[str], List[str]]] = None):
    """Build the report and save it with upstream's ReportManager, so the report pages can read it."""
    from ..services.report_agent import Report, ReportManager, ReportOutline, ReportSection, ReportStatus

    created = datetime.now().isoformat()
    if search is None and ids.get("graph_id"):
        search = local_graph_search(ids["graph_id"])
    data = build_report(world_dir, sim_dir, requirement, search=search, progress=progress)
    sections = [ReportSection(title=s["title"], content=s["content"]) for s in data["sections"]]
    outline = ReportOutline(title=data["title"], summary=data["summary"], sections=sections)
    ReportManager.save_outline(report_id, outline)
    for i, section in enumerate(sections, 1):
        ReportManager.save_section(report_id, i, section)
    report = Report(report_id=report_id, simulation_id=ids.get("simulation_id") or "", graph_id=ids.get("graph_id") or "",
                    simulation_requirement=requirement, status=ReportStatus.COMPLETED, outline=outline,
                    markdown_content=data["markdown"], created_at=created, completed_at=datetime.now().isoformat())
    ReportManager.save_report(report)
    return report
