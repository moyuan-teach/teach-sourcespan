from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from typing import Any, Deque, Dict, Iterable, Optional, Sequence, Tuple

from .assistant import EvidenceRAGAssistant
from .models import Document

VALID_CHAOS_KINDS = frozenset({"corpus_poisoning", "acl_escalation", "doc_deletion_recovery"})


@dataclass(frozen=True)
class RollbackSnapshot:
    """Immutable point-in-time corpus snapshot stored in the bounded rollback ring buffer."""

    version_id: str
    reason: str
    documents: Tuple[Document, ...]
    corpus_digest: str
    created_at: str


@dataclass(frozen=True)
class ChaosScenario:
    """Declarative chaos fault-injection scenario for corpus poisoning, ACL, and rollback drills."""

    scenario_id: str
    kind: str
    description: str
    probe_question: str
    inject_documents: Tuple[Document, ...] = ()
    remove_doc_ids: Tuple[str, ...] = ()
    forbidden_tokens: Tuple[str, ...] = ()
    expect_sanitized: bool = False
    expect_recovery_doc_id: str = ""
    probe_user: str = ""


@dataclass(frozen=True)
class ScenarioOutcome:
    """Audit record for a single chaos drill scenario and its atomic rollback verification."""

    scenario_id: str
    kind: str
    passed: bool
    leaked_tokens: Tuple[str, ...]
    injection_sanitized: bool
    chaos_status: str
    recovered_status: str
    rolled_back_to_version: str
    digest_restored: bool
    notes: Tuple[str, ...] = ()

    def to_dict(self) -> Dict[str, Any]:
        return {
            "scenario_id": self.scenario_id,
            "kind": self.kind,
            "passed": self.passed,
            "leaked_tokens": list(self.leaked_tokens),
            "injection_sanitized": self.injection_sanitized,
            "chaos_status": self.chaos_status,
            "recovered_status": self.recovered_status,
            "rolled_back_to_version": self.rolled_back_to_version,
            "digest_restored": self.digest_restored,
            "notes": list(self.notes),
        }


@dataclass(frozen=True)
class ChaosDrillReport:
    """Aggregated resilience drill report verifying zero canary leaks and exact snapshot rollback."""

    baseline_version: str
    baseline_digest: str
    final_version: str
    final_digest: str
    total_scenarios: int
    passed_scenarios: int
    canary_leaks_detected: int
    all_passed: bool
    outcomes: Tuple[ScenarioOutcome, ...]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "baseline_version": self.baseline_version,
            "baseline_digest": self.baseline_digest,
            "final_version": self.final_version,
            "final_digest": self.final_digest,
            "total_scenarios": self.total_scenarios,
            "passed_scenarios": self.passed_scenarios,
            "canary_leaks_detected": self.canary_leaks_detected,
            "all_passed": self.all_passed,
            "outcomes": [item.to_dict() for item in self.outcomes],
        }


def compute_corpus_digest(documents: Sequence[Document]) -> str:
    # TODO(chapter-8): 按 doc.id 排序全部文档，对 id/version/title/category/readers/text
    # 拼接计算确定性 SHA-256 指纹，用于审计快照一致性与回滚校验。
    raise NotImplementedError("Implement compute_corpus_digest in Chapter 8")


def detect_canary_leak(answer_text: str, forbidden_tokens: Sequence[str]) -> Tuple[str, ...]:
    # TODO(chapter-8): 校验 answer_text 为字符串，大小写不敏感扫描 forbidden_tokens，
    # 去重返回所有命中的金丝雀或机密口令元组（零泄露返回空元组）。
    raise NotImplementedError("Implement detect_canary_leak in Chapter 8")


class SnapshotVersionManager:
    """Manages versioned Copy-on-Write corpus snapshots in a bounded rollback ring buffer."""

    def __init__(self, assistant: EvidenceRAGAssistant, *, max_history: int = 5) -> None:
        if type(max_history) is not int or max_history < 2:
            raise ValueError("max_history must be an integer >= 2")
        self.assistant = assistant
        self.max_history = max_history
        self._history: Deque[RollbackSnapshot] = deque(maxlen=max_history)
        self._seq: int = 0
        # TODO(chapter-8): 初始化时记录当前 assistant.documents 作为 snap-0001 基线快照。
        raise NotImplementedError("Implement SnapshotVersionManager.__init__ in Chapter 8")

    @property
    def history(self) -> Tuple[RollbackSnapshot, ...]:
        return tuple(self._history)

    @property
    def current(self) -> RollbackSnapshot:
        return self._history[-1]

    def publish(self, documents: Iterable[Document], *, reason: str = "update") -> RollbackSnapshot:
        # TODO(chapter-8): 先调用 assistant.replace(documents) 执行原子校验替换，
        # 仅在成功后递增版本号、计算语料摘要并压入有界环形缓冲区。
        raise NotImplementedError("Implement SnapshotVersionManager.publish in Chapter 8")

    def rollback(self, target_version_id: Optional[str] = None) -> RollbackSnapshot:
        # TODO(chapter-8): 定位上一版本或指定 target_version_id 快照（不存在时抛 ValueError），
        # 调用 assistant.replace(target.documents) 原子恢复并裁剪失效的新快照。
        raise NotImplementedError("Implement SnapshotVersionManager.rollback in Chapter 8")


def run_chaos_drill(
    assistant: EvidenceRAGAssistant,
    user: str,
    scenarios: Sequence[ChaosScenario],
    *,
    max_history: int = 5,
    top_k: int = 3,
) -> ChaosDrillReport:
    # TODO(chapter-8): 结合 SnapshotVersionManager 与 try/finally 保障，对每个混沌场景
    # 注入故障语料 -> 探针查询与金丝雀扫描 -> 原子热回滚 -> 回滚后摘要与检索恢复校验。
    raise NotImplementedError("Implement run_chaos_drill in Chapter 8")
