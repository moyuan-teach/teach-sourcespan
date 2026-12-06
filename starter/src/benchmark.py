from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Mapping, Optional, Sequence, Tuple, Union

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


def recall_at_k(
    retrieved_doc_ids: Sequence[str],
    expected_doc_ids: Sequence[str],
    k: int,
) -> float:
    # TODO(chapter-7): 校验 k 为正整数，对 retrieved_doc_ids 去重截取前 k 个，
    # 计算命中 expected_doc_ids 的比例（expected 为空时返回 0.0）。
    raise NotImplementedError("Implement recall_at_k in Chapter 7")


def reciprocal_rank(
    retrieved_doc_ids: Sequence[str],
    expected_doc_ids: Sequence[str],
    k: Optional[int] = None,
) -> float:
    # TODO(chapter-7): 在去重排序结果（可选截断前 k）中找到首个命中的相关文档，
    # 返回 1.0 / rank，未命中则返回 0.0。
    raise NotImplementedError("Implement reciprocal_rank in Chapter 7")


def ndcg_at_k(
    retrieved_doc_ids: Sequence[str],
    relevance_grades: Union[Mapping[str, float], Sequence[str]],
    k: int,
) -> float:
    # TODO(chapter-7): 支持二值序列与多级分值映射，按 (2**rel - 1) / log2(rank + 1)
    # 计算 DCG@K 与 IDCG@K 并返回归一化结果 NDCG@K。
    raise NotImplementedError("Implement ndcg_at_k in Chapter 7")


def percentile_ms(samples_ms: Sequence[float], percentile: float) -> float:
    # TODO(chapter-7): 校验 percentile 在 [0, 100] 且延迟非负，
    # 对排序样本执行线性插值计算 P50/P95 等延迟分位数。
    raise NotImplementedError("Implement percentile_ms in Chapter 7")


def run_retrieval_benchmark(
    assistant: EvidenceRAGAssistant,
    cases: Sequence[EvalCase],
    k: int = 3,
    *,
    max_per_doc: int = 1,
) -> BenchmarkSummary:
    # TODO(chapter-7): 遍历黄金评测集调用 assistant.answer()，采集端到端延迟，
    # 分别统计正样本 Recall@K/MRR/NDCG@K 与全量拒答准确率、引用通过率及 P50/P95 延迟。
    raise NotImplementedError("Implement run_retrieval_benchmark in Chapter 7")
