#!/usr/bin/env python
"""Restart check of the world (mirofish-local fork, package F4a). Added 2026-11-29. AGPL-3.0.

Not a pytest: it starts the real service (``run.py``) on a port, builds a world from a seed file, advances one
round, kills the service by port, starts it again and advances once more with an event. It then reads the
kept platform database and the debug prompt file to show that the second advance ran on the kept database,
that the round count continued, that nobody was signed up twice and that personas carry their memory note in
the system prompt. It prints one JSON report: model calls per stage and seconds per phase.

The model must be a stub or a local model: point ``--llm-base-url`` at the fake proxy
(``CONSUMER_PROXY_BACKEND=fake``). Nothing here talks to a real model.

    cd backend && .venv/bin/python scripts/world_restart_check.py --seed <seed.md> --data-dir <scratch folder>

Only standard library. Stops the service by port (never by name) at the end.
"""

import argparse
import json
import os
import signal
import sqlite3
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid

BACKEND = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))


def call(base, method, path, body=None, form=None, files=None, timeout=60):
    data, headers = None, {}
    if form is not None:
        boundary = uuid.uuid4().hex
        parts = []
        for key, value in form.items():
            parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'.encode())
        for key, (name, content) in (files or {}).items():
            parts.append((f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"; filename="{name}"\r\n'
                          f'Content-Type: text/markdown\r\n\r\n').encode() + content + b"\r\n")
        parts.append(f"--{boundary}--\r\n".encode())
        data = b"".join(parts)
        headers["Content-Type"] = f"multipart/form-data; boundary={boundary}"
    elif body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(base + path, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read())
    except urllib.error.HTTPError as error:
        return json.loads(error.read() or b"{}") | {"http_status": error.code}


def wait_task(base, task_id, seconds):
    end = time.time() + seconds
    while time.time() < end:
        data = call(base, "GET", f"/api/graph/task/{task_id}")["data"]
        if data["status"] in ("completed", "failed"):
            return data
        time.sleep(1)
    raise SystemExit(f"task {task_id} did not finish in {seconds} s")


def port_pids(port):
    out = subprocess.run(["lsof", "-ti", f":{port}"], capture_output=True, text=True)
    return [int(p) for p in out.stdout.split()]


def stop_port(port):
    for pid in port_pids(port):
        os.kill(pid, signal.SIGTERM)
    end = time.time() + 30
    while time.time() < end and port_pids(port):
        time.sleep(0.3)
    for pid in port_pids(port):
        os.kill(pid, signal.SIGKILL)


def alive(pid):
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def start_service(port, env, log_path):
    log = open(log_path, "a")
    proc = subprocess.Popen([sys.executable, "run.py"], cwd=BACKEND, env=env, stdout=log, stderr=subprocess.STDOUT)
    end = time.time() + 60
    base = f"http://127.0.0.1:{port}"
    while time.time() < end:
        try:
            if call(base, "GET", "/health", timeout=3).get("status") == "ok":
                return proc
        except Exception:
            time.sleep(0.5)
    raise SystemExit("the service did not come up; see " + log_path)


def usage_by_stage(world):
    return {stage: {"calls": v.get("calls", 0), "failed": v.get("failed", 0), "dropped": v.get("dropped", 0),
                    "input_tokens": v.get("input_tokens", 0), "output_tokens": v.get("output_tokens", 0)}
            for stage, v in sorld(world).items()}


def sorld(world):
    return world.get("usage") or {}


def db_counts(db):
    conn = sqlite3.connect(db)
    try:
        one = lambda sql: conn.execute(sql).fetchone()[0]  # noqa: E731
        return {"users": one("SELECT COUNT(*) FROM user"), "sign_up_traces": one("SELECT COUNT(*) FROM trace WHERE action='sign_up'"),
                "posts": one("SELECT COUNT(*) FROM post"), "comments": one("SELECT COUNT(*) FROM comment"),
                "traces": one("SELECT COUNT(*) FROM trace")}
    finally:
        conn.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--seed", required=True)
    parser.add_argument("--data-dir", required=True, help="scratch folder for worlds, graph database and logs")
    parser.add_argument("--port", type=int, default=5841)
    parser.add_argument("--llm-base-url", default="http://127.0.0.1:5843/v1")
    parser.add_argument("--population", type=int, default=30)
    parser.add_argument("--proxy-stats", default="http://127.0.0.1:5843/stats")
    args = parser.parse_args()
    os.makedirs(args.data_dir, exist_ok=True)
    base = f"http://127.0.0.1:{args.port}"
    if port_pids(args.port):
        raise SystemExit(f"port {args.port} is in use")
    env = dict(os.environ, FLASK_PORT=str(args.port), LLM_BASE_URL=args.llm_base_url, LLM_API_KEY="fake",
               CONSUMERS_NO_EGRESS="1", MIROFISH_WORLDS_DIR=os.path.join(args.data_dir, "worlds"),
               LOCAL_GRAPH_DB=os.path.join(args.data_dir, "graph.sqlite3"), MIROFISH_WORLD_DEBUG_PROMPTS="1",
               PYTHONUNBUFFERED="1")
    service_log = os.path.join(args.data_dir, "service.log")
    report = {"population": args.population, "phases": {}}

    def proxy_calls():
        try:
            with urllib.request.urlopen(args.proxy_stats, timeout=5) as response:
                stats = json.loads(response.read())
            return (stats.get("totals") or stats).get("calls")
        except Exception:
            return None

    try:
        start_service(args.port, env, service_log)
        with open(args.seed, "rb") as handle:
            seed = handle.read()
        t = time.time()
        made = call(base, "POST", "/api/world", form={
            "requirement": "Would people buy this product, and what would change their mind?", "name": "Restart check",
            "settings": json.dumps({"population": args.population})}, files={"files": ("seed.md", seed)})
        world_id, task_id = made["data"]["world_id"], made["data"]["task_id"]
        task = wait_task(base, task_id, 900)
        report["phases"]["build"] = {"seconds": round(time.time() - t, 1), "status": task["status"],
                                     "last_stage": task.get("progress_detail", {}).get("stage"), "error": task.get("error")}
        if task["status"] != "completed":
            raise SystemExit("build failed: " + json.dumps(report))
        world = call(base, "GET", f"/api/world/{world_id}")["data"]
        report["phases"]["build"]["usage"] = usage_by_stage(world)
        report["phases"]["build"]["population"] = world["population"]
        sim_dir = os.path.join(env["MIROFISH_WORLDS_DIR"], world_id, "simulation")
        db = os.path.join(sim_dir, "reddit_simulation.db")
        pid_file = os.path.join(sim_dir, "world_process.json")
        pid_one = json.load(open(pid_file))["pid"]

        t = time.time()
        task = wait_task(base, call(base, "POST", f"/api/world/{world_id}/advance", body={"rounds": 1})["data"]["task_id"], 900)
        world = call(base, "GET", f"/api/world/{world_id}")["data"]
        report["phases"]["advance_1"] = {"seconds": round(time.time() - t, 1), "status": task["status"], "error": task.get("error"),
                                         "round": world["round"], "result_actions": (task.get("result") or {}).get("actions"),
                                         "usage": usage_by_stage(world), "db": db_counts(db), "process_pid": pid_one}
        if task["status"] != "completed":
            raise SystemExit("advance 1 failed: " + json.dumps(report))
        usage_before = usage_by_stage(world)

        # ---- the service dies (by port); the world's process must leave with it
        t = time.time()
        stop_port(args.port)
        gone_at = time.time()
        while alive(pid_one) and time.time() - gone_at < 20:
            time.sleep(0.2)
        report["phases"]["kill"] = {"service_gone": not port_pids(args.port), "world_process_gone": not alive(pid_one),
                                    "seconds_until_world_process_gone": round(time.time() - gone_at, 1)}
        start_service(args.port, env, service_log)
        world = call(base, "GET", f"/api/world/{world_id}")["data"]
        report["phases"]["after_restart"] = {"stage": world["stage"], "round": world["round"], "seconds": round(time.time() - t, 1),
                                             "world_process_running_before_advance": alive(json.load(open(pid_file))["pid"])}

        t = time.time()
        body = {"rounds": 1, "events": [{"kind": "price", "text": "The price drops by 20 percent this week."}]}
        task = wait_task(base, call(base, "POST", f"/api/world/{world_id}/advance", body=body)["data"]["task_id"], 900)
        world = call(base, "GET", f"/api/world/{world_id}")["data"]
        pid_two = json.load(open(pid_file))["pid"]
        after = usage_by_stage(world)
        delta = {s: {"calls": after.get(s, {}).get("calls", 0) - usage_before.get(s, {}).get("calls", 0)} for s in after}
        prompts = [json.loads(line) for line in open(os.path.join(sim_dir, "prompts_debug.jsonl"))] if os.path.exists(
            os.path.join(sim_dir, "prompts_debug.jsonl")) else []
        report["phases"]["advance_2"] = {
            "seconds": round(time.time() - t, 1), "status": task["status"], "error": task.get("error"), "round": world["round"],
            "result_actions": (task.get("result") or {}).get("actions"), "usage": after, "calls_this_advance": delta,
            "db": db_counts(db), "new_process": pid_two != pid_one and alive(pid_two), "process_pid": pid_two,
            "personas_with_note_in_system_prompt": len({p["agent_id"] for p in prompts if "MEMORY NOTE" in p["system_prompt"]}),
            "pulse_round": (world.get("last_pulse") or {}).get("round")}
        one, two = report["phases"]["advance_1"]["db"], report["phases"]["advance_2"]["db"]
        report["checks"] = {
            "round_count_continued": report["phases"]["advance_1"]["round"] == 1 and world["round"] == 2,
            "no_second_sign_up": two["users"] == one["users"] and two["sign_up_traces"] == one["sign_up_traces"] == one["users"],
            "old_rows_kept": two["posts"] >= one["posts"] and two["traces"] > one["traces"],
            "new_process_after_restart": report["phases"]["advance_2"]["new_process"],
            "old_process_gone_with_service": report["phases"]["kill"]["world_process_gone"],
            "notes_in_system_prompt": report["phases"]["advance_2"]["personas_with_note_in_system_prompt"] > 0,
        }
        time.sleep(3)  # the graph worker reads the round digests in the background
        graph_db = sqlite3.connect(env["LOCAL_GRAPH_DB"])
        try:
            rows = graph_db.execute("SELECT metadata, processed FROM episodes").fetchall()
        finally:
            graph_db.close()
        report["graph_episodes"] = {
            origin: {"total": sum(1 for m, _ in rows if json.loads(m or "{}").get("origin") == origin),
                     "processed": sum(1 for m, p in rows if json.loads(m or "{}").get("origin") == origin and p)}
            for origin in ("simulation", "seed")}
        report["graph_episodes"]["document_chunks"] = sum(1 for m, _ in rows if not json.loads(m or "{}").get("origin"))
        report["final_usage"] = usage_by_stage(call(base, "GET", f"/api/world/{world_id}")["data"])
        report["proxy_calls_total"] = proxy_calls()
        call(base, "DELETE", f"/api/world/{world_id}")
    finally:
        stop_port(args.port)
        report["port_free"] = not port_pids(args.port)
        print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
