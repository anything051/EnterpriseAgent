"""Knowledge-base search adapter for the tool registry."""

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Protocol
from uuid import NAMESPACE_URL, UUID, uuid5

from enterprise_rag.core.citations import Candidate, verified_candidates
from enterprise_rag.core.documents import Scope
from enterprise_rag.core.ranking import bm25_rank
from enterprise_rag.core.service import RAGService

from ..tools.inventory import ToolFailure


@dataclass(frozen=True)
class KnowledgeHit:
    evidence_id: str
    content: str
    source_id: str
    locator: dict[str, Any]

    def as_dict(self) -> dict[str, Any]:
        return {"evidence_id": self.evidence_id, "content": self.content,
                "source_id": self.source_id, "locator": self.locator}


class KnowledgeBackend(Protocol):
    def search(self, query: str, k: int) -> list[KnowledgeHit]: ...


class RAGKnowledgeBackend:
    """Use the existing verified retrieval path and return only evidence-bound passages."""

    def __init__(self, rag: RAGService, scope: Scope, *, k: int = 5):
        self.rag = rag
        self.scope = scope
        self.k = k

    def search(self, query: str, k: int | None = None) -> list[KnowledgeHit]:
        try:
            candidates = verified_candidates(
                self.rag.retriever.search(self.scope, query, k or self.k), self.scope.id,
            )
        except Exception as error:
            raise ToolFailure("knowledge_unavailable") from error
        return [_hit_from_candidate(item) for item in candidates.values()]


def _hit_from_candidate(item: Candidate) -> KnowledgeHit:
    return KnowledgeHit(
        evidence_id=item.evidence_id,
        content=item.content,
        source_id=str(item.source_id),
        locator=item.locator.model_dump(mode="json"),
    )


class LocalKnowledgeSearch:
    """Deterministic BM25 retrieval over a committed Markdown knowledge file.

    This backend is used by the offline evaluation runner so that tool selection and SQL
    execution can be measured without requiring a second live embedding service.
    """

    def __init__(self, path: Path, *, document_id: str = "enterprise-031-knowledge"):
        text = path.read_text(encoding="utf-8")
        paragraphs = [part.strip() for part in text.split("\n\n") if part.strip()]
        if not paragraphs:
            raise ValueError("Knowledge file has no searchable paragraphs.")
        self.document_id = document_id
        self._ids = [uuid5(NAMESPACE_URL, f"{document_id}:{index}:{part}") for index, part in enumerate(paragraphs)]
        self._paragraphs = paragraphs

    def search(self, query: str, k: int = 5) -> list[KnowledgeHit]:
        corpus = list(zip(self._ids, self._paragraphs, strict=True))
        ranked = bm25_rank(query, corpus, max(1, k))
        by_id = {identifier: part for identifier, part in corpus}
        return [
            KnowledgeHit(
                evidence_id=identifier.hex,
                content=by_id[identifier],
                source_id=self.document_id,
                locator={"paragraph": index, "start": 0, "end": len(by_id[identifier])},
            )
            for index, identifier in enumerate(ranked)
        ]


class KnowledgeSearchTool:
    def __init__(self, backend: KnowledgeBackend | Callable[[str, int], list[KnowledgeHit]], *, k: int = 5):
        self.backend = backend
        self.k = k

    def __call__(self, query: str) -> list[KnowledgeHit]:
        try:
            if hasattr(self.backend, "search"):
                return list(self.backend.search(query, self.k))  # type: ignore[union-attr]
            return list(self.backend(query, self.k))  # type: ignore[operator]
        except ToolFailure:
            raise
        except Exception as error:
            raise ToolFailure("knowledge_unavailable") from error
