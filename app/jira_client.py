"""Jira API client: fetch issues for indexing and optional webhook handling."""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Iterator

from app.config import JIRA_API_TOKEN, JIRA_EMAIL, JIRA_JQL, JIRA_URL

logger = logging.getLogger(__name__)


@dataclass
class JiraIssueDoc:
    """Flattened issue data for the knowledge store."""
    key: str
    summary: str
    description: str
    status: str
    resolution: str
    issue_type: str
    project: str
    created: str
    updated: str
    url: str
    comments_text: str
    labels: list[str]


def _strip_html(text: str | None) -> str:
    if not text:
        return ""
    # Minimal strip: remove common Jira HTML tags
    import re
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def _get_text(obj: Any) -> str:
    if obj is None:
        return ""
    if isinstance(obj, str):
        return _strip_html(obj)
    if isinstance(obj, dict):
        return _get_text(obj.get("content", []))
    if isinstance(obj, list):
        parts = []
        for item in obj:
            if isinstance(item, dict):
                if item.get("type") == "paragraph" and "content" in item:
                    for c in item["content"]:
                        if isinstance(c, dict) and c.get("type") == "text":
                            parts.append(c.get("text", ""))
                elif item.get("type") == "text":
                    parts.append(item.get("text", ""))
            elif isinstance(item, str):
                parts.append(item)
        return " ".join(parts)
    return str(obj)


def _build_issue_url(base_url: str, key: str) -> str:
    base = base_url.rstrip("/")
    return f"{base}/browse/{key}"


class JiraClient:
    """Fetch issues from Jira for indexing."""

    def __init__(
        self,
        url: str | None = None,
        email: str | None = None,
        api_token: str | None = None,
        jql: str | None = None,
    ):
        self.url = (url or JIRA_URL).rstrip("/")
        self.email = email or JIRA_EMAIL
        self.api_token = api_token or JIRA_API_TOKEN
        self.jql = jql or JIRA_JQL
        self._jira = None

    @property
    def jira(self):
        if self._jira is None:
            try:
                from atlassian import Jira
                self._jira = Jira(
                    url=self.url,
                    username=self.email,
                    password=self.api_token,
                )
            except Exception as e:
                logger.exception("Failed to create Jira client: %s", e)
                raise
        return self._jira

    def fetch_issues(
        self,
        jql: str | None = None,
        max_results: int = 500,
        fields: list[str] | None = None,
    ) -> Iterator[JiraIssueDoc]:
        """Yield issues as JiraIssueDoc for indexing."""
        query = jql or self.jql
        req_fields = fields or [
            "summary", "description", "status", "resolution", "issuetype",
            "project", "created", "updated", "comment", "labels",
        ]
        start_at = 0
        while True:
            try:
                # atlassian-python-api: jql() returns dict with "issues" and "total"
                result = self.jira.jql(
                    query,
                    start=start_at,
                    limit=min(100, max_results - start_at),
                )
            except TypeError:
                # Library may only accept (jql_string); fetch in one go and paginate manually
                result = self.jira.jql(query)
                issues = result.get("issues") or []
                for raw in issues[: max_results]:
                    doc = self._issue_to_doc(raw)
                    if doc:
                        yield doc
                return
            except Exception as e:
                logger.exception("Jira JQL request failed: %s", e)
                raise
            issues = result.get("issues") or []
            if not issues:
                break
            for raw in issues:
                doc = self._issue_to_doc(raw)
                if doc:
                    yield doc
            start_at += len(issues)
            if start_at >= result.get("total", 0) or start_at >= max_results:
                break

    def _issue_to_doc(self, raw: dict) -> JiraIssueDoc | None:
        try:
            key = raw.get("key", "")
            fields = raw.get("fields") or {}
            project = (fields.get("project") or {})
            if isinstance(project, dict):
                project_key = project.get("key", "")
            else:
                project_key = str(project)
            status = (fields.get("status") or {})
            status_name = status.get("name", "") if isinstance(status, dict) else str(status)
            resolution = (fields.get("resolution") or {})
            resolution_name = resolution.get("name", "") if isinstance(resolution, dict) else (resolution or "")
            issuetype = (fields.get("issuetype") or {})
            type_name = issuetype.get("name", "") if isinstance(issuetype, dict) else str(issuetype)
            comments = fields.get("comment", {}) or {}
            comment_list = comments.get("comments", []) if isinstance(comments, dict) else []
            comments_text = " ".join(
                _get_text(c.get("body")) for c in comment_list
            )
            description = _get_text(fields.get("description"))
            labels = list(fields.get("labels") or [])
            return JiraIssueDoc(
                key=key,
                summary=(fields.get("summary") or "").strip(),
                description=description,
                status=status_name,
                resolution=resolution_name or "",
                issue_type=type_name,
                project=project_key,
                created=(fields.get("created") or ""),
                updated=(fields.get("updated") or ""),
                url=_build_issue_url(self.url, key),
                comments_text=comments_text.strip(),
                labels=labels,
            )
        except Exception as e:
            logger.warning("Skip issue %s: %s", raw.get("key"), e)
            return None

    def get_issue_by_key(self, key: str) -> JiraIssueDoc | None:
        """Fetch a single issue by key (e.g. after webhook)."""
        try:
            raw = self.jira.issue(key, expand="renderedFields")
            return self._issue_to_doc(raw)
        except Exception as e:
            logger.warning("Failed to fetch issue %s: %s", key, e)
            return None
