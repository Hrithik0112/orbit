"""Workspace-bound hybrid ranking over live claim revisions and aggregated insights."""

import hashlib
import math
import re
from dataclasses import dataclass
from typing import Literal
from uuid import UUID

from sqlalchemy import bindparam, select, text
from sqlalchemy.orm import Session

from orbit.db.models import CampaignInsight, Claim, RetrievalDocument

Method = Literal["lexical", "vector", "hybrid"]
SIZE = 128
WORDS = re.compile(r"[a-z0-9]{2,}")
SYNONYMS = {
    "sketch": "diagram",
    "drawing": "diagram",
    "diagrams": "diagram",
    "diagramming": "diagram",
    "signup": "conversion",
    "signups": "conversion",
    "converted": "conversion",
}


@dataclass(frozen=True)
class Evidence:
    source_id: UUID
    kind: Literal["claim", "insight"]
    title: str
    body: str
    revision: int | None = None
    source: str | None = None


def tokens(value: str) -> list[str]:
    return WORDS.findall(value.lower())


def embed(value: str) -> list[float]:
    # Fixed local feature embedding with synonym normalization, independent of model availability.
    result = [0.0] * SIZE
    for word in tokens(value):
        concept = SYNONYMS.get(word, word)
        for term, weight in [
            (concept, 2.0),
            *((concept[i : i + 3], 0.4) for i in range(max(0, len(concept) - 2))),
        ]:
            digest = hashlib.blake2b(term.encode(), digest_size=4).digest()
            result[int.from_bytes(digest[:2]) % SIZE] += weight if digest[2] % 2 else -weight
    norm = math.sqrt(sum(x * x for x in result))
    return [x / norm for x in result] if norm else result


def encode(vector: list[float]) -> str:
    return "[" + ",".join(f"{value:.7f}" for value in vector) + "]"


def corpus(db: Session, workspace_id: UUID, product_id: UUID | None) -> list[Evidence]:
    query = select(Claim).where(Claim.workspace_id == workspace_id, Claim.active.is_(True))
    if product_id:
        query = query.where(Claim.product_id == product_id)
    evidence = [
        Evidence(claim.id, "claim", claim.statement, claim.statement, claim.revision, claim.source)
        for claim in db.scalars(query.order_by(Claim.id).limit(500))
    ]
    for insight in db.scalars(
        select(CampaignInsight)
        .where(
            CampaignInsight.workspace_id == workspace_id,
        )
        .order_by(CampaignInsight.created_at.desc(), CampaignInsight.id)
        .limit(100)
    ):
        baseline, followup = insight.evidence["before"], insight.evidence["after"]
        rates = ", ".join(
            f"{arm['variant']}: {arm['converted']}/{arm['assigned']} trial signups"
            for arm in followup["arms"]
        )
        body = (
            f"Trial conversion and budget allocation experiment ({baseline['provenance']}). "
            f"Follow-up: {rates}. {insight.limitations}"
        )
        evidence.append(Evidence(insight.id, "insight", "Trial signup experiment", body))
    return evidence


def _postgres_ranks(
    db: Session,
    workspace_id: UUID,
    query: str,
    docs: list[Evidence],
    method: Method,
) -> tuple[list[UUID], list[UUID]]:
    # Separate lists are projected server-side, then fused with reciprocal ranks.
    cached = {
        (doc.kind, doc.source_id): doc
        for doc in db.scalars(
            select(RetrievalDocument).where(
                RetrievalDocument.workspace_id == workspace_id,
            )
        )
    }
    active = []
    for item in docs:
        record = cached.get((item.kind, item.source_id))
        if record is None:
            record = RetrievalDocument(
                workspace_id=workspace_id,
                kind=item.kind,
                source_id=item.source_id,
                title=item.title,
                body=item.body,
                embedding=encode(embed(item.title + " " + item.body)),
            )
            db.add(record)
        elif (record.title, record.body) != (item.title, item.body):
            record.title, record.body = item.title, item.body
            record.embedding = encode(embed(item.title + " " + item.body))
        active.append(record)
    db.flush()
    params = {
        "workspace": workspace_id,
        "ids": [row.id for row in active],
        "q": query,
        "embedding": encode(embed(query)),
    }
    scope = " FROM retrieval_documents WHERE workspace_id = :workspace AND id IN :ids "
    fts = "to_tsvector('english', title || ' ' || body)"
    ts_query = "plainto_tsquery('english', :q)"
    distance = "(CAST(embedding AS vector(128)) <=> CAST(:embedding AS vector(128)))"

    def execute(expression: str) -> list[UUID]:
        sql = text("SELECT id" + scope + expression).bindparams(bindparam("ids", expanding=True))
        return list(db.scalars(sql, params))

    lexical = (
        execute(f"AND {fts} @@ {ts_query} ORDER BY ts_rank({fts}, {ts_query}) DESC, id LIMIT 40")
        if method != "vector"
        else []
    )
    semantic = (
        execute(f"AND {distance} < 0.85 ORDER BY {distance}, id LIMIT 40")
        if method != "lexical"
        else []
    )
    by_id = {row.id: row.source_id for row in active}
    return [by_id[key] for key in lexical], [by_id[key] for key in semantic]


def retrieve(
    db: Session,
    workspace_id: UUID,
    query: str,
    *,
    product_id: UUID | None = None,
    method: Method = "hybrid",
    limit: int = 8,
) -> list[Evidence]:
    documents = corpus(db, workspace_id, product_id)
    if not documents or not tokens(query):
        return []
    if db.get_bind().dialect.name == "postgresql":
        lexical, semantic = _postgres_ranks(db, workspace_id, query, documents, method)
    else:
        # SQLite test adapter uses the same vectors and a small local lexical ranking.
        needle = set(tokens(query))
        vector = embed(query)
        lex = [
            (len(needle.intersection(tokens(doc.title + " " + doc.body))), doc.source_id)
            for doc in documents
        ]
        sem = [
            (
                sum(a * b for a, b in zip(vector, embed(doc.title + " " + doc.body), strict=True)),
                doc.source_id,
            )
            for doc in documents
        ]
        lexical = (
            [key for rank, key in sorted(lex, reverse=True) if rank] if method != "vector" else []
        )
        semantic = (
            [key for rank, key in sorted(sem, reverse=True) if rank > 0.15]
            if method != "lexical"
            else []
        )
    fused: dict[UUID, float] = {}
    for ids in (lexical, semantic):
        for i, source_id in enumerate(ids, 1):
            fused[source_id] = fused.get(source_id, 0) + 1 / (60 + i)
    by_source = {doc.source_id: doc for doc in documents}
    return [by_source[key] for key in sorted(fused, key=lambda key: (-fused[key], key))[:limit]]
