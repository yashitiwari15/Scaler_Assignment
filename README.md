# Apache Jira Scraping Pipeline

## Overview

This repository contains a resumable data ingestion pipeline that downloads public issues from Apache's Jira instance and converts them into JSONL records ready for LLM pre‑training or fine‑tuning. The tool handles pagination, rate limits, transient failures, and incomplete data while emitting derived downstream tasks such as summarisation, classification, and question answering prompts.

Use the pipeline to collect data from any three (or more) Apache projects by supplying their Jira project keys (for example `HADOOP`, `SPARK`, `KAFKA`).



## Quick Start

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e .

# Scrape three projects into data/processed/issues.jsonl
jira-scraper \
  --projects HADOOP SPARK KAFKA \
  --output data/processed/issues.jsonl \
  --state state/checkpoint.json
```

The first run downloads all historical issues for the selected projects. Subsequent runs resume from the checkpoint in `state/checkpoint.json`, only fetching issues that have not yet been transformed.

### Command-line options

* `--projects / --project-file`: Provide project keys directly or via a newline-delimited file.
* `--output`: JSONL output path (created automatically).
* `--state`: Persistent state file that tracks progress.
* `--raw-cache`: Directory that receives the raw JSON payload per issue for auditing or re-processing (disable via `--disable-raw-cache`).
* `--max-results`: Page size for the Jira search API (defaults to 50; Jira caps at 100).
* Retry controls (`--max-attempts`, `--base-delay`, `--backoff-multiplier`, `--max-delay`) and `--timeout` tweak resilience characteristics.
* `--log-level`: Toggle verbosity (`DEBUG` is helpful during development).

Cancel a run at any time; re-running the same command restarts from the last committed checkpoint. If you prefer not to install the console script, invoke the module directly with `python -m jira_scraper.cli --projects ...` (the editable install makes the package importable).

## Architecture

```
src/jira_scraper/
├── cli.py           # Argument parsing, logging configuration
├── config.py        # Dataclasses for scraper + pipeline settings
├── jira_client.py   # HTTP wrapper with retry/backoff logic
├── runner.py        # Public orchestration entry point
├── scraper.py       # Coordinates pagination and streaming writes
├── state.py         # JSON-backed checkpoint store (resumable runs)
├── transformer.py   # Cleans data and derives synthetic LLM tasks
└── writers.py       # JSONL writer and raw issue cache utilities
```

### Control Flow

1. `cli.py` normalises project keys and builds configuration objects.
2. `runner.run_pipeline` wires together the `JiraClient`, `StateStore`, `IssueTransformer`, and writers.
3. `scraper.JiraScraper` pages through `/rest/api/2/search`, writing each transformed issue to JSONL and optionally storing the raw payload.
4. `state.StateStore` tracks `startAt` offsets and processed issue keys per project, persisting after every issue to guarantee crash-safe progress.

## Data Transformation

Each JSON line follows the schema below:

```json
{
  "id": "HADOOP-12345",
  "project": "HADOOP",
  "title": "Fix race condition in namenode startup",
  "status": "Resolved",
  "priority": "Major",
  "assignee": {"display": "Alice Admin", "name": "alice", "account_id": "123"},
  "reporter": {"display": "Bob Builder", "name": "bob", "account_id": "456"},
  "labels": ["hdfs", "regression"],
  "components": ["namenode"],
  "created": "2020-04-10T09:12:34.000+0000",
  "updated": "2020-04-11T16:30:00.000+0000",
  "resolution": "Fixed",
  "url": "https://issues.apache.org/jira/browse/HADOOP-12345",
  "description": "Plain-text description (HTML and wiki markup removed)",
  "comments": [
    {"id": "1234", "author": "Charlie", "created": "...", "updated": "...", "body": "Plain-text comment"}
  ],
  "tasks": [
    {"type": "summarization", "prompt": "...", "response": "..."},
    {"type": "classification", "category": "priority", "prompt": "...", "labels": [...], "response": "..."},
    {"type": "qa", "prompt": "...", "response": "..."},
    {"type": "extraction", "field": "labels", "prompt": "...", "response": ["hdfs", "regression"]}
  ]
}
```

The transformer prefers `renderedFields` HTML, stripping tags via a lightweight parser. If unavailable it falls back to Jira wiki markup with regex-driven cleanup. Comments are aggregated as plain text and concatenated to build task contexts. Synthetic tasks provide ready-made prompts for LLM experimentation:

* **Summarisation**: Title-level summary derived from the description + comments context.
* **Classification**: Predict the Jira priority label from textual context.
* **QA**: Direct question about the workflow status for retrieval-style fine-tuning.
* **Extraction**: Label extraction producing the label set verbatim (useful for span-based tasks).

## Resilience & Edge Cases

* **HTTP resiliency**: The HTTP adapter and custom loop retry on timeouts, 429, and 5xx responses with exponential backoff, respecting `Retry-After`.
* **Timeouts**: Configurable per-request timeout (default 30s) aborts hung connections.
* **Malformed payloads**: Transformation exceptions are caught per issue, logged, and skipped without halting the overall run.
* **Resume support**: A JSON checkpoint stores pagination offsets and processed issue keys. Each successful write persists immediately (atomic temp-file replace) so that crashes or reboots never lose progress.
* **Duplicate avoidance**: The state store tracks processed issue keys and skips them when a run restarts mid-page.
* **Raw cache**: Optional raw JSON copies make it easy to re-transform without re-scraping or to inspect data anomalies.

## Optimisation Decisions

* **Streaming writes** avoid holding large datasets in memory; issues are immediately transformed and flushed to disk.
* **Configurable page size** allows tuning for throughput vs. server load. The default (50) remains friendly to shared infrastructure.
* **Stateless HTTP session** re-use keeps TCP connections warm while honouring retries via `urllib3`'s adapter.
* **Modular transformer** makes it straightforward to extend derived tasks or plug in richer cleaning strategies.

## Future Improvements

1. Introduce async batching (e.g. `httpx.AsyncClient`) for higher throughput while keeping concurrency limits configurable.
2. Add a validation mode that reprocesses the raw cache to verify schema compliance and detect drift.
3. Expand task generation with summarisation heuristics (e.g. TextRank) and conversation-style prompts derived from comment threads.
4. Expose metrics (success counts, retry rates, throughput) via Prometheus or structured logs for monitoring long-running jobs.
5. Package as a Docker image with baked-in schedules for easier orchestration (Airflow / Prefect integration).

## Contributing & Development Notes

* All code lives in `src/jira_scraper`; invoke `python -m jira_scraper.cli --help` for usage.
* The pipeline writes ASCII JSON by default to keep files portable; adjust `JsonlWriter` if UTF‑8 escaping is undesirable.
* Unit tests can be added under `tests/` – mock the `JiraClient` to avoid live network calls during CI.
