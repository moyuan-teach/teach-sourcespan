"""Inverted-index parity, scope, upgrades, replacement and recovery."""
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from evidence_rag.contracts import Problem
from evidence_rag.demo import seed
from evidence_rag.service import Library
from evidence_rag.store import Store


def record(key, text, version=0, readers=None):
    return {"key": key, "title": "记录", "text": text, "collection": "field",
            "readers": readers or ["*"], "expected_version": version}


class IndexTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "index.sqlite3"
        self.store = Store(self.path)
        self.accounts = {k: self.store.authenticate(v) for k, v in seed(self.store).items()}
        self.admin = self.accounts["editor"]
        self.app = Library(self.store)
        self.scan = Library(self.store, candidates="scan")

    def test_postings_reduce_payloads_before_ranking(self):
        docs = [record("sample-" + str(i), f"样本 sample{i}") for i in range(128)]
        for pos in range(0, len(docs), 32):
            self.app.ingest(self.admin, docs[pos:pos + 32])
        options = {"question": "sample106", "collection": "field"}
        for mode in ("keyword", "vector", "hybrid"):
            indexed = self.app.query(self.admin, dict(options, mode=mode))
            scan = self.scan.query(self.admin, dict(options, mode=mode))
            self.assertEqual(indexed["answer"], scan["answer"])
            self.assertIn("sample106", indexed["answer"])
            self.assertEqual(indexed["trace"]["candidate_chunks"], 1)
            self.assertEqual(indexed["trace"]["visible_chunks"], 128)
            self.assertEqual(scan["trace"]["candidate_chunks"], 128)
        missing = self.app.query(self.admin, dict(options, question="unseenmarker"))
        self.assertEqual(missing["trace"]["candidate_chunks"], 0)
        self.assertEqual(missing["trace"]["candidate_strategy"], "postings")
        self.assertEqual(missing["status"], "refused")

    def test_alias_recall_without_lexical_match(self):
        for mode in ("vector", "hybrid", "keyword"):
            q = {"question": "退费", "mode": mode}
            result = self.app.query(self.admin, q)
            self.assertEqual(result["answer"], self.scan.query(self.admin, q)["answer"])
            self.assertEqual(result["status"], "refused" if mode == "keyword" else "answered")
        with self.assertRaises(Problem):
            Library(self.store, candidates="unsupported")

    def test_no_hidden_candidates_even_with_same_term_and_key(self):
        self.app.ingest(self.admin, [record("note", "catchword north", readers=["lin"])])
        self.app.ingest(self.accounts["orbit"], [record("note", "catchword south")])
        query = {"question": "catchword", "collection": "field"}
        for label, expected in (("lin", "north"), ("wei", ""), ("orbit", "south")):
            result = self.app.query(self.accounts[label], query)
            self.assertEqual(result["trace"]["candidate_chunks"], int(bool(expected)))
            self.assertEqual(result["trace"]["visible_chunks"], int(bool(expected)))
            if expected:
                self.assertEqual(result["answer"], "[1] catchword " + expected)
            else:
                self.assertEqual(result["citations"], [])
        # Also exercise the ACL join when unrelated visible data exists.
        self.app.ingest(self.admin, [record("other", "unrelated")])
        hidden = self.app.query(self.accounts["wei"], query)
        self.assertEqual(hidden["trace"]["visible_chunks"], 1)
        self.assertEqual(hidden["trace"]["candidate_chunks"], 0)
        self.assertNotIn("north", str(hidden))

    def test_edit_tombstone_restore_and_migration(self):
        self.app.ingest(self.admin, [record("v", "sunstone", readers=["lin"])])
        self.app.ingest(self.admin, [record("v", "moonstone", 1, ["wei"])])
        self.app.ingest(self.admin, [record("gone", "discarded")])
        self.store.delete(self.admin, "gone", 1)
        self.assertEqual(self.app.query(self.admin, {"question": "sunstone"})["trace"]["candidate_chunks"], 0)
        # Downgrade the disposable fixture to the original v1 layout.
        with self.store.connect() as db:
            db.executescript("DROP TABLE postings; DROP TABLE catalog; PRAGMA user_version=1;")
        with patch("evidence_rag.indexing._add", side_effect=sqlite3.OperationalError("temporary failure")):
            with self.assertRaises(sqlite3.OperationalError):
                Store(self.path)
        with self.store.connect() as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 1)
            self.assertFalse(db.execute("SELECT 1 FROM sqlite_master WHERE name='catalog'").fetchone())
        upgraded = Store(self.path)
        app = Library(upgraded)
        with upgraded.connect() as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 2)
            self.assertFalse(db.execute("PRAGMA foreign_key_check").fetchone())
            self.assertFalse(db.execute("SELECT 1 FROM postings WHERE term IN ('sunstone','discarded')").fetchone())
        self.assertEqual(app.query(self.accounts["wei"], {"question": "moonstone"})["status"], "answered")
        upgraded.delete(self.admin, "v", 2)
        self.assertEqual(app.query(self.admin, {"question": "moonstone"})["trace"]["candidate_chunks"], 0)
        app.restore(self.admin, "v", {"version": 1, "expected_version": 3})
        self.assertEqual(app.query(self.accounts["lin"], {"question": "sunstone"})["status"], "refused")
        restored = app.query(self.accounts["wei"], {"question": "sunstone"})
        self.assertEqual(restored["citations"][0]["version"], 4)

    def test_posting_failure_rolls_back_heads_and_all_terms(self):
        self.app.ingest(self.admin, [record("v", "oldkey")])
        with self.store.connect() as db:
            db.execute("""CREATE TRIGGER simulate BEFORE INSERT ON postings WHEN NEW.term='broken'
                        BEGIN SELECT RAISE(ABORT,'index failure'); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            self.app.ingest(self.admin, [record("v", "freshkey", 1), record("other", "broken")])
        self.assertEqual(self.app.query(self.admin, {"question": "oldkey"})["status"], "answered")
        self.assertEqual(self.app.query(self.admin, {"question": "freshkey"})["trace"]["candidate_chunks"], 0)
        self.assertEqual(self.store.document(self.admin, "v")["version"], 1)
        self.assertTrue(self.app.drill(self.admin)["rolled_back"])
        with self.store.connect() as db:
            self.assertFalse(db.execute("SELECT 1 FROM postings WHERE key LIKE 'probe-%'").fetchone())
