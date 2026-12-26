"""Application operations. No shell, HTTP, UI or client-controlled identity here."""
import math
import secrets
import statistics
from time import perf_counter

from .contracts import Problem, Document, checked, integer, name, text
from .providers import Providers, Unavailable
from .indexing import lookup
from .retrieval import prepare, rank
from .store import readers, revision


def options(data):
    mode = data.get("mode", "hybrid")
    if mode not in ("hybrid", "keyword", "vector"):
        raise Problem("检索模式必须是 hybrid、keyword 或 vector。")
    collection = name(data["collection"]) if data.get("collection") is not None else None
    return mode, integer(data.get("k", 3), 1, 8), collection


def run_case(rows, question, mode, k, provider):
    start = perf_counter()
    hits, trace, reason = rank(rows, question, mode, k, provider)
    ranked = [h["key"] for h in hits]
    ranked_at = perf_counter()
    trace["selection"] = "extractive"
    if hits and provider.selector:
        try:
            hits = provider.select(question, hits)
            trace["selection"] = "model"
            if not hits:
                reason = "insufficient_support"
        except Unavailable:
            trace["warnings"].append("selector_unavailable")
    status = "answered" if hits else "refused"
    trace.update(id=secrets.token_hex(10), status=status, mode=mode, hits=len(hits),
                 rank_ms=round((ranked_at - start) * 1000, 2),
                 ms=round((perf_counter() - start) * 1000, 2))
    # A selected passage is itself the answer. Do not synthesize new facts.
    answer = "\n".join(f"[{i}] {h['quote']}" for i, h in enumerate(hits, 1))
    if not answer:
        answer = ("请移除试图更改系统指令的内容。" if reason == "unsafe_question"
                  else "当前可见资料中没有足够证据。请换用更具体的关键词或检查集合。")
    return {"status": status, "answer": answer, "reason": reason,
            "citations": hits, "trace": trace}, ranked


class Library:
    def __init__(self, store, provider=None, candidates="auto"):
        if candidates not in ("auto", "scan"):
            raise Problem("RAG_CANDIDATES 可选 auto 或 scan。")
        self.store = store
        self.provider = provider or Providers()
        self.candidates = candidates

    def _run(self, user, collection, question, mode, k, expected=None):
        start = perf_counter()
        strategy, terms = lookup(question, mode, self.provider, self.candidates)
        rev, rows, total = self.store.selection(user, collection, terms)
        if expected is not None and expected != rev:
            raise Problem("评测期间知识库已变化，请重新运行。", 409)
        elapsed = round((perf_counter() - start) * 1000, 2)
        result, ranked = run_case(rows, question, mode, k, self.provider)
        result["trace"].update(candidate_strategy=strategy, visible_chunks=total,
                               candidate_chunks=len(rows), candidate_ms=elapsed)
        return rev, result, ranked

    def ingest(self, user, batch):
        user.require_admin()
        if not isinstance(batch, list) or not 1 <= len(batch) <= 32:
            raise Problem("请提交 1 至 32 篇文档。")
        docs = [Document.parse(item) for item in batch]
        if len(set(d.key for d in docs)) != len(docs):
            raise Problem("同一批次不能重复提交同一文档。")
        if sum(len(d.text) for d in docs) > 200_000:
            raise Problem("批次过大，请拆分导入。", 413)
        # Preflight before expensive embedding requests; publish does a second
        # atomic CAS because another writer may finish during indexing.
        with self.store.transaction(user) as db:
            for doc in docs:
                self.store.current(db, user, doc.key, doc.expected)
        return self.store.publish(user, [(d, prepare(d, self.provider)) for d in docs])

    def restore(self, user, key, data):
        user.require_admin()
        checked(data, "version expected_version")
        source = integer(data.get("version"), 1)
        expected = integer(data.get("expected_version"), 1)
        old = self.store.document(user, key, source)
        with self.store.transaction(user) as db:
            self.store.current(db, user, key, expected)
            # Restoring old content must never re-grant a revoked reader.
            grants = tuple(readers(db, user.tenant, key, expected))
        doc = Document(key, old["title"], old["text"], old["collection"], grants, expected)
        return self.store.publish(user, [(doc, prepare(doc, self.provider))], source)[0]

    def query(self, user, data):
        checked(data, "question mode k collection")
        mode, k, collection = options(data)
        question = text(data.get("question"), 500).strip()
        rev, result, _ = self._run(user, collection, question, mode, k)
        self.store.remember(user, rev, result["trace"])
        return result

    def evaluate(self, user, data):
        checked(data, "cases mode k collection")
        mode, k, collection = options(data)
        cases = data.get("cases")
        if not isinstance(cases, list) or not 1 <= len(cases) <= 50:
            raise Problem("评测集应包含 1 至 50 个问题。")
        samples = []
        for case in cases:
            checked(case, "question expected refuse")
            expected = case.get("expected", [])
            refuse = case.get("refuse", False)
            if (not isinstance(expected, list) or len(expected) > 32
                    or type(refuse) is not bool or bool(expected) == refuse):
                raise Problem("每个问题需给出 expected 文档列表，或指定 refuse 为 true。")
            samples.append((text(case.get("question"), 500), set(map(name, expected))))
        rev = None
        details = []
        for question, expected in samples:
            rev, result, ranked = self._run(user, collection, question, mode, k, rev)
            positions = [i for i, key in enumerate(ranked, 1) if key in expected]
            cited = {c["key"] for c in result["citations"]}
            ok = bool(cited & expected) if expected else result["status"] == "refused"
            item = {"question": question, "passed": ok, "ranked": ranked,
                    "candidate_chunks": result["trace"]["candidate_chunks"],
                    "status": result["status"], "ms": result["trace"]["ms"]}
            if expected:
                ideal = sum(1 / math.log2(i + 2) for i in range(min(k, len(expected))))
                item.update(recall=len(positions) / len(expected),
                            rr=1 / positions[0] if positions else 0.0,
                            ndcg=sum(1 / math.log2(i + 1) for i in positions) / ideal)
            details.append(item)
        with self.store.transaction(user) as db:
            if revision(db, user) != rev:
                raise Problem("评测期间知识库已变化，请重新运行。", 409)
        positive = [d for d in details if "recall" in d]
        negative = [d for d in details if "recall" not in d]

        def avg(cases, field):
            return round(statistics.mean(d[field] for d in cases), 4) if cases else None

        times = sorted(d["ms"] for d in details)
        return {"mode": mode, "k": k, "total": len(details),
                "passed": sum(d["passed"] for d in details),
                "recall": avg(positive, "recall"), "mrr": avg(positive, "rr"),
                "ndcg": avg(positive, "ndcg"), "refusal_accuracy": avg(negative, "passed"),
                "p50_ms": statistics.median(times), "p95_ms": times[math.ceil(0.95 * len(times))-1],
                "cases": details}

    def drill(self, user):
        """Exercise the actual version append and abort before the commit."""
        user.require_admin()
        with self.store.transaction(user, write=True) as db:
            def state():
                return tuple(db.execute("SELECT key, version FROM heads WHERE tenant=? ORDER BY key",
                                         (user.tenant,))), revision(db, user)
            before = state()
            db.execute("SAVEPOINT probe")
            try:
                doc = Document("probe-" + secrets.token_hex(10), "回滚演练", "模拟故障",
                               "drill", ("*",), 0)
                self.store._append(db, user, doc, prepare(doc, Providers()), "publish")
                staged = state()
            finally:
                db.execute("ROLLBACK TO probe")
                db.execute("RELEASE probe")
            after = state()
            if before != after or before == staged:
                raise Problem("版本恢复检查失败，事务已取消。", 500)
        return {"before": len(before[0]), "staged": len(staged[0]), "after": len(after[0]),
                "rolled_back": True}
