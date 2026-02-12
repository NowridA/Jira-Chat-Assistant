"""Google Chat HTTP endpoint and Jira sync/webhook endpoints."""
from __future__ import annotations

import logging
from typing import Any

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse

from app.chatbot import answer_question
from app.config import JIRA_URL
from app.jira_client import JiraClient, JiraIssueDoc
from app.knowledge import KnowledgeStore

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

app = FastAPI(title="Jira Chat Assistant")
knowledge = KnowledgeStore()
jira_client: JiraClient | None = None


def _get_jira_client() -> JiraClient | None:
    global jira_client
    if jira_client is None and JIRA_URL:
        try:
            jira_client = JiraClient()
        except Exception as e:
            logger.warning("Jira client not available: %s", e)
    return jira_client


def _get_user_message(event: dict) -> str:
    """Extract user message text from Google Chat event."""
    msg = event.get("message") or {}
    text = msg.get("text") or ""
    # Bot mentions may appear in text; strip them for the query
    if isinstance(text, str):
        return text.strip()
    return ""


def _chat_message_response(text: str, sources: list[dict] | None = None) -> dict:
    """Build a Chat API Message for synchronous reply."""
    if not text:
        text = "I didn't understand. Ask something like: 'Has we ever fixed login timeout errors?'"
    # Optional: add source links as a card section
    if sources and len(sources) <= 5:
        widgets = [{"textParagraph": {"text": text}}]
        for s in sources[:5]:
            link = s.get("url", "")
            key = s.get("key", "")
            summary = (s.get("summary", "") or "")[:80]
            if link:
                widgets.append({
                    "decoratedText": {
                        "topLabel": key,
                        "text": summary,
                        "button": {
                            "text": "Open in Jira",
                            "onClick": {"openLink": {"url": link}},
                        },
                    },
                })
        return {
            "text": text,
            "cardsV2": [
                {
                    "cardId": "jira-sources",
                    "card": {
                        "name": "Jira Assistant",
                        "header": {"title": "Answer"},
                        "sections": [{"widgets": widgets}],
                    },
                },
            ],
        }
    return {"text": text}


@app.get("/")
def root():
    return {"service": "jira-chat-assistant", "status": "ok"}


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/")
async def chat_endpoint(request: Request) -> Response:
    """
    Google Chat sends interaction events here (HTTP endpoint).
    Handle MESSAGE by answering from Jira knowledge; ADDED_TO_SPACE with welcome.
    """
    try:
        event = await request.json()
    except Exception as e:
        logger.warning("Invalid JSON body: %s", e)
        return JSONResponse({"text": "Invalid request."}, status_code=400)

    event_type = event.get("type") or ""

    if event_type == "ADDED_TO_SPACE":
        return JSONResponse({
            "text": (
                "Hi! I'm the Jira Assistant. Ask me anything before creating a new ticket — "
                "e.g. 'Has we fixed login timeout before?' or 'What was the approach for SSO errors?' "
                "I'll search past Jira issues and suggest solutions with links."
            ),
        })

    if event_type == "REMOVED_FROM_SPACE":
        return JSONResponse({})

    if event_type == "MESSAGE":
        user_text = _get_user_message(event)
        if not user_text:
            return JSONResponse(_chat_message_response("Please type a question (e.g. a problem or feature you're considering)."))
        answer, sources = answer_question(user_text, knowledge=knowledge)
        return JSONResponse(_chat_message_response(answer, sources))

    # Slash commands / CARD_CLICKED etc. can be added later
    return JSONResponse({"text": "Event type not handled."})


@app.post("/sync")
async def sync_jira():
    """
    Sync Jira issues into the knowledge store.
    Call periodically (e.g. cron) or after bulk import. Requires JIRA_* env.
    """
    client = _get_jira_client()
    if not client:
        return JSONResponse(
            {"error": "Jira not configured. Set JIRA_URL, JIRA_EMAIL, JIRA_API_TOKEN."},
            status_code=503,
        )
    try:
        docs: list[JiraIssueDoc] = []
        for doc in client.fetch_issues(max_results=2000):
            docs.append(doc)
        if not docs:
            return JSONResponse({"message": "No issues found.", "indexed": 0})
        indexed = knowledge.index_issues(docs)
        return JSONResponse({"message": "Sync complete.", "indexed": indexed})
    except Exception as e:
        logger.exception("Sync failed: %s", e)
        return JSONResponse({"error": str(e)}, status_code=500)


@app.post("/webhook/jira")
async def jira_webhook(request: Request):
    """
    Optional: Jira sends webhooks here when issues are created/updated/deleted.
    Register this URL in Jira (Settings → System → WebHooks). Real-time updates.
    """
    try:
        payload = await request.json()
    except Exception:
        payload = {}
    webhook_event = payload.get("webhookEvent") or ""
    issue_key = None
    issue = payload.get("issue") or {}
    if isinstance(issue, dict):
        issue_key = issue.get("key")
    if not issue_key:
        return Response(status_code=200)
    if "issue_deleted" in webhook_event or "jira:issue_deleted" in webhook_event:
        knowledge.delete_by_keys([issue_key])
        return Response(status_code=200)
    client = _get_jira_client()
    if client:
        doc = client.get_issue_by_key(issue_key)
        if doc:
            knowledge.index_issues([doc])
    return Response(status_code=200)


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8080)
