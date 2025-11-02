"""
Top-level package for the Apache Jira scraping pipeline.

The package exposes a small orchestration API via :func:`run_pipeline`
and an argparse powered CLI in :mod:`jira_scraper.cli`.
"""

from .runner import run_pipeline

__all__ = ["run_pipeline"]
