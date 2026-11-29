# Added by the mirofish-local fork (2026-11-29, package F4a). AGPL-3.0.
"""The world API (design note 13.1): a continuous world per company, advanced a few rounds at a time.

POST   /api/world                    seed files, requirement, name, settings -> {world_id, task_id}
GET    /api/world/<id>               stage, round, population, ids, last pulse, usage, error
POST   /api/world/<id>/advance       {rounds, seeds, events} -> {task_id} (409 while busy, paused or not ready)
GET    /api/world/<id>/pulses        every pulse, oldest first
GET    /api/world/<id>/export        graph, population, actions with text, pulses, usage, report id
POST   /api/world/<id>/pause|resume  -> {stage}
DELETE /api/world/<id>               stops the process, removes the folder, the graph and the project
POST   /api/world/<id>/report        the upstream report of the world's simulation, on request only

Tasks (build, advance, report) are polled with ``GET /api/graph/task/<task_id>``; the build reports
``progress_detail.stage`` = ontology, graph, population, config, environment.
"""

import json
import os
import threading
import uuid

from flask import jsonify, request

from . import world_bp
from ..models.task import TaskManager, TaskStatus
from ..utils.locale import get_locale, set_locale
from ..utils.logger import get_logger
from ..world import builder, runner, store, usage
from ..world.population import load_population

logger = get_logger('mirofish.api.world')

EXPORT_ACTIONS_MAX = 10000
_report_running = set()
_report_lock = threading.Lock()


def _fail(message, status):
    return jsonify({'success': False, 'error': message}), status


def _ok(data):
    return jsonify({'success': True, 'data': data})


@world_bp.errorhandler(store.WorldError)
def _world_error(error):
    return _fail(str(error), error.status)


def _task_reporter(task_id):
    manager = TaskManager()

    def report(progress, stage, message):
        manager.update_task(task_id, status=TaskStatus.PROCESSING, progress=int(progress), message=str(message)[:300],
                            progress_detail={'stage': stage})
    return report


def _state(world_id):
    """The world's state (repairing a stage a dead process left behind) and the graph scope of this process."""
    state = store.recover(world_id)
    graph_id = (state.get('ids') or {}).get('graph_id')
    if graph_id:
        usage.register_graph_scope(graph_id, store.world_dir(world_id))
    return state


def _population_view(world_id):
    pop = load_population(store.world_dir(world_id)) or {}
    leaders = pop.get('leaders') or []
    crowd = pop.get('crowd') or []
    return {'total': len(leaders) + len(crowd), 'leaders': len(leaders), 'crowd': len(crowd),
            'segments': [{'id': s.get('id'), 'name': s.get('name'), 'share': s.get('share')}
                         for s in pop.get('segments') or []]}


def _view(state):
    world_id = state['world_id']
    return {'world_id': world_id, 'name': state.get('name'), 'stage': state.get('stage'),
            'round': state.get('round', 0), 'population': _population_view(world_id),
            'ids': state.get('ids') or {}, 'last_pulse': state.get('last_pulse'),
            'usage': usage.read(store.world_dir(world_id)), 'error': state.get('error'),
            'pause_pending': bool(state.get('pause_pending')), 'build_task_id': state.get('build_task_id'),
            'report_id': state.get('report_id'), 'settings': state.get('settings'),
            'created_at': state.get('created_at'), 'updated_at': state.get('updated_at')}


# ------------------------------------------------------------------ create
@world_bp.route('', methods=['POST'])
def create_world():
    requirement = (request.form.get('requirement') or '').strip()
    if not requirement:
        return _fail('requirement is required', 400)
    if len(requirement) > store.REQUIREMENT_CHARS:
        return _fail(f'requirement is longer than {store.REQUIREMENT_CHARS} characters', 400)
    name = (request.form.get('name') or 'World').strip()[:120] or 'World'
    files = builder.read_uploads(request.files.getlist('files'))
    settings = builder.effective(builder.parse_settings(request.form.get('settings')), requirement)

    state = store.create(name, requirement, settings)
    world_id = state['world_id']
    manager = TaskManager()
    task_id = manager.create_task('world_build', metadata={'world_id': world_id})
    store.update(world_id, build_task_id=task_id)
    locale = get_locale()

    def run():
        set_locale(locale)
        try:
            manager.update_task(task_id, status=TaskStatus.PROCESSING, progress=1, message='Starting',
                                progress_detail={'stage': 'ontology'})
            builder.build_world(world_id, name, requirement, files, settings, _task_reporter(task_id))
            store.finish_build(world_id, True)
            manager.complete_task(task_id, {'world_id': world_id})
        except Exception as error:  # the task and the world carry the failure to whoever polls
            logger.error('Build of world %s failed: %s', world_id, error, exc_info=True)
            try:
                store.finish_build(world_id, False, str(error)[:500])
            except store.WorldError:
                pass
            manager.fail_task(task_id, str(error)[:500])

    threading.Thread(target=run, daemon=True).start()
    return _ok({'world_id': world_id, 'task_id': task_id})


# ------------------------------------------------------------------ read
@world_bp.route('/<world_id>', methods=['GET'])
def get_world(world_id):
    return _ok(_view(_state(world_id)))


@world_bp.route('/<world_id>/pulses', methods=['GET'])
def get_pulses(world_id):
    _state(world_id)
    return _ok({'pulses': store.read_pulses(world_id)})


def _read_actions(sim_dir):
    path = os.path.join(sim_dir, 'reddit', 'actions.jsonl')
    out = []
    try:
        with open(path, 'r', encoding='utf-8') as handle:
            for line in handle:
                try:
                    item = json.loads(line)
                except ValueError:
                    continue
                if isinstance(item, dict) and item.get('action_type'):
                    out.append(item)
    except OSError:
        pass
    return out


@world_bp.route('/<world_id>/export', methods=['GET'])
def export_world(world_id):
    state = _state(world_id)
    folder = store.world_dir(world_id)
    ids = state.get('ids') or {}
    graph = None
    if ids.get('graph_id'):
        try:
            from ..config import Config
            from ..services.graph_builder import GraphBuilderService
            from ..local_graph.client import get_local_zep
            from ..world import graph_stats

            data = GraphBuilderService(api_key=Config.ZEP_API_KEY).get_graph_data(ids['graph_id'])
            graph = {'graph_id': ids['graph_id'], 'nodes': data.get('nodes', []), 'edges': data.get('edges', []),
                     'stats': graph_stats.graph_stats(get_local_zep().store, ids['graph_id'])}
        except Exception as error:  # noqa: BLE001 - the rest of the export is still useful
            logger.warning('export of world %s: graph not readable: %s', world_id, error)
            graph = {'graph_id': ids['graph_id'], 'error': 'graph not readable'}
    actions = _read_actions(store.simulation_dir(world_id))
    truncated = len(actions) > EXPORT_ACTIONS_MAX
    report_id = state.get('report_id')
    if not report_id and ids.get('simulation_id'):
        try:
            from ..services.report_agent import ReportManager

            existing = ReportManager.get_report_by_simulation(ids['simulation_id'])
            report_id = existing.report_id if existing else None
        except Exception:  # noqa: BLE001
            report_id = None
    return _ok({'world_id': world_id, 'name': state.get('name'), 'stage': state.get('stage'),
                'round': state.get('round', 0), 'ids': ids, 'settings': state.get('settings'),
                'graph': graph, 'population': load_population(folder),
                'actions': actions[-EXPORT_ACTIONS_MAX:], 'actions_truncated': truncated,
                'actions_total': len(actions), 'pulses': store.read_pulses(world_id),
                'usage': usage.read(folder), 'report_id': report_id})


# ------------------------------------------------------------------ advance
@world_bp.route('/<world_id>/advance', methods=['POST'])
def advance_world(world_id):
    _state(world_id)
    body = store.validate_advance(request.get_json(silent=True))
    store.claim_advance(world_id)  # 409 unless the world is ready
    manager = TaskManager()
    task_id = manager.create_task('world_advance', metadata={'world_id': world_id})
    locale = get_locale()

    def run():
        set_locale(locale)
        try:
            manager.update_task(task_id, status=TaskStatus.PROCESSING, progress=1, message='Starting',
                                progress_detail={'stage': 'start'})
            result = runner.execute_advance(world_id, body, _task_reporter(task_id))
            manager.complete_task(task_id, result)
        except Exception as error:
            manager.fail_task(task_id, str(error)[:500])

    try:
        threading.Thread(target=run, daemon=True).start()
    except Exception:
        store.finish_advance(world_id, error='could not start the advance')
        raise
    return _ok({'task_id': task_id})


@world_bp.route('/<world_id>/pause', methods=['POST'])
def pause_world(world_id):
    _state(world_id)
    state = store.pause(world_id)
    return _ok({'stage': state['stage'], 'pause_pending': bool(state.get('pause_pending'))})


@world_bp.route('/<world_id>/resume', methods=['POST'])
def resume_world(world_id):
    _state(world_id)
    state = store.resume(world_id)
    return _ok({'stage': state['stage'], 'pause_pending': bool(state.get('pause_pending'))})


# ------------------------------------------------------------------ delete
def remove_world(world_id):
    """Stop the process, then remove the graph, the project, the simulation link and the folder."""
    state = store.load(world_id)
    ids = state.get('ids') or {}
    runner.stop_process(world_id)
    if ids.get('graph_id'):
        try:
            from ..local_graph.client import get_local_zep

            get_local_zep().graph.delete(graph_id=ids['graph_id'])
        except Exception as error:  # noqa: BLE001
            logger.warning('world %s: graph not removed: %s', world_id, error)
    if ids.get('project_id'):
        try:
            from ..models.project import ProjectManager

            ProjectManager.delete_project(ids['project_id'])
        except Exception as error:  # noqa: BLE001
            logger.warning('world %s: project not removed: %s', world_id, error)
    if ids.get('simulation_id'):
        try:
            from ..services.simulation_manager import SimulationManager

            link = os.path.join(SimulationManager.SIMULATION_DATA_DIR, ids['simulation_id'])
            if os.path.islink(link):
                os.unlink(link)
        except Exception as error:  # noqa: BLE001
            logger.warning('world %s: simulation link not removed: %s', world_id, error)
    if state.get('report_id'):
        try:
            from ..services.report_agent import ReportManager

            ReportManager.delete_report(state['report_id'])
        except Exception:  # noqa: BLE001
            pass
    store.delete(world_id)


@world_bp.route('/<world_id>', methods=['DELETE'])
def delete_world(world_id):
    store.load(world_id)
    remove_world(world_id)
    return _ok({'deleted': True})


# ------------------------------------------------------------------ report
@world_bp.route('/<world_id>/report', methods=['POST'])
def report_world(world_id):
    state = _state(world_id)
    if state.get('stage') not in ('ready', 'paused'):
        return _fail(f"Cannot write a report while the world is {state.get('stage')}", 409)
    ids = state.get('ids') or {}
    if not (ids.get('graph_id') and ids.get('simulation_id')):
        return _fail('The world has no simulation yet', 409)
    with _report_lock:
        if world_id in _report_running:
            return _fail('A report for this world is already being written', 409)
        _report_running.add(world_id)
    report_id = f'report_{uuid.uuid4().hex[:12]}'
    manager = TaskManager()
    task_id = manager.create_task('report_generate', metadata={'world_id': world_id, 'report_id': report_id,
                                                               'simulation_id': ids['simulation_id']})
    locale = get_locale()
    from ..utils.zep_lifecycle import register_graph_reader, unregister_graph_reader

    try:
        register_graph_reader(ids['graph_id'], report_id)
    except Exception:
        with _report_lock:
            _report_running.discard(world_id)
        raise

    def run():
        from ..services.report_agent import ReportAgent, ReportManager, ReportStatus

        set_locale(locale)
        try:
            manager.update_task(task_id, status=TaskStatus.PROCESSING, progress=0, message='Starting the report agent')
            agent = ReportAgent(graph_id=ids['graph_id'], simulation_id=ids['simulation_id'],
                                simulation_requirement=state.get('requirement') or '')

            def progress(stage, percent, message):
                manager.update_task(task_id, progress=int(percent), message=f'[{stage}] {message}'[:300])

            with usage.scope(store.world_dir(world_id)):
                report = agent.generate_report(progress_callback=progress, report_id=report_id)
            ReportManager.save_report(report)
            if report.status == ReportStatus.COMPLETED:
                try:
                    store.update(world_id, report_id=report.report_id)
                except store.WorldError:
                    pass
                manager.complete_task(task_id, {'report_id': report.report_id, 'world_id': world_id,
                                                'status': 'completed'})
            else:
                manager.fail_task(task_id, (report.error or 'report failed')[:500])
        except Exception as error:
            logger.error('Report for world %s failed: %s', world_id, error)
            manager.fail_task(task_id, str(error)[:500])
        finally:
            unregister_graph_reader(ids['graph_id'], report_id)
            with _report_lock:
                _report_running.discard(world_id)

    threading.Thread(target=run, daemon=True).start()
    return _ok({'task_id': task_id, 'report_id': report_id})
