from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from typing import Any, Dict, Optional

import requests
from requests import Response
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from .config import RetryPolicy, ScraperSettings

LOGGER = logging.getLogger(__name__)


class JiraClientError(RuntimeError):
    """Raised when the Jira API cannot be accessed successfully."""


@dataclass(frozen=True)
class JiraClientSettings:
    base_url: str = "https://issues.apache.org/jira"


class JiraClient:
    """
    Thin wrapper around the Jira REST API that injects retry logic and helpful
    logging.
    """

    def __init__(
        self,
        scraper_settings: ScraperSettings,
        retry_policy: RetryPolicy,
        timeout_seconds: int = 30,
        *,
        base_url: str | None = None,
        session: Optional[requests.Session] = None,
    ) -> None:
        self._base_url = (base_url or JiraClientSettings.base_url).rstrip("/")
        self._scraper_settings = scraper_settings
        self._retry_policy = retry_policy
        self._timeout = timeout_seconds
        self._session = session or requests.Session()
        self._configure_http_adapter()

    # ------------------------------------------------------------------ #
    # Public API
    # ------------------------------------------------------------------ #
    def search_issues(
        self,
        project: str,
        start_at: int,
        max_results: int | None = None,
    ) -> Dict[str, Any]:
        params = {
            "jql": self._scraper_settings.jql_template.format(project=project),
            "startAt": start_at,
            "maxResults": max_results or self._scraper_settings.max_results_per_page,
            "fields": ",".join(self._scraper_settings.fields),
            "expand": ",".join(self._scraper_settings.expand),
        }

        return self._request_json("GET", "/rest/api/2/search", params=params)

    def fetch_issue(self, issue_key: str) -> Dict[str, Any]:
        params = {
            "fields": ",".join(self._scraper_settings.fields),
            "expand": ",".join(self._scraper_settings.expand),
        }
        return self._request_json("GET", f"/rest/api/2/issue/{issue_key}", params=params)

    # ------------------------------------------------------------------ #
    # Internal helpers
    # ------------------------------------------------------------------ #
    def _configure_http_adapter(self) -> None:
        # Allow urllib3 to retry idempotent requests for transient network errors.
        retry = Retry(
            total=self._retry_policy.max_attempts,
            backoff_factor=self._retry_policy.base_delay_seconds,
            status_forcelist=[429, 500, 502, 503, 504],
            allowed_methods=["GET", "HEAD"],
            raise_on_status=False,
        )
        adapter = HTTPAdapter(max_retries=retry)
        self._session.mount("https://", adapter)
        self._session.mount("http://", adapter)

    def _request_json(
        self, method: str, path: str, *, params: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        url = f"{self._base_url}{path}"
        attempt = 0

        while True:
            attempt += 1
            try:
                response = self._session.request(
                    method=method,
                    url=url,
                    params=params,
                    timeout=self._timeout,
                )
            except requests.RequestException as exc:
                LOGGER.warning("Request exception %s on attempt %s", exc, attempt)
                self._maybe_sleep(attempt, response=None)
                self._ensure_retry_allowed(attempt, cause=exc)
                continue

            if response.status_code >= 400:
                if response.status_code in (429, 500, 502, 503, 504):
                    LOGGER.warning(
                        "Received HTTP %s from %s (attempt %s)",
                        response.status_code,
                        url,
                        attempt,
                    )
                    self._maybe_sleep(attempt, response=response)
                    self._ensure_retry_allowed(attempt, response=response)
                    continue

                raise JiraClientError(
                    f"Request to {url} failed with HTTP {response.status_code}: {response.text}"
                )

            try:
                return response.json()
            except ValueError as exc:
                LOGGER.error("Failed to decode JSON body from %s: %s", url, exc)
                self._ensure_retry_allowed(attempt, response=response, cause=exc)
                self._maybe_sleep(attempt, response=response)

    def _ensure_retry_allowed(
        self,
        attempt: int,
        response: Response | None = None,
        cause: Exception | None = None,
    ) -> None:
        if attempt >= self._retry_policy.max_attempts:
            message = "Exceeded maximum retry attempts"
            if response is not None:
                message += f" (HTTP {response.status_code})"
            if cause:
                raise JiraClientError(f"{message}: {cause}") from cause
            raise JiraClientError(message)

    def _maybe_sleep(self, attempt: int, response: Response | None) -> None:
        delay = self._calculate_delay(attempt, response)
        if delay <= 0:
            return
        LOGGER.debug("Sleeping for %.2f seconds before retry", delay)
        time.sleep(delay)

    def _calculate_delay(self, attempt: int, response: Response | None) -> float:
        if response is not None:
            retry_after = response.headers.get("Retry-After")
            if retry_after:
                try:
                    return min(float(retry_after), self._retry_policy.max_delay_seconds)
                except ValueError:
                    LOGGER.debug("Invalid Retry-After header: %s", retry_after)

        delay = self._retry_policy.base_delay_seconds * (
            self._retry_policy.backoff_multiplier ** (attempt - 1)
        )
        return min(delay, self._retry_policy.max_delay_seconds)
