# Added by the mirofish-local fork (2026-11-29, package F5). AGPL-3.0.
"""Read-only endpoints of package F5.

GET /api/simulation/<simulation_id>/usage    model calls and tokens per stage of one simulation
GET /api/graph/project/<project_id>/usage    the same for a project (ontology, graph extraction, digests)
GET /api/graph/<graph_id>/stats              graph quality: nodes, edges, edges per node, isolated nodes
"""

import os
import re

from flask import jsonify

from . import graph_bp, simulation_bp
from ..local_graph.client import get_local_zep
from ..world import graph_stats, usage

_ID_RE = re.compile(r'^[A-Za-z0-9_-]{1,100}$')


def _fail(message: str, status: int):
    return jsonify({'success': False, 'error': message}), status


@simulation_bp.route('/<simulation_id>/usage', methods=['GET'])
def get_simulation_usage(simulation_id: str):
    folder = usage.simulation_dir(simulation_id) if _ID_RE.match(simulation_id) else None
    if folder is None or not os.path.isdir(folder):
        return _fail(f'Simulation not found: {simulation_id}', 404)
    return jsonify({'success': True, 'data': {'simulation_id': simulation_id, 'usage': usage.read(folder)}})


@graph_bp.route('/project/<project_id>/usage', methods=['GET'])
def get_project_usage(project_id: str):
    folder = usage.project_dir(project_id) if _ID_RE.match(project_id) else None
    if folder is None or not os.path.isdir(folder):
        return _fail(f'Project not found: {project_id}', 404)
    return jsonify({'success': True, 'data': {'project_id': project_id, 'usage': usage.read(folder)}})


@graph_bp.route('/<graph_id>/stats', methods=['GET'])
def get_graph_quality(graph_id: str):
    store = get_local_zep().store
    if not _ID_RE.match(graph_id) or not store.graph_exists(graph_id):
        return _fail(f'Graph not found: {graph_id}', 404)
    return jsonify({'success': True, 'data': graph_stats.graph_stats(store, graph_id)})
