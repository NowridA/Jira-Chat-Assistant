"""Knowledge store: index Jira issues and run semantic search."""
from __future__ import annotations

import json
import logging
from pathlib import Path

from app.config import CHROMA_PERSIST_DIR
from app.jira_client import JiraIssueDoc

logger = logging.getLogger(__name__)

COLLECTION_NAME = "jira_issues"


def _doc_to_text(doc: JiraIssueDoc) -> str:
    """Single searchable text for embedding."""
    parts = [
        doc.summary,
        doc.description,
        f"Status: {doc.status}. Resolution: {doc.resolution}. Type: {doc.issue_type}.",
        doc.comments_text,
    ]
    if doc.labels:
        parts.append("Labels: " + ", ".join(doc.labels))
    return "\n".join(p for p in parts if p).strip() or doc.key


def _doc_to_metadata(doc: JiraIssueDoc) -> dict:
    return {
        "key": doc.key,
        "summary": doc.summary,
        "url": doc.url,
        "status": doc.status,
        "resolution": doc.resolution,
        "project": doc.project,
        "issue_type": doc.issue_type,
    }


class KnowledgeStore:
    """ChromaDB-backed store for Jira issues with semantic search."""

    def __init__(self, persist_dir: Path | None = None):
        self.persist_dir = Path(persist_dir or CHROMA_PERSIST_DIR)
        self.persist_dir.mkdir(parents=True, exist_ok=True)
        self._client = None
        self._collection = None
        self._embed_fn = None

    def _get_client(self):
        if self._client is None:
            import chromadb
            from chromadb.config import Settings
            self._client = chromadb.PersistentClient(
                path=str(self.persist_dir),
                settings=Settings(anonymized_telemetry=False),
            )
        return self._client

    def _get_embedding_function(self):
        if self._embed_fn is None:
            try:
                from chromadb.utils import embedding_functions
                self._embed_fn = embedding_functions.SentenceTransformerEmbeddingFunction(
                    model_name="all-MiniLM-L6-v2",
                )
            except Exception as e:
                logger.warning("SentenceTransformer not available, using default: %s", e)
                self._embed_fn = None  # ChromaDB default
        return self._embed_fn

    def _get_collection(self):
        if self._collection is None:
            client = self._get_client()
            ef = self._get_embedding_function()
            self._collection = client.get_or_create_collection(
                name=COLLECTION_NAME,
                embedding_function=ef,
                metadata={"description": "Jira issues for semantic search"},
            )
        return self._collection

    def index_issues(self, docs: list[JiraIssueDoc]) -> int:
        """Upsert issues into the store. Returns count indexed."""
        if not docs:
            return 0
        coll = self._get_collection()
        ids = [d.key for d in docs]
        documents = [_doc_to_text(d) for d in docs]
        metadatas = [_doc_to_metadata(d) for d in docs]
        # Chroma metadata values must be str, int, float or bool
        for m in metadatas:
            for k, v in m.items():
                if not isinstance(v, (str, int, float, bool)):
                    m[k] = str(v) if v is not None else ""
        coll.upsert(ids=ids, documents=documents, metadatas=metadatas)
        logger.info("Indexed %d issues into knowledge store", len(docs))
        return len(docs)

    def search(
        self,
        query: str,
        n_results: int = 10,
        where: dict | None = None,
    ) -> list[dict]:
        """
        Semantic search. Returns list of dicts with keys:
        key, summary, url, status, resolution, project, issue_type, text (snippet), distance.
        """
        coll = self._get_collection()
        result = coll.query(
            query_texts=[query],
            n_results=n_results,
            where=where,
            include=["documents", "metadatas", "distances"],
        )
        out = []
        if result["ids"] and result["ids"][0]:
            for i, id_ in enumerate(result["ids"][0]):
                meta = (result["metadatas"] or [[]])[0]
                meta = meta[i] if i < len(meta) else {}
                docs = (result["documents"] or [[]])[0]
                text = docs[i] if i < len(docs) else ""
                dist = (result["distances"] or [[]])[0]
                dist = dist[i] if i < len(dist) else None
                out.append({
                    "key": meta.get("key", id_),
                    "summary": meta.get("summary", ""),
                    "url": meta.get("url", ""),
                    "status": meta.get("status", ""),
                    "resolution": meta.get("resolution", ""),
                    "project": meta.get("project", ""),
                    "issue_type": meta.get("issue_type", ""),
                    "text": (text or "")[:2000],
                    "distance": dist,
                })
        return out

    def delete_by_keys(self, keys: list[str]) -> None:
        """Remove issues from the store (e.g. after webhook delete)."""
        if not keys:
            return
        coll = self._get_collection()
        coll.delete(ids=keys)
        logger.info("Deleted %d issues from knowledge store", len(keys))

    def count(self) -> int:
        """Approximate number of documents in the collection."""
        return self._get_collection().count()
