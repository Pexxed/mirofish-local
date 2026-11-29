# Added by the mirofish-local fork (2026-11-29, package F4a). AGPL-3.0.
"""Stand-in for scripts/run_world.py in the tests: the same IPC files, no OASIS, no model.

Files in the simulation folder steer it: ``fake_slow`` (seconds to sleep inside an advance),
``fake_fail`` (answer the advance with a failure), ``fake_die`` (exit during the advance).
It records what it was started with in ``fake_starts.log`` and every advance body in ``fake_advances.jsonl``.
"""

import argparse
import json
import os
import sys
import time


def read(path):
    try:
        with open(path, "r", encoding="utf-8") as handle:
            return handle.read().strip()
    except OSError:
        return None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", required=True)
    args = parser.parse_args()
    sim = os.path.dirname(os.path.abspath(args.config))
    commands = os.path.join(sim, "ipc_commands")
    responses = os.path.join(sim, "ipc_responses")
    os.makedirs(commands, exist_ok=True)
    os.makedirs(responses, exist_ok=True)
    with open(os.path.join(sim, "fake_starts.log"), "a") as handle:
        handle.write(f"{os.getpid()}\n")
    parent = os.getppid()

    def status(value):
        with open(os.path.join(sim, "env_status.json"), "w") as handle:
            json.dump({"status": value, "timestamp": time.time()}, handle)

    def respond(command_id, state, result=None, error=None):
        with open(os.path.join(responses, command_id + ".json"), "w") as handle:
            json.dump({"command_id": command_id, "status": state, "result": result, "error": error}, handle)
        try:
            os.remove(os.path.join(commands, command_id + ".json"))
        except OSError:
            pass

    status("alive")
    while os.getppid() == parent:
        for name in sorted(os.listdir(commands)):
            try:
                with open(os.path.join(commands, name), "r", encoding="utf-8") as handle:
                    command = json.load(handle)
            except (OSError, ValueError):
                continue
            kind, cid, body = command["command_type"], command["command_id"], command.get("args") or {}
            if kind == "advance":
                with open(os.path.join(sim, "fake_advances.jsonl"), "a") as handle:
                    handle.write(json.dumps(body) + "\n")
                slow = read(os.path.join(sim, "fake_slow"))
                if read(os.path.join(sim, "fake_die")) is not None:
                    os._exit(3)
                if slow:
                    time.sleep(float(slow))
                if read(os.path.join(sim, "fake_fail")) is not None:
                    respond(cid, "failed", error="RuntimeError: the model is down")
                    continue
                start, rounds = int(body["start_round"]), int(body["rounds"])
                respond(cid, "completed", result={
                    "start_round": start, "end_round": start + rounds, "rounds": rounds,
                    "events": len(body.get("events") or []),
                    "actions": {"posts": 2, "comments": 1, "likes": 3, "dislikes": 0, "reposts": 0, "total": 6},
                    "acted": {"leaders": 2, "crowd": 3, "manual": 3}})
            elif kind in ("close", "close_env"):
                respond(cid, "completed", result={"message": "closing"})
                status("stopped")
                return 0
            elif kind == "batch_interview":
                respond(cid, "completed", result={"interviews_count": 0, "results": {}})
            else:
                respond(cid, "failed", error="unknown command")
        time.sleep(0.05)
    return 0


if __name__ == "__main__":
    sys.exit(main())
