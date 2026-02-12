#!/usr/bin/env python3
"""One-off script to sync Jira issues into the knowledge store. Use when not running the server."""
import sys
from pathlib import Path

# Ensure app is importable
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.jira_client import JiraClient
from app.knowledge import KnowledgeStore
from app.config import JIRA_URL

def main():
    if not JIRA_URL:
        print("Set JIRA_URL, JIRA_EMAIL, JIRA_API_TOKEN in .env")
        sys.exit(1)
    client = JiraClient()
    knowledge = KnowledgeStore()
    docs = list(client.fetch_issues(max_results=2000))
    if not docs:
        print("No issues found.")
        return
    n = knowledge.index_issues(docs)
    print(f"Indexed {n} issues.")

if __name__ == "__main__":
    main()
