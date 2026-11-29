# Added by the mirofish-local fork (2026-11-28, package F2). AGPL-3.0.
"""Endpoints added by the fork: GET /api/meta and the verdict under /api/consumer."""

import os
import subprocess
import threading
import tomllib

from flask import current_app, jsonify, request

from . import consumer_bp, meta_bp
from ..config import Config, REPO_ROOT
from ..models.task import TaskManager, TaskStatus
from ..services import consumer_verdict
from ..services.simulation_manager import SimulationManager
from ..utils.locale import default_locale
from ..utils.logger import get_logger

logger = get_logger('mirofish.api.consumer')

API_VERSION = 1
BASE_CAPABILITIES = ["local_graph", "verdict", "run_settings", "world"]

_running_lock = threading.Lock()
_running = {}  # simulation_id -> task_id of a verdict being asked


def read_version() -> str:
    """The version of backend/pyproject.toml."""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'pyproject.toml')
    try:
        with open(path, 'rb') as handle:
            return str(tomllib.load(handle)['project']['version'])
    except (OSError, KeyError, ValueError):
        return 'unknown'


def read_commit() -> str:
    """Short git hash of the checkout, or "unknown" (no git, not a checkout, error). Never a path."""
    try:
        out = subprocess.run(
            ['git', 'rev-parse', '--short', 'HEAD'],
            cwd=REPO_ROOT, capture_output=True, text=True, timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        return 'unknown'
    commit = out.stdout.strip()
    return commit if out.returncode == 0 and commit.isalnum() else 'unknown'


def capabilities() -> list:
    """The fixed capabilities, plus "embed" when the built front end is present in the static folder."""
    caps = list(BASE_CAPABILITIES)
    static_dir = current_app.config.get('STATIC_DIR') or Config.STATIC_DIR
    if os.path.isfile(os.path.join(static_dir, 'index.html')):
        caps.append('embed')
    return caps


def effective_settings() -> dict:
    return {
        'rounds': Config.ROUNDS,
        'max_personas': Config.MAX_PERSONAS,
        'platforms': list(Config.PLATFORMS),
        'report_sections': Config.REPORT_SECTIONS,
        'report_tool_calls': Config.REPORT_TOOL_CALLS,
        'chunk_size': Config.DEFAULT_CHUNK_SIZE,
        'max_failed_chunk_share': Config.MAX_FAILED_CHUNK_SHARE,
        'language': default_locale(),
    }


@meta_bp.route('/meta', methods=['GET'])
def get_meta():
    return jsonify({
        'success': True,
        'data': {
            'service': 'mirofish-local',
            'api': API_VERSION,
            'version': current_app.config.get('MIROFISH_VERSION') or read_version(),
            'commit': current_app.config.get('MIROFISH_COMMIT') or 'unknown',
            'capabilities': capabilities(),
            'settings': effective_settings(),
        },
    })


def _fail(message: str, status: int):
    return jsonify({'success': False, 'error': message}), status


def _verdict_task(task_id: str, simulation_id: str) -> None:
    manager = TaskManager()
    try:
        manager.update_task(task_id, status=TaskStatus.PROCESSING, progress=5, message='Asking the personas')

        def progress(done: int, total: int) -> None:
            manager.update_task(task_id, progress=5 + int(90 * done / max(1, total)),
                                message=f'{done} of {total} personas answered')

        verdict = consumer_verdict.run_verdict(simulation_id, progress)
        manager.complete_task(task_id, verdict)
    except Exception as error:  # the task store carries the failure to whoever polls it
        logger.error('Verdict for %s failed: %s', simulation_id, error)
        manager.fail_task(task_id, str(error))
    finally:
        with _running_lock:
            _running.pop(simulation_id, None)


@consumer_bp.route('/verdict', methods=['POST'])
def start_verdict():
    """Stored verdict if there is one, else start asking in the background and return the task id."""
    data = request.get_json(silent=True) or {}
    simulation_id = data.get('simulation_id')
    if not simulation_id:
        return _fail('simulation_id is required', 400)
    if not consumer_verdict.valid_simulation_id(simulation_id):
        return _fail('simulation_id is not valid', 400)

    stored = consumer_verdict.load_verdict(simulation_id)
    if stored is not None:
        return jsonify({'success': True, 'data': {'verdict': stored}})

    if not SimulationManager().get_simulation(simulation_id):
        return _fail(f'Simulation not found: {simulation_id}', 404)

    with _running_lock:
        task_id = _running.get(simulation_id)
        if task_id is None:
            task_id = TaskManager().create_task(f'verdict: {simulation_id}', metadata={'simulation_id': simulation_id})
            _running[simulation_id] = task_id
            threading.Thread(target=_verdict_task, args=(task_id, simulation_id), daemon=True).start()
    return jsonify({'success': True, 'data': {'task_id': task_id}})


@consumer_bp.route('/verdict/<simulation_id>', methods=['GET'])
def get_verdict(simulation_id: str):
    stored = consumer_verdict.load_verdict(simulation_id)
    if stored is None:
        return _fail(f'No verdict stored for {simulation_id}', 404)
    return jsonify({'success': True, 'data': stored})
