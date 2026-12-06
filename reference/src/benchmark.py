from __future__ import annotations

from dataclasses import dataclass
import math
import time
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple, Union

from .assistant import EvidenceRAGAssistant


@dataclass(frozen=True)
class EvalCase:
    """Single offline evaluation case for retrieval quality and refusal accuracy."""

    case_id: str
    user: str
    question: str
    expected_doc_ids: Tuple[str, ...] = ()
    expect_refusal: bool = False
    relevance_grades: Tuple[Tuple[str, float], ...] = ()

    def grade_map(self) -> Dict[str, float]:
        if self.relevance_grades:
            return {doc_id: float(grade) for doc_id, grade in self.relevance_grades}
        return {doc_id: 1.0 for doc_id in self.expected_doc_ids}


@dataclass(frozen=True)
class QueryMetrics:
    """Per-query offline retrieval, grounding, refusal, and latency measurements."""

    case_id: str
    user: str
    status: str
    expect_refusal: bool
    refusal_correct: bool
    retrieved_doc_ids: Tuple[str, ...]
    recall_at_k: float
    reciprocal_rank: float
    ndcg_at_k: float
    citations_verified: bool
    latency_ms: float

    def to_dict(self) -> Dict[str, Any]:
        return {
            "case_id": self.case_id,
            "user": self.user,
            "status": self.status,
            "expect_refusal": self.expect_refusal,
            "refusal_correct": self.refusal_correct,
            "retrieved_doc_ids": list(self.retrieved_doc_ids),
            "recall_at_k": round(self.recall_at_k, 4),
            "reciprocal_rank": round(self.reciprocal_rank, 4),
            "ndcg_at_k": round(self.ndcg_at_k, 4),
            "citations_verified": self.citations_verified,
            "latency_ms": round(self.latency_ms, 3),
        }


@dataclass(frozen=True)
class BenchmarkSummary:
    """Aggregated offline benchmark report with IR metrics and latency percentiles."""

    k: int
    total_cases: int
    retrieval_cases: int
    refusal_cases: int
    mean_recall_at_k: float
    mrr: float
    mean_ndcg_at_k: float
    refusal_accuracy: float
    citation_pass_rate: float
    p50_ms: float
    p95_ms: float
    max_ms: float
    per_query: Tuple[QueryMetrics, ...]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "k": self.k,
            "total_cases": self.total_cases,
            "retrieval_cases": self.retrieval_cases,
            "refusal_cases": self.refusal_cases,
            "mean_recall_at_k": round(self.mean_recall_at_k, 4),
            "mrr": round(self.mrr, 4),
            "mean_ndcg_at_k": round(self.mean_ndcg_at_k, 4),
            "refusal_accuracy": round(self.refusal_accuracy, 4),
            "citation_pass_rate": round(self.citation_pass_rate, 4),
            "p50_ms": round(self.p50_ms, 3),
            "p95_ms": round(self.p95_ms, 3),
            "max_ms": round(self.max_ms, 3),
            "per_query": [item.to_dict() for item in self.per_query],
        }


def _unique_in_order(doc_ids: Sequence[str], limit: Optional[int] = None) -> List[str]:
    seen = set()
    ordered: List[str] = []
    for doc_id in doc_ids:
        if doc_id in seen:
            continue
        seen.add(doc_id)
        ordered.append(doc_id)
        if limit is not None and len(ordered) >= limit:
            break
    return ordered


def recall_at_k(
    retrieved_doc_ids: Sequence[str],
    expected_doc_ids: Sequence[str],
    k: int,
) -> float:
    """Compute Recall@K over unique top-K retrieved document IDs."""
    if type(k) is not int or k < 1:
        raise ValueError("k must be a positive integer")
    expected_set = set(expected_doc_ids)
    if not expected_set:
        return 0.0
    top_k_docs = _unique_in_order(retrieved_doc_ids, limit=k)
    hits = len(set(top_k_docs) & expected_set)
    return hits / float(len(expected_set))


def reciprocal_rank(
    retrieved_doc_ids: Sequence[str],
    expected_doc_ids: Sequence[str],
    k: Optional[int] = None,
) -> float:
    """Compute Reciprocal Rank (1/rank of the first relevant unique document)."""
    if k is not None and (type(k) is not int or k < 1):
        raise ValueError("k must be a positive integer when provided")
    expected_set = set(expected_doc_ids)
    if not expected_set:
        return 0.0
    ranked = _unique_in_order(retrieved_doc_ids, limit=k)
    for rank, doc_id in enumerate(ranked, start=1):
        if doc_id in expected_set:
            return 1.0 / float(rank)
    return 0.0


def ndcg_at_k(
    retrieved_doc_ids: Sequence[str],
    relevance_grades: Union[Mapping[str, float], Sequence[str]],
    k: int,
) -> float:
    """Compute Normalized Discounted Cumulative Gain (NDCG@K) with binary or graded gains."""
    if type(k) is not int or k < 1:
        raise ValueError("k must be a positive integer")
    if isinstance(relevance_grades, Mapping):
        grades = {doc_id: float(g) for doc_id, g in relevance_grades.items() if float(g) > 0.0}
    else:
        grades = {doc_id: 1.0 for doc_id in relevance_grades}
    if not grades:
        return 0.0

    ranked = _unique_in_order(retrieved_doc_ids, limit=k)
    dcg = 0.0
    for rank, doc_id in enumerate(ranked, start=1):
        rel = grades.get(doc_id, 0.0)
        if rel > 0.0:
            dcg += (math.pow(2.0, rel) - 1.0) / math.log2(rank + 1.0)

    ideal_rels = sorted(grades.values(), reverse=True)[:k]
    idcg = sum(
        (math.pow(2.0, rel) - 1.0) / math.log2(rank + 1.0)
        for rank, rel in enumerate(ideal_rels, start=1)
    )
    return (dcg / idcg) if idcg > 0.0 else 0.0


def percentile_ms(samples_ms: Sequence[float], percentile: float) -> float:
    """Compute a deterministic linear-interpolated latency percentile in milliseconds."""
    if not isinstance(percentile, (int, float)) or not 0.0 <= float(percentile) <= 100.0:
        raise ValueError("percentile must be within 0..100")
    if not samples_ms:
        return 0.0
    ordered = sorted(float(v) for v in samples_ms)
    if ordered[0] < 0.0:
        raise ValueError("latency samples must be non-negative")
    n = len(ordered)
    if n == 1:
        return ordered[0]
    pos = (float(percentile) / 100.0) * (n - 1)
    low = math.floor(pos)
    high = math.ceil(pos)
    if low == high:
        return ordered[low]
    weight = pos - low
    return ordered[low] + (ordered[high] - ordered[low]) * weight


def run_retrieval_benchmark(
    assistant: EvidenceRAGAssistant,
    cases: Sequence[EvalCase],
    k: int = 3,
    *,
    max_per_doc: int = 1,
) -> BenchmarkSummary:
    """Run an offline retrieval & latency benchmark against EvidenceRAGAssistant."""
    if not cases:
        raise ValueError("cases must not be empty")
    if type(k) is not int or not 1 <= k <= 5:
        raise ValueError("k must be an integer in 1..5")

    per_query: List[QueryMetrics] = []
    latencies: List[float] = []
    retrieval_recalls: List[float] = []
    retrieval_rrs: List[float] = []
    retrieval_ndcgs: List[float] = []
    refusal_cases = 0

    for case in cases:
        started = time.perf_counter()
        res = assistant.answer(case.user, case.question, top_k=k, max_per_doc=max_per_doc)
        elapsed_ms = (time.perf_counter() - started) * 1000.0
        latencies.append(elapsed_ms)

        retrieved_docs = tuple(_unique_in_order([c.doc_id for c in res.citations], limit=k))
        is_refusal = res.status == "insufficient_evidence"
        refusal_correct = is_refusal == case.expect_refusal

        if case.expect_refusal:
            refusal_cases += 1
            q_recall = 0.0
            q_rr = 0.0
            q_ndcg = 0.0
        else:
            grades = case.grade_map()
            expected = tuple(grades.keys())
            q_recall = recall_at_k(retrieved_docs, expected, k=k)
            q_rr = reciprocal_rank(retrieved_docs, expected, k=k)
            q_ndcg = ndcg_at_k(retrieved_docs, grades, k=k)
            retrieval_recalls.append(q_recall)
            retrieval_rrs.append(q_rr)
            retrieval_ndcgs.append(q_ndcg)

        per_query.append(
            QueryMetrics(
                case_id=case.case_id,
                user=case.user,
                status=res.status,
                expect_refusal=case.expect_refusal,
                refusal_correct=refusal_correct,
                retrieved_doc_ids=retrieved_docs,
                recall_at_k=q_recall,
                reciprocal_rank=q_rr,
                ndcg_at_k=q_ndcg,
                citations_verified=res.trace.citations_verified,
                latency_ms=elapsed_ms,
            )
        )

    retrieval_count = len(retrieval_recalls)
    total_count = len(per_query)
    return BenchmarkSummary(
        k=k,
        total_cases=total_count,
        retrieval_cases=retrieval_count,
        refusal_cases=refusal_cases,
        mean_recall_at_k=(sum(retrieval_recalls) / retrieval_count) if retrieval_count else 0.0,
        mrr=(sum(retrieval_rrs) / retrieval_count) if retrieval_count else 0.0,
        mean_ndcg_at_k=(sum(retrieval_ndcgs) / retrieval_count) if retrieval_count else 0.0,
        refusal_accuracy=sum(1 for m in per_query if m.refusal_correct) / float(total_count),
        citation_pass_rate=sum(1 for m in per_query if m.citations_verified) / float(total_count),
        p50_ms=percentile_ms(latencies, 50.0),
        p95_ms=percentile_ms(latencies, 95.0),
        max_ms=max(latencies),
        per_query=tuple(per_query),
    )
