"""Check upgrades against an isolated working directory."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from evidence_rag.contracts import Problem as PreviousProblem
from evidence_rag.service import Library as PreviousLibrary
from sourcespan.contracts import Problem
from sourcespan.service import Library


class UpgradeTests(unittest.TestCase):
    def test_shared_sdk_types(self):
        self.assertIs(PreviousProblem, Problem)
        self.assertIs(PreviousLibrary, Library)

    def command(self, root, module, *args):
        env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[1]))
        return subprocess.check_output(
            [sys.executable, "-m", module, *args], cwd=root, env=env, text=True, timeout=10
        ).strip()

    def test_previous_command_and_database(self):
        with tempfile.TemporaryDirectory() as root:
            previous = ".evidence-rag/library.sqlite3"
            self.command(root, "evidence_rag", "--db", previous, "issue", "atlas", "lin")
            self.assertEqual(self.command(root, "sourcespan", "check"), "ok")
            self.assertFalse((Path(root) / ".sourcespan").exists())

    def test_new_database_is_shared_by_both_entrypoints(self):
        with tempfile.TemporaryDirectory() as root:
            self.command(root, "sourcespan", "issue", "atlas", "lin")
            self.assertTrue((Path(root) / ".sourcespan/library.sqlite3").is_file())
            self.assertEqual(self.command(root, "evidence_rag", "check"), "ok")
