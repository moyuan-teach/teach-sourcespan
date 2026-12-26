"""Measure end-to-end single-reader retrieval against synthetic documents."""
import argparse
import json
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter

from evidence_rag.service import Library
from evidence_rag.store import Store


def run(path, size, rounds):
    store = Store(path)
    editor = store.authenticate(store.issue("test", "editor", "admin"))
    user = store.authenticate(store.issue("test", "reader", "reader"))
    app = Library(store)
    target = "entry" + str(size // 2)
    for start in range(0, size, 32):
        app.ingest(editor, [
            {"key": "entry" + str(i), "text": f"工程日志 entry{i} 当日记录已归档，等待复查。",
             "title": "工程日志", "readers": ["*"], "expected_version": 0}
            for i in range(start, min(size, start + 32))])
    report = {}
    for strategy in ("scan", "auto"):
        lib = Library(store, candidates=strategy)
        times = []
        for _ in range(rounds + 1):
            begin = perf_counter()
            result = lib.query(user, {"question": target})
            times.append((perf_counter() - begin) * 1000)
            if [c["key"] for c in result["citations"]] != [target]:
                raise RuntimeError("unexpected retrieval result")
        trace = result["trace"]
        report[trace["candidate_strategy"]] = {
            "visible": trace["visible_chunks"], "candidates": trace["candidate_chunks"],
            "rounds": rounds, "median_ms": round(median(times[1:]), 2),
            "hit": target}
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--documents", type=int, default=1000)
    parser.add_argument("--rounds", type=int, default=5)
    args = parser.parse_args()
    if not 1 <= args.documents <= 10_000 or not 1 <= args.rounds <= 100:
        parser.error("Use 1–10000 documents and 1–100 rounds.")
    with TemporaryDirectory() as tmp:
        print(json.dumps(run(Path(tmp) / "test.sqlite3", args.documents, args.rounds), indent=2))
