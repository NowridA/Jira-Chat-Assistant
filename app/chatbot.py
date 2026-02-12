"""Answer user questions using Jira knowledge store and LLM with sources."""
from __future__ import annotations

import logging
from typing import Any

from app.config import OPENAI_API_KEY, OPENAI_MODEL
from app.knowledge import KnowledgeStore

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = """You are a helpful assistant that answers questions about past Jira work.
You are given excerpts from existing Jira issues (summary, description, comments, status, resolution).
Your job is to:
1. Say whether the user's problem or request has likely been worked on before (and how).
2. Summarize relevant past approaches and solutions.
3. Always cite sources: include the Jira issue key and link (e.g. PROJ-123: <url>) for each piece of information.
4. If nothing relevant is found, say so clearly and suggest creating a new ticket.
Keep answers concise and actionable. Use bullet points for multiple tickets/solutions."""

USER_PROMPT_TEMPLATE = """Relevant Jira issues (past work):

{context}

---

User question: {question}

Answer based only on the context above. Include issue keys and links as sources."""


def build_context(search_results: list[dict], max_chars: int = 12000) -> str:
    """Format search results into a single context string for the LLM."""
    parts = []
    total = 0
    for r in search_results:
        block = (
            f"[{r.get('key', '')}] {r.get('summary', '')}\n"
            f"URL: {r.get('url', '')}\n"
            f"Status: {r.get('status', '')} | Resolution: {r.get('resolution', '')}\n"
            f"{r.get('text', '')}\n"
        )
        if total + len(block) > max_chars:
            break
        parts.append(block)
        total += len(block)
    return "\n---\n".join(parts) if parts else "No relevant issues found."


def answer_question(
    question: str,
    knowledge: KnowledgeStore | None = None,
    n_results: int = 8,
    openai_api_key: str | None = None,
    model: str | None = None,
) -> tuple[str, list[dict]]:
    """
    Answer a question using the knowledge store and OpenAI.
    Returns (answer_text, list of source dicts with key, summary, url).
    """
    knowledge = knowledge or KnowledgeStore()
    api_key = openai_api_key or OPENAI_API_KEY
    model = model or OPENAI_MODEL

    if not question.strip():
        return "Please ask a question about past Jira work (e.g. problem description or desired feature).", []

    # Semantic search
    results = knowledge.search(query=question.strip(), n_results=n_results)
    if not results:
        return (
            "I couldn't find any relevant past Jira issues for your question. "
            "Consider creating a new ticket to track this.",
            [],
        )

    context = build_context(results)
    user_prompt = USER_PROMPT_TEMPLATE.format(context=context, question=question)

    if not api_key:
        # Fallback: no LLM, just return summarized sources
        lines = [
            "I found these possibly relevant Jira issues (no LLM configured; add OPENAI_API_KEY for full answers):",
            "",
        ]
        for r in results:
            lines.append(f"• {r.get('key', '')}: {r.get('summary', '')}")
            lines.append(f"  {r.get('url', '')}")
        return "\n".join(lines), results

    try:
        from openai import OpenAI
        client = OpenAI(api_key=api_key)
        response = client.chat.completions.create(
            model=model,
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": user_prompt},
            ],
            max_tokens=1024,
        )
        answer = (response.choices[0].message.content or "").strip()
    except Exception as e:
        logger.exception("OpenAI request failed: %s", e)
        answer = (
            "I found relevant issues but couldn't generate an answer (LLM error). "
            "Here are the matches:\n\n"
        )
        for r in results:
            answer += f"• {r.get('key', '')}: {r.get('summary', '')}\n  {r.get('url', '')}\n"
        return answer, results

    return answer, results


def format_sources_for_chat(sources: list[dict]) -> str:
    """Optional: format sources as a short footer for Google Chat."""
    if not sources:
        return ""
    lines = ["Sources:"]
    for s in sources[:5]:
        lines.append(f"• {s.get('key', '')}: {s.get('url', '')}")
    return "\n".join(lines)
