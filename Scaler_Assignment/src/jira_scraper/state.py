from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Dict, MutableMapping, Set


DEFAULT_STATE = {
    "version": 1,
    "projects": {},
}


class StateStore:
    """
    Lightweight JSON backed state persistence.

    The store records pagination offsets and the issue keys that have already
    been written to the JSONL output for each project. This enables resumable
    scraping runs that skip already processed issues.
    """

    def __init__(self, path: Path) -> None:
        self._path = Path(path)
        self._lock = threading.RLock()
        self._state: dict = {}
        self._seen_cache: Dict[str, Set[str]] = {}
        self._load()

    # ------------------------------------------------------------------ #
    # Public API
    # ------------------------------------------------------------------ #
    def start_at(self, project: str) -> int:
        with self._lock:
            project_state = self._project_state(project)
            return int(project_state.get("start_at", 0))

    def total_processed(self, project: str) -> int:
        with self._lock:
            return len(self._project_state(project).get("processed_issue_keys", []))

    def mark_page_complete(self, project: str, next_start_at: int) -> None:
        with self._lock:
            project_state = self._project_state(project)
            project_state["start_at"] = int(next_start_at)
            self._persist()

    def mark_issue_processed(self, project: str, issue_key: str) -> None:
        with self._lock:
            project_state = self._project_state(project)
            processed = project_state.setdefault("processed_issue_keys", [])
            if issue_key not in processed:
                processed.append(issue_key)
                self._seen_cache.setdefault(project, set()).add(issue_key)
                self._persist()

    def should_skip_issue(self, project: str, issue_key: str) -> bool:
        with self._lock:
            seen = self._seen_cache.setdefault(
                project, set(self._project_state(project).get("processed_issue_keys", []))
            )
            return issue_key in seen

    # ------------------------------------------------------------------ #
    # Internal helpers
    # ------------------------------------------------------------------ #
    def _project_state(self, project: str) -> MutableMapping[str, object]:
        project = project.upper()
        projects = self._state.setdefault("projects", {})
        return projects.setdefault(project, {})

    def _load(self) -> None:
        if not self._path.exists():
            self._state = DEFAULT_STATE.copy()
            return

        with self._path.open("r", encoding="utf-8") as fh:
            try:
                loaded = json.load(fh)
            except json.JSONDecodeError:
                loaded = DEFAULT_STATE.copy()
        self._state = loaded or DEFAULT_STATE.copy()

        projects = self._state.setdefault("projects", {})
        for project_key, project_state in projects.items():
            processed = project_state.get("processed_issue_keys", [])
            self._seen_cache[project_key] = set(processed)

    def _persist(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = self._path.with_suffix(".tmp")
        with tmp_path.open("w", encoding="utf-8") as fh:
            json.dump(self._state, fh, indent=2, sort_keys=True)
            fh.write("\n")
        tmp_path.replace(self._path)
