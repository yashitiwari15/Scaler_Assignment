from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any, Dict


class JsonlWriter:
    """Append-only writer for JSON Lines files with basic thread-safety."""

    def __init__(self, path: Path, ensure_ascii: bool = False) -> None:
        self._path = Path(path)
        self._ensure_ascii = ensure_ascii
        self._lock = threading.Lock()
        self._path.parent.mkdir(parents=True, exist_ok=True)

    def write(self, record: Dict[str, Any]) -> None:
        payload = json.dumps(record, ensure_ascii=self._ensure_ascii)
        with self._lock:
            with self._path.open("a", encoding="utf-8") as handle:
                handle.write(payload)
                handle.write("\n")


class RawIssueCache:
    """
    Stores the raw JSON payload for each issue. Helpful for debugging,
    auditing, or re-running transformations without hitting the network.
    """

    def __init__(self, base_dir: Path) -> None:
        self._base_dir = Path(base_dir)
        self._base_dir.mkdir(parents=True, exist_ok=True)

    def write(self, project: str, issue_key: str, payload: Dict[str, Any]) -> None:
        project = project.upper()
        issue_path = self._base_dir / project / f"{issue_key}.json"
        issue_path.parent.mkdir(parents=True, exist_ok=True)
        with issue_path.open("w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2, sort_keys=True)
            handle.write("\n")
