from __future__ import annotations

import re
from dataclasses import dataclass
from html.parser import HTMLParser
from typing import Any, Dict, List, Sequence


class _HTMLToText(HTMLParser):
    """Minimal HTML to plain text converter."""

    def __init__(self) -> None:
        super().__init__()
        self._parts: List[str] = []

    def handle_data(self, data: str) -> None:
        if data.strip():
            self._parts.append(data)

    def handle_starttag(self, tag: str, attrs: Sequence[tuple[str, str | None]]) -> None:
        if tag in {"p", "br", "div", "li"}:
            self._parts.append("\n")

    def get_text(self) -> str:
        return _normalize_whitespace("".join(self._parts))


def _normalize_whitespace(value: str) -> str:
    return re.sub(r"[ \t\r\f\v]+", " ", value).strip()


def _html_to_text(value: str | None) -> str:
    if not value:
        return ""
    parser = _HTMLToText()
    parser.feed(value)
    return parser.get_text()


WIKI_REPLACEMENTS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\{code.*?\}(.*?)\{code\}", re.DOTALL), r"\1"),
    (re.compile(r"h[0-6]\.\s*"), ""),
    (re.compile(r"\*([^\*]+)\*"), r"\1"),
    (re.compile(r"{{([^}]*)}}"), r"\1"),
    (re.compile(r"\[\^?([^\]]+)\]"), r"\1"),
    (re.compile(r"\[([^\|\]]+)\|[^\]]+\]"), r"\1"),
    (re.compile(r"^\s*\*\s*", re.MULTILINE), "- "),
    (re.compile(r"^\s*#\s*", re.MULTILINE), "1. "),
)


def _jira_markup_to_text(value: str | None) -> str:
    if not value:
        return ""
    text = value
    for pattern, replacement in WIKI_REPLACEMENTS:
        text = pattern.sub(replacement, text)
    return _normalize_whitespace(text.replace("\r", " ").replace("\n", "\n"))


def _extract_user(field: Dict[str, Any] | None) -> Dict[str, str] | None:
    if not field:
        return None
    return {
        "display": field.get("displayName") or field.get("name") or "",
        "name": field.get("name") or "",
        "account_id": field.get("accountId") or "",
    }


def _extract_comments(issue: Dict[str, Any]) -> List[Dict[str, Any]]:
    comments = []
    raw_comments = (
        issue.get("renderedFields", {})
        .get("comment", {})
        .get("comments", [])
        or issue.get("fields", {})
        .get("comment", {})
        .get("comments", [])
    )
    for entry in raw_comments or []:
        body_html = entry.get("body")
        text = _html_to_text(body_html) if "<" in (body_html or "") else _jira_markup_to_text(body_html)
        comments.append(
            {
                "id": entry.get("id", ""),
                "author": entry.get("author", {}).get("displayName", ""),
                "created": entry.get("created", ""),
                "updated": entry.get("updated", ""),
                "body": text,
            }
        )
    return comments


@dataclass
class IssueTransformer:
    """
    Converts raw Jira issue payloads into structured records and derives a set
    of synthetic LLM-style tasks.
    """

    browse_base_url: str = "https://issues.apache.org/jira/browse/"

    def transform(self, issue: Dict[str, Any]) -> Dict[str, Any]:
        key = issue.get("key", "")
        fields = issue.get("fields", {})
        rendered_fields = issue.get("renderedFields", {})

        summary = fields.get("summary") or ""
        description_html = rendered_fields.get("description")
        description = (
            _html_to_text(description_html)
            if description_html
            else _jira_markup_to_text(fields.get("description"))
        )

        comments = _extract_comments(issue)
        project_data = fields.get("project") or {}
        project_key = project_data.get("key") or project_data.get("id") or ""

        record = {
            "id": key,
            "project": project_key,
            "title": summary,
            "status": (fields.get("status") or {}).get("name", ""),
            "priority": (fields.get("priority") or {}).get("name", ""),
            "assignee": _extract_user(fields.get("assignee")),
            "reporter": _extract_user(fields.get("reporter")),
            "labels": fields.get("labels") or [],
            "components": [component.get("name", "") for component in fields.get("components", []) or []],
            "created": fields.get("created", ""),
            "updated": fields.get("updated", ""),
            "resolution": (fields.get("resolution") or {}).get("name", ""),
            "url": f"{self.browse_base_url.rstrip('/')}/{key}" if key else "",
            "description": description,
            "comments": comments,
        }

        record["tasks"] = self._derive_tasks(record)
        return record

    def _derive_tasks(self, record: Dict[str, Any]) -> List[Dict[str, Any]]:
        description = record.get("description") or ""
        comments_text = "\n\n".join(
            f"{comment['author']}: {comment['body']}" for comment in record.get("comments", [])
        )

        context_blocks = [block for block in [description, comments_text] if block]
        context = "\n\n".join(context_blocks)

        tasks: List[Dict[str, Any]] = []
        if context and record.get("title"):
            tasks.append(
                {
                    "type": "summarization",
                    "prompt": "Summarize the following Jira issue for a changelog entry:\n\n"
                    + context,
                    "response": record["title"],
                }
            )

        if record.get("priority"):
            tasks.append(
                {
                    "type": "classification",
                    "category": "priority",
                    "prompt": f"Classify the priority of issue {record.get('id')} using the provided context.",
                    "labels": ["Blocker", "Critical", "Major", "Minor", "Trivial", "Unspecified"],
                    "response": record["priority"] or "Unspecified",
                }
            )

        if record.get("status"):
            tasks.append(
                {
                    "type": "qa",
                    "prompt": f"What is the current workflow status of issue {record.get('id')}?",
                    "response": record["status"],
                }
            )

        if record.get("labels"):
            tasks.append(
                {
                    "type": "extraction",
                    "field": "labels",
                    "prompt": "Extract all Jira labels mentioned for this issue from the context.",
                    "response": record["labels"],
                }
            )

        return tasks
