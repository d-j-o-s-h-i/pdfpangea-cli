"""Smoke tests for the single-file pdf pangea CLI (stdlib unittest)."""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CLI = ROOT / "pdfpangea.py"


def run(*args: str, cwd: str | None = None) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(CLI), *args], capture_output=True, text=True, cwd=cwd, timeout=120)


class CliTests(unittest.TestCase):
    def test_check(self) -> None:
        r = run("--check")
        self.assertEqual(r.returncode, 0, r.stderr)
        data = json.loads(r.stdout)
        self.assertTrue(data["ok"])
        self.assertEqual(data["version"], "2.2.0")
        self.assertTrue(data["packages"]["pypdf"]["available"])

    def test_version(self) -> None:
        r = run("--version")
        self.assertEqual(r.returncode, 0)
        self.assertIn("2.2.0", r.stdout)

    def test_help_lists_commands(self) -> None:
        r = run("--help")
        self.assertEqual(r.returncode, 0)
        for cmd in ("merge", "split", "compress", "unlock-pdf", "extract-images"):
            self.assertIn(cmd, r.stdout)

    def test_merge_split_roundtrip(self) -> None:
        try:
            import pypdf  # noqa: F401
        except Exception:
            self.skipTest("pypdf not installed")
        with tempfile.TemporaryDirectory() as td:
            t = Path(td)
            for name in ("a.pdf", "b.pdf"):
                r = run("text-to-pdf", "-o", str(t / name), cwd=td) if False else None
            # build simple inputs with the CLI itself
            (t / "a.txt").write_text("First document", encoding="utf-8")
            (t / "b.txt").write_text("Second document", encoding="utf-8")
            r1 = run("text-to-pdf", str(t / "a.txt"), "-o", str(t / "a.pdf"))
            self.assertEqual(r1.returncode, 0, r1.stderr)
            r2 = run("text-to-pdf", str(t / "b.txt"), "-o", str(t / "b.pdf"))
            self.assertEqual(r2.returncode, 0, r2.stderr)
            merged = t / "merged.pdf"
            r3 = run("merge", str(t / "a.pdf"), str(t / "b.pdf"), "-o", str(merged))
            self.assertEqual(r3.returncode, 0, r3.stderr)
            self.assertTrue(merged.exists() and merged.stat().st_size > 100)
            # never overwrite an input
            r4 = run("merge", str(t / "a.pdf"), str(t / "b.pdf"), "-o", str(t / "a.pdf"))
            self.assertEqual(r4.returncode, 2)
            r5 = run("split", str(merged), "--ranges", "1;2", "-o", str(t / "parts"))
            self.assertEqual(r5.returncode, 0, r5.stderr)
            self.assertEqual(len(list((t / "parts").glob("*.pdf"))), 2)


if __name__ == "__main__":
    unittest.main()
