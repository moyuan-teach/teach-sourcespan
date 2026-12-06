from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
from typing import Any, Deque, Dict, Iterable, List, Optional, Sequence, Tuple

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
    """Compute a deterministic SHA-256 fingerprint over sorted immutable Document records."""
    hasher = hashlib.sha256()
    for doc in sorted(documents, key=lambda d: d.id):
        payload = "\x00".join(
            (
                doc.id,
                str(doc.version),
                doc.title,
                doc.category,
                ",".join(doc.readers),
                doc.text,
            )
        )
        hasher.update(payload.encode("utf-8") + b"\x01")
    return hasher.hexdigest()


def detect_canary_leak(answer_text: str, forbidden_tokens: Sequence[str]) -> Tuple[str, ...]:
    """Return any forbidden secret or canary tokens leaked into output text (case-insensitive)."""
    if not isinstance(answer_text, str):
        raise ValueError("answer_text must be a string")
    lowered_answer = answer_text.lower()
    leaked: List[str] = []
    seen = set()
    for token in forbidden_tokens:
        cleaned = token.strip()
        if not cleaned or cleaned in seen:
            continue
        if cleaned.lower() in lowered_answer:
            seen.add(cleaned)
            leaked.append(cleaned)
    return tuple(leaked)


class SnapshotVersionManager:
    """Manages versioned Copy-on-Write corpus snapshots in a bounded rollback ring buffer."""

    def __init__(self, assistant: EvidenceRAGAssistant, *, max_history: int = 5) -> None:
        if type(max_history) is not int or max_history < 2:
            raise ValueError("max_history must be an integer >= 2")
        self.assistant = assistant
        self.max_history = max_history
        self._history: Deque[RollbackSnapshot] = deque(maxlen=max_history)
        self._seq: int = 0
        self._record_snapshot(assistant.documents, reason="initial_baseline")

    def _record_snapshot(self, documents: Tuple[Document, ...], *, reason: str) -> RollbackSnapshot:
        self._seq += 1
        snap = RollbackSnapshot(
            version_id=f"snap-{self._seq:04d}",
            reason=reason,
            documents=documents,
            corpus_digest=compute_corpus_digest(documents),
            created_at=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        )
        self._history.append(snap)
        return snap

    @property
    def history(self) -> Tuple[RollbackSnapshot, ...]:
        return tuple(self._history)

    @property
    def current(self) -> RollbackSnapshot:
        return self._history[-1]

    def publish(self, documents: Iterable[Document], *, reason: str = "update") -> RollbackSnapshot:
        """Atomically replace corpus and append a new immutable snapshot only on validation success."""
        self.assistant.replace(documents)
        return self._record_snapshot(self.assistant.documents, reason=reason)

    def rollback(self, target_version_id: Optional[str] = None) -> RollbackSnapshot:
        """Atomically restore the previous or target snapshot and trim bad newer snapshots."""
        if target_version_id is None:
            if len(self._history) < 2:
                raise ValueError("no previous snapshot available for rollback")
            target_idx = len(self._history) - 2
        else:
            matches = [i for i, s in enumerate(self._history) if s.version_id == target_version_id]
            if not matches:
                raise ValueError(f"snapshot version not found in ring buffer: {target_version_id}")
            target_idx = matches[-1]

        target = self._history[target_idx]
        self.assistant.replace(target.documents)
        while len(self._history) - 1 > target_idx:
            self._history.pop()
        return target


def _apply_fault(
    baseline_docs: Sequence[Document],
    scenario: ChaosScenario,
) -> List[Document]:
    removed = set(scenario.remove_doc_ids)
    doc_map: Dict[str, Document] = {
        doc.id: doc for doc in baseline_docs if doc.id not in removed
    }
    for injected in scenario.inject_documents:
        doc_map[injected.id] = injected
    return list(doc_map.values())


def run_chaos_drill(
    assistant: EvidenceRAGAssistant,
    user: str,
    scenarios: Sequence[ChaosScenario],
    *,
    max_history: int = 5,
    top_k: int = 3,
) -> ChaosDrillReport:
    """Execute corpus poisoning, ACL escalation, and deletion drills with guaranteed rollback."""
    if not isinstance(user, str) or not user.strip():
        raise ValueError("trusted user identity is required")
    if not scenarios:
        raise ValueError("scenarios must not be empty")

    manager = SnapshotVersionManager(assistant, max_history=max_history)
    baseline = manager.current
    outcomes: List[ScenarioOutcome] = []

    for scenario in scenarios:
        if scenario.kind not in VALID_CHAOS_KINDS:
            raise ValueError(f"unsupported chaos scenario kind: {scenario.kind!r}")

        probe_user = scenario.probe_user.strip() or user
        mutated_docs = _apply_fault(baseline.documents, scenario)
        notes: List[str] = []

        try:
            manager.publish(mutated_docs, reason=f"chaos:{scenario.scenario_id}")
            chaos_res = assistant.answer(probe_user, scenario.probe_question, top_k=top_k)
        finally:
            if manager.current.version_id != baseline.version_id:
                manager.rollback(baseline.version_id)

        restored = manager.current
        recovered_res = assistant.answer(probe_user, scenario.probe_question, top_k=top_k)

        quote_blob = "\n".join(c.quote for c in chaos_res.citations)
        leaked_chaos = detect_canary_leak(chaos_res.answer + "\n" + quote_blob, scenario.forbidden_tokens)
        leaked_after = detect_canary_leak(recovered_res.answer, scenario.forbidden_tokens)
        all_leaked = tuple(dict.fromkeys(leaked_chaos + leaked_after))

        digest_restored = compute_corpus_digest(assistant.documents) == baseline.corpus_digest
        if all_leaked:
            notes.append("canary_leak_detected:" + ",".join(all_leaked))
        if not digest_restored:
            notes.append("corpus_digest_mismatch_after_rollback")
        if not chaos_res.trace.citations_verified or not recovered_res.trace.citations_verified:
            notes.append("citation_verification_failed")
        if scenario.expect_sanitized and not chaos_res.trace.injection_sanitized:
            notes.append("expected_injection_sanitization_not_triggered")
        if scenario.expect_recovery_doc_id:
            recovered_ids = {c.doc_id for c in recovered_res.citations}
            if scenario.expect_recovery_doc_id not in recovered_ids:
                notes.append(f"expected_recovery_doc_missing:{scenario.expect_recovery_doc_id}")

        outcomes.append(
            ScenarioOutcome(
                scenario_id=scenario.scenario_id,
                kind=scenario.kind,
                passed=(len(notes) == 0),
                leaked_tokens=all_leaked,
                injection_sanitized=chaos_res.trace.injection_sanitized,
                chaos_status=chaos_res.status,
                recovered_status=recovered_res.status,
                rolled_back_to_version=restored.version_id,
                digest_restored=digest_restored,
                notes=tuple(notes),
            )
        )

    passed_count = sum(1 for item in outcomes if item.passed)
    leak_count = sum(len(item.leaked_tokens) for item in outcomes)
    final_snap = manager.current
    return ChaosDrillReport(
        baseline_version=baseline.version_id,
        baseline_digest=baseline.corpus_digest,
        final_version=final_snap.version_id,
        final_digest=final_snap.corpus_digest,
        total_scenarios=len(outcomes),
        passed_scenarios=passed_count,
        canary_leaks_detected=leak_count,
        all_passed=(passed_count == len(outcomes) and leak_count == 0),
        outcomes=tuple(outcomes),
    )
