from __future__ import annotations

import logging
from pathlib import Path
from typing import Iterable, Sequence

from .config import PipelineSettings, RetryPolicy, ScraperSettings
from .jira_client import JiraClient
from .scraper import JiraScraper
from .state import StateStore
from .transformer import IssueTransformer
from .writers import JsonlWriter, RawIssueCache

LOGGER = logging.getLogger(__name__)


def run_pipeline(
    projects: Sequence[str],
    *,
    output_path: str | Path = "data/processed/issues.jsonl",
    state_path: str | Path = "state/checkpoint.json",
    raw_cache_dir: str | Path | None = "data/raw",
    max_results_per_page: int = 50,
    timeout_seconds: int = 30,
    retry_policy: RetryPolicy | None = None,
) -> None:
    """
    Entry point used by both the CLI and by importers.
    """

    if not projects:
        raise ValueError("At least one project key must be provided")

    scraper_settings = ScraperSettings(projects=list(projects), max_results_per_page=max_results_per_page)
    pipeline_settings = PipelineSettings.from_paths(
        output_path=output_path,
        state_path=state_path,
        raw_cache_dir=raw_cache_dir,
        timeout_seconds=timeout_seconds,
        retry_policy=retry_policy or RetryPolicy(),
    )

    LOGGER.debug("Output will be written to %s", pipeline_settings.output_path)
    LOGGER.debug("State checkpoint stored at %s", pipeline_settings.state_path)

    state_store = StateStore(pipeline_settings.state_path)
    writer = JsonlWriter(pipeline_settings.output_path)
    raw_cache = RawIssueCache(pipeline_settings.raw_cache_dir) if pipeline_settings.raw_cache_dir else None

    client = JiraClient(
        scraper_settings=scraper_settings,
        retry_policy=pipeline_settings.retry_policy,
        timeout_seconds=pipeline_settings.timeout_seconds,
    )
    transformer = IssueTransformer()
    scraper = JiraScraper(
        scraper_settings=scraper_settings,
        pipeline_settings=pipeline_settings,
        client=client,
        state_store=state_store,
        transformer=transformer,
        writer=writer,
        raw_cache=raw_cache,
    )
    scraper.run()
