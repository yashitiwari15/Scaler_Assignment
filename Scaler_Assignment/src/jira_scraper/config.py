from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, List, Sequence


def _default_fields() -> List[str]:
    return [
        "summary",
        "description",
        "status",
        "priority",
        "assignee",
        "reporter",
        "labels",
        "created",
        "updated",
    ]


@dataclass(frozen=True)
class ScraperSettings:
    """
    Parameters that control how the Jira API is queried.

    The Apache Jira instance restricts the maximum page size to 100, so the
    default stays well below that to remain respectful of the shared service.
    """

    projects: Sequence[str]
    max_results_per_page: int = 50
    fields: Sequence[str] = field(default_factory=_default_fields)
    expand: Sequence[str] = field(default_factory=lambda: ["renderedFields", "comments"])
    jql_template: str = "project = {project} ORDER BY updated ASC"

    def normalized_projects(self) -> List[str]:
        return [project.strip().upper() for project in self.projects if project.strip()]


@dataclass(frozen=True)
class RetryPolicy:
    """Holds retry and backoff related knobs."""

    max_attempts: int = 6
    base_delay_seconds: float = 1.0
    max_delay_seconds: float = 60.0
    backoff_multiplier: float = 2.0


@dataclass(frozen=True)
class PipelineSettings:
    """
    Aggregate configuration for the end-to-end scraping pipeline.
    """

    output_path: Path
    state_path: Path
    raw_cache_dir: Path | None = None
    timeout_seconds: int = 30
    retry_policy: RetryPolicy = field(default_factory=RetryPolicy)

    @classmethod
    def from_paths(
        cls,
        output_path: str | Path,
        state_path: str | Path,
        raw_cache_dir: str | Path | None = None,
        **kwargs,
    ) -> "PipelineSettings":
        return cls(
            output_path=Path(output_path),
            state_path=Path(state_path),
            raw_cache_dir=Path(raw_cache_dir) if raw_cache_dir else None,
            **kwargs,
        )


def build_default_pipeline_settings(
    projects: Iterable[str],
    output_path: str | Path = "data/processed/issues.jsonl",
    state_path: str | Path = "state/checkpoint.json",
    raw_cache_dir: str | Path | None = "data/raw",
) -> tuple[ScraperSettings, PipelineSettings]:
    scraper = ScraperSettings(projects=list(projects))
    pipeline = PipelineSettings.from_paths(
        output_path=output_path,
        state_path=state_path,
        raw_cache_dir=raw_cache_dir,
    )
    return scraper, pipeline
