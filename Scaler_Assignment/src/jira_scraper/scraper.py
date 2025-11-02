from __future__ import annotations

import logging
from typing import Dict, List

from .config import PipelineSettings, ScraperSettings
from .jira_client import JiraClient, JiraClientError
from .state import StateStore
from .transformer import IssueTransformer
from .writers import JsonlWriter, RawIssueCache

LOGGER = logging.getLogger(__name__)


class JiraScraper:
    """
    Coordinates fetching issues from Jira and streaming them to the JSONL
    output file.
    """

    def __init__(
        self,
        scraper_settings: ScraperSettings,
        pipeline_settings: PipelineSettings,
        client: JiraClient,
        state_store: StateStore,
        transformer: IssueTransformer,
        writer: JsonlWriter,
        raw_cache: RawIssueCache | None = None,
    ) -> None:
        self._scraper_settings = scraper_settings
        self._pipeline_settings = pipeline_settings
        self._client = client
        self._state = state_store
        self._transformer = transformer
        self._writer = writer
        self._raw_cache = raw_cache

    def run(self) -> None:
        for project in self._scraper_settings.normalized_projects():
            LOGGER.info("Scraping project %s", project)
            self._scrape_project(project)

    # ------------------------------------------------------------------ #
    # Internal helpers
    # ------------------------------------------------------------------ #
    def _scrape_project(self, project: str) -> None:
        start_at = self._state.start_at(project)
        total_known = None

        while True:
            try:
                payload = self._client.search_issues(
                    project=project,
                    start_at=start_at,
                    max_results=self._scraper_settings.max_results_per_page,
                )
            except JiraClientError:
                LOGGER.exception("Halting project %s due to repeated request failures", project)
                raise

            issues: List[Dict] = payload.get("issues") or []
            total_known = payload.get("total", total_known)

            if not issues:
                LOGGER.info("No issues returned for project %s at startAt=%s", project, start_at)
                break

            processed_this_page = 0
            for issue in issues:
                issue_key = issue.get("key")
                if not issue_key:
                    LOGGER.warning("Skipping issue without key: %s", issue)
                    continue

                if self._state.should_skip_issue(project, issue_key):
                    LOGGER.debug("Skipping already processed issue %s", issue_key)
                    continue

                try:
                    record = self._transformer.transform(issue)
                except Exception:  # noqa: BLE001 - defensive: keep the scraper running
                    LOGGER.exception("Failed to transform issue %s", issue_key)
                    continue

                self._writer.write(record)
                self._state.mark_issue_processed(project, issue_key)
                processed_this_page += 1

                if self._raw_cache is not None:
                    try:
                        self._raw_cache.write(project, issue_key, issue)
                    except Exception:
                        LOGGER.exception("Failed to persist raw cache for %s", issue_key)

            start_at += len(issues)
            self._state.mark_page_complete(project, start_at)

            LOGGER.info(
                "Processed %s issues for project %s (startAt=%s)",
                processed_this_page,
                project,
                start_at,
            )

            if total_known is not None and start_at >= total_known:
                LOGGER.info("Reached end of backlog for project %s", project)
                break
