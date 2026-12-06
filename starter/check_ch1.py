#!/usr/bin/env python3
"""Chapter 1 standalone baseline check for Evidence RAG (corpus loading & ACL visibility)."""
from __future__ import annotations

from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from src.assistant import load_corpus  # noqa: E402

EXPECTED_VISIBILITY = (
    ("student-a", 9, 1),
    ("student-b", 8, 2),
    ("finance-admin", 9, 1),
)


def main() -> int:
    corpus_path = HERE / "data" / "corpus.json"
    if not corpus_path.is_file():
        print(f"ERROR: corpus file not found: {corpus_path}", file=sys.stderr)
        return 2

    docs = load_corpus(corpus_path)
    print("[Ch1 Baseline Only — 仅验证第 1 章语料加载与可见性基线，不代表全项目结项验收]")
    print(f"Loaded {len(docs)} documents from {corpus_path.relative_to(HERE).as_posix()}")

    ok = True
    for user, expected_allowed, expected_filtered in EXPECTED_VISIBILITY:
        allowed_ids = [doc.id for doc in docs if doc.is_readable_by(user)]
        allowed_count = len(allowed_ids)
        filtered_count = len(docs) - allowed_count
        print(f"{user:14s} allowed={allowed_count} filtered={filtered_count}")
        if allowed_count != expected_allowed or filtered_count != expected_filtered:
            ok = False
            print(
                f"  MISMATCH for {user}: expected allowed={expected_allowed} filtered={expected_filtered}",
                file=sys.stderr,
            )

    print()
    print("Next steps (run from the project deliverable root):")
    print("  1. python -m pytest tests/test_evidence_rag.py -v")
    print("  2. python starter/verify.py")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
