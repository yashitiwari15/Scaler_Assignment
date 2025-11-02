from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path
from typing import Iterable, List, Sequence

from .config import RetryPolicy
from .runner import run_pipeline

DEFAULT_LOG_FORMAT = "%(asctime)s | %(levelname)s | %(name)s | %(message)s"


def _parse_projects(project_args: Sequence[str], project_file: Path | None) -> List[str]:
    projects: List[str] = list(project_args or [])

    if project_file:
        if not project_file.exists():
            raise FileNotFoundError(f"Project file not found: {project_file}")
        with project_file.open("r", encoding="utf-8") as handle:
            from_file = [line.strip() for line in handle.readlines() if line.strip()]
        projects.extend(from_file)

    # Deduplicate while preserving order
    deduped: List[str] = []
    seen = set()
    for project in projects:
        key = project.upper()
        if key and key not in seen:
            deduped.append(key)
            seen.add(key)
    return deduped


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Scrape Apache Jira issues and export them as JSONL suitable for LLM training.",
    )
    parser.add_argument(
        "-p",
        "--projects",
        nargs="+",
        help="One or more Jira project keys (e.g. HADOOP SPARK KAFKA).",
    )
    parser.add_argument(
        "--project-file",
        type=Path,
        help="Optional file containing newline separated project keys.",
    )
    parser.add_argument(
        "-o",
        "--output",
        type=Path,
        default=Path("data/processed/issues.jsonl"),
        help="Path to the JSONL file that will receive transformed issues.",
    )
    parser.add_argument(
        "--state",
        type=Path,
        default=Path("state/checkpoint.json"),
        help="Location of the state checkpoint file.",
    )
    parser.add_argument(
        "--raw-cache",
        type=Path,
        default=Path("data/raw"),
        help="Directory used to store raw issue payloads for offline reprocessing.",
    )
    parser.add_argument(
        "--max-results",
        type=int,
        default=50,
        help="Page size for the Jira search API (max 100).",
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=30,
        help="HTTP request timeout in seconds.",
    )
    parser.add_argument(
        "--max-attempts",
        type=int,
        default=6,
        help="Maximum number of retry attempts per request.",
    )
    parser.add_argument(
        "--base-delay",
        type=float,
        default=1.0,
        help="Initial retry backoff delay in seconds.",
    )
    parser.add_argument(
        "--backoff-multiplier",
        type=float,
        default=2.0,
        help="Multiplier applied to the delay after each retry.",
    )
    parser.add_argument(
        "--max-delay",
        type=float,
        default=60.0,
        help="Maximum retry delay in seconds.",
    )
    parser.add_argument(
        "--log-level",
        default="INFO",
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
        help="Logging verbosity.",
    )
    parser.add_argument(
        "--disable-raw-cache",
        action="store_true",
        help="Disable writing the raw issue payloads to disk.",
    )
    return parser


def configure_logging(level: str) -> None:
    logging.basicConfig(level=getattr(logging, level), format=DEFAULT_LOG_FORMAT)


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    configure_logging(args.log_level)

    projects = _parse_projects(args.projects or [], args.project_file)
    if not projects:
        parser.error("At least one project key is required (--projects or --project-file).")

    retry_policy = RetryPolicy(
        max_attempts=args.max_attempts,
        base_delay_seconds=args.base_delay,
        backoff_multiplier=args.backoff_multiplier,
        max_delay_seconds=args.max_delay,
    )

    run_pipeline(
        projects=projects,
        output_path=args.output,
        state_path=args.state,
        raw_cache_dir=None if args.disable_raw_cache else args.raw_cache,
        max_results_per_page=args.max_results,
        timeout_seconds=args.timeout,
        retry_policy=retry_policy,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
