# Added by the mirofish-local fork (2026-11-28): local replacement for Zep Cloud. AGPL-3.0.
"""Background episode processing.

Workers are daemon threads started lazily in whichever process enqueues work
(Flask or the simulation subprocess). They claim episodes from the shared
SQLite file, so any live process can finish work another process left behind.
"""

from __future__ import annotations

import logging
import os
import threading
from typing import Optional

from .extract import Extractor, make_llm_extractor, process_episode
from .store import LocalGraphStore

logger = logging.getLogger("mirofish.local_graph")

IDLE_POLL_SECONDS = 0.5


def worker_count() -> int:
    try:
        return max(1, int(os.environ.get("LOCAL_GRAPH_WORKERS", "1")))
    except ValueError:
        return 1


class WorkerPool:
    def __init__(self, store: LocalGraphStore, extractor: Optional[Extractor] = None,
                 workers: Optional[int] = None):
        self.store = store
        self.extractor = extractor or make_llm_extractor()
        self.workers = workers or worker_count()
        self._threads: list[threading.Thread] = []
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._pid = os.getpid()

    def ensure_started(self) -> None:
        with self._lock:
            if self._pid != os.getpid():  # forked child: parent's threads are gone
                self._threads, self._pid = [], os.getpid()
                self._wake, self._stop = threading.Event(), threading.Event()
            self._threads = [t for t in self._threads if t.is_alive()]
            while len(self._threads) < self.workers:
                t = threading.Thread(target=self._run, name=f"local-graph-worker-{len(self._threads)}",
                                     daemon=True)
                t.start()
                self._threads.append(t)
        self._wake.set()

    def notify(self) -> None:
        self.ensure_started()
        self._wake.set()

    def stop(self, timeout: float = 5.0) -> None:
        self._stop.set()
        self._wake.set()
        for t in list(self._threads):
            t.join(timeout)
        self._threads = []

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                episode = self.store.claim_next_episode()
            except Exception:  # noqa: BLE001
                logger.exception("local graph worker could not claim an episode")
                self._stop.wait(2.0)
                continue
            if episode is None:
                self._wake.wait(IDLE_POLL_SECONDS)
                self._wake.clear()
                continue
            error = process_episode(self.store, episode, self.extractor)
            if error:
                logger.warning("episode %s failed: %s", episode["uuid"], error)
