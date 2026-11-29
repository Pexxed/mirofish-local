# Added by the mirofish-local fork (2026-11-29, package F4a). AGPL-3.0.
"""Build a world: ontology -> graph -> population -> configuration -> environment (design note 13.1).

Reuses upstream's ontology generator, graph builder service, entity reader and project / simulation
managers. The simulation folder is the folder ``simulation/`` of the world; ``uploads/simulations/<sim_id>``
is a link to it so every upstream route (and the embed pages) finds the world's simulation.
Progress is reported to a task as ``progress_detail.stage``: ``ontology``, ``graph``, ``population``,
``config``, ``environment``.
"""

from __future__ import annotations

import io
import json
import logging
import os
import shutil
from typing import Any, Callable, Dict, List, Tuple

from . import engine, models, population as population_module, runner, store, usage
from .settings import resolve

logger = logging.getLogger("mirofish.world.build")

Report = Callable[[int, str, str], None]  # (progress, stage, message)
ALLOWED_SUFFIXES = (".md", ".markdown", ".txt")
MAX_FILES = 3
MAX_FILE_BYTES = 200_000


def read_uploads(files: List[Any]) -> List[Tuple[str, bytes]]:
    """Name and bytes of the uploaded seed files (read inside the request, before the build thread starts)."""
    out: List[Tuple[str, bytes]] = []
    for item in files:
        name = os.path.basename(getattr(item, "filename", "") or "")
        if not name:
            continue
        if not name.lower().endswith(ALLOWED_SUFFIXES):
            raise store.Invalid(f"{name}: only .md, .markdown and .txt files are accepted")
        data = item.read(MAX_FILE_BYTES + 1)
        if len(data) > MAX_FILE_BYTES:
            raise store.Invalid(f"{name} is larger than {MAX_FILE_BYTES // 1000} kB")
        out.append((name, data))
    if not out:
        raise store.Invalid("at least one seed file (.md) is required in 'files'")
    if len(out) > MAX_FILES:
        raise store.Invalid(f"at most {MAX_FILES} seed files")
    return out


def parse_settings(raw: Any) -> Dict[str, Any]:
    """The ``settings`` form field (a JSON string) as a dict; ``Invalid`` for anything else."""
    if raw in (None, ""):
        return {}
    try:
        value = json.loads(raw) if isinstance(raw, str) else raw
    except ValueError:
        raise store.Invalid("settings must be a JSON object") from None
    if not isinstance(value, dict):
        raise store.Invalid("settings must be a JSON object")
    return {k: v for k, v in value.items() if k in ("population", "leaders_max", "crowd_batch", "act_share",
                                                    "pulse_sample", "pulse_batch", "platforms", "seed")}


def effective(raw: Dict[str, Any], requirement: str) -> Dict[str, Any]:
    """The settings a world keeps: resolved, and the platform list reduced to what the world's process runs."""
    cfg = resolve(raw, requirement)
    cfg["platforms"] = ["reddit"]  # the world's process runs the Reddit platform only (see README)
    cfg["requested_platforms"] = list(resolve(raw, requirement)["platforms"]) if raw.get("platforms") else ["reddit"]
    return cfg


# ------------------------------------------------------------------ the stages
def _ontology(world_id: str, name: str, requirement: str, files: List[Tuple[str, bytes]], folder: str,
              report: Report) -> str:
    from werkzeug.datastructures import FileStorage

    from ..models.project import ProjectManager, ProjectStatus
    from ..services.ontology_generator import OntologyGenerator
    from ..services.text_processor import TextProcessor
    from ..utils.file_parser import FileParser

    report(3, "ontology", "reading the seed files")
    project = ProjectManager.create_project(name=name)
    project.simulation_requirement = requirement
    store.update(world_id, ids={"project_id": project.project_id, "graph_id": None, "simulation_id": None})
    texts, combined = [], ""
    for filename, data in files:
        info = ProjectManager.save_file_to_project(project.project_id, FileStorage(io.BytesIO(data), filename), filename)
        project.files.append({"filename": info["original_filename"], "size": info["size"]})
        text = TextProcessor.preprocess_text(FileParser.extract_text(info["path"]))
        texts.append(text)
        combined += f"\n\n=== {info['original_filename']} ===\n{text}"
    project.total_text_length = len(combined)
    ProjectManager.save_extracted_text(project.project_id, combined)
    report(6, "ontology", "asking the model for the entity types")
    with usage.scope(folder):
        ontology = OntologyGenerator().generate(document_texts=texts, simulation_requirement=requirement)
    project.ontology = {"entity_types": ontology.get("entity_types", []), "edge_types": ontology.get("edge_types", [])}
    project.analysis_summary = ontology.get("analysis_summary", "")
    project.status = ProjectStatus.ONTOLOGY_GENERATED
    ProjectManager.save_project(project)
    report(22, "ontology", f"{len(project.ontology['entity_types'])} entity types")
    return project.project_id


def _graph(world_id: str, project_id: str, name: str, folder: str, report: Report) -> str:
    from ..config import Config
    from ..models.project import ProjectManager, ProjectStatus
    from ..services.graph_builder import GraphBuilderService
    from ..services.text_processor import TextProcessor

    project = ProjectManager.get_project(project_id)
    text = ProjectManager.get_extracted_text(project_id) or ""
    builder = GraphBuilderService(api_key=Config.ZEP_API_KEY)
    chunks = TextProcessor.split_text(text, chunk_size=Config.DEFAULT_CHUNK_SIZE, overlap=Config.DEFAULT_CHUNK_OVERLAP)
    builder.validate_batch_chunks(chunks, batch_size=350)
    project.status = ProjectStatus.GRAPH_BUILDING
    ProjectManager.save_project(project)

    def remember(graph_id: str) -> None:
        project.graph_id = graph_id
        ProjectManager.save_project(project)
        usage.register_graph_scope(graph_id, folder)  # extraction calls count in the world's usage
        ids = dict(store.load(world_id).get("ids") or {})
        ids["graph_id"] = graph_id
        store.update(world_id, ids=ids)

    report(24, "graph", "creating the graph")
    graph_id = builder.create_graph(name=name, graph_id_callback=remember)
    builder.set_ontology(graph_id, project.ontology)
    report(28, "graph", f"reading {len(chunks)} text chunks")
    submission = builder.add_text_batches(graph_id, chunks, batch_size=350)
    builder._wait_for_batch(submission, lambda message, ratio: report(28 + int(35 * ratio), "graph", str(message)[:200]))
    graph = builder.get_graph_data(graph_id)
    project.status = ProjectStatus.GRAPH_COMPLETED
    project.error = None
    ProjectManager.save_project(project)
    report(64, "graph", f"{graph.get('node_count', 0)} nodes, {graph.get('edge_count', 0)} edges")
    return graph_id


def _population(world_id: str, graph_id: str, requirement: str, settings: Dict[str, Any], folder: str,
                report: Report) -> Dict[str, Any]:
    from ..services.zep_entity_reader import ZepEntityReader

    report(66, "population", "reading the entities of the graph")
    entities = ZepEntityReader().filter_defined_entities(graph_id, defined_entity_types=None, enrich_with_edges=True)
    report(70, "population", f"{len(entities.entities)} entities; writing the personas")
    pop = population_module.build_population(folder, list(entities.entities), requirement, settings)
    report(84, "population", f"{len(pop.leaders)} leaders, {len(pop.crowd)} crowd")
    return pop.to_dict()


def _link_simulation(world_id: str, project_id: str, graph_id: str, folder: str) -> str:
    """Create the upstream simulation record; its folder is the world's ``simulation/`` (moved, then linked)."""
    from ..services.simulation_manager import SimulationManager

    manager = SimulationManager()
    sim = manager.create_simulation(project_id, graph_id, enable_twitter=False, enable_reddit=True)
    upstream = os.path.join(manager.SIMULATION_DATA_DIR, sim.simulation_id)
    target = os.path.join(folder, store.SIMULATION_DIR)
    os.makedirs(target, exist_ok=True)
    for name in os.listdir(upstream):
        shutil.move(os.path.join(upstream, name), os.path.join(target, name))
    os.rmdir(upstream)
    os.symlink(target, upstream)
    return sim.simulation_id


def _configuration(world_id: str, pop: Dict[str, Any], sim_id: str, project_id: str, graph_id: str,
                   requirement: str, settings: Dict[str, Any], folder: str) -> None:
    """``simulation_config.json`` (no model call: the population decides who is active) and the simulation state."""
    members = (pop.get("leaders") or []) + (pop.get("crowd") or [])
    agents = [{"agent_id": m["agent_id"], "entity_name": m["name"], "entity_type": m.get("entity_type") or m.get("segment"),
               "activity_level": engine.leader_activity(m) if m.get("role") == "leader" else settings["act_share"],
               "active_hours": list(range(24)), "role": m.get("role")} for m in members]
    agents.append({"agent_id": pop["newswire_id"], "entity_name": population_module.NEWSWIRE_NAME,
                   "entity_type": "NewsAccount", "activity_level": 0.0, "active_hours": list(range(24)), "role": "newswire"})
    config = {"simulation_id": sim_id, "project_id": project_id, "graph_id": graph_id, "world_id": world_id,
              "simulation_requirement": requirement,
              "time_config": {"total_simulation_hours": 24 * 365, "minutes_per_round": 60 * 24,
                              "agents_per_hour_min": 1, "agents_per_hour_max": max(1, len(members)),
                              "peak_hours": [], "off_peak_hours": []},
              "agent_configs": agents, "event_config": {"initial_posts": [], "hot_topics": []},
              "reddit_config": {}, "llm_model": models.model_for("actions"), "generated_by": "mirofish-local world",
              "world": {k: settings[k] for k in ("act_share", "crowd_batch", "pulse_sample", "pulse_batch", "seed",
                                                  "platforms")}}
    path = os.path.join(folder, store.SIMULATION_DIR, runner.CONFIG_NAME)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(config, handle, ensure_ascii=False, indent=2)
    from ..services.simulation_manager import SimulationManager, SimulationStatus

    manager = SimulationManager()
    state = manager.get_simulation(sim_id)
    if state is not None:
        state.status = SimulationStatus.READY
        state.entities_count = len(members)
        state.profiles_count = len(members) + 1
        state.entity_types = sorted({str(m.get("entity_type") or m.get("segment")) for m in members})
        state.profiles_generated = True
        state.config_generated = True
        manager._save_simulation_state(state)


def build_world(world_id: str, name: str, requirement: str, files: List[Tuple[str, bytes]],
                settings: Dict[str, Any], report: Report) -> None:
    """The whole build; raises on failure (the caller marks the world ``failed``)."""
    folder = store.world_dir(world_id)
    with usage.scope(folder):
        project_id = _ontology(world_id, name, requirement, files, folder, report)
        graph_id = _graph(world_id, project_id, name, folder, report)
        pop = _population(world_id, graph_id, requirement, settings, folder, report)
        report(86, "config", "writing the simulation configuration")
        sim_id = _link_simulation(world_id, project_id, graph_id, folder)
        ids = {"project_id": project_id, "graph_id": graph_id, "simulation_id": sim_id}
        store.update(world_id, ids=ids)
        _configuration(world_id, pop, sim_id, project_id, graph_id, requirement, settings, folder)
        report(92, "environment", "starting the environment")
    runner.start_process(world_id)
    runner.write_run_state(world_id, False, 0)
    report(100, "environment", "the world is ready")
