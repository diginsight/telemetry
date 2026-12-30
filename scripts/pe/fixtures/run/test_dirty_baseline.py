"""Exact dirty-baseline evidence must not conceal subsequent edits."""

import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import plan_run


class DirtyBaselineTests(unittest.TestCase):
    def test_exact_content_only_and_manifest_integrity(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source.txt"
            source.write_bytes(b"reviewed")
            manifest = root / "baseline.json"
            manifest.write_text(json.dumps({
                "source.txt": hashlib.sha256(source.read_bytes()).hexdigest(),
                "deleted.txt": None,
            }), encoding="utf-8")
            plan = plan_run.Plan(root / "plan.md", {"verification_fingerprint": {
                "manifest": "baseline.json",
                "sha256": hashlib.sha256(manifest.read_bytes()).hexdigest(),
            }}, ())
            deleted = str((root / "deleted.txt").resolve()).casefold()
            self.assertEqual(plan_run._fingerprinted_paths(plan, root), {str(source.resolve()).casefold(), deleted})
            source.write_bytes(b"changed")
            self.assertEqual(plan_run._fingerprinted_paths(plan, root), {deleted})
            source.unlink()
            self.assertEqual(plan_run._fingerprinted_paths(plan, root), {deleted})
            (root / "deleted.txt").write_bytes(b"restored")
            self.assertEqual(plan_run._fingerprinted_paths(plan, root), set())
            manifest.write_bytes(b"{}")
            with self.assertRaisesRegex(ValueError, "digest mismatch"):
                plan_run._fingerprinted_paths(plan, root)

    def test_external_manifest_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "repo"
            root.mkdir()
            plan = plan_run.Plan(root / "plan.md", {"verification_fingerprint": {
                "manifest": "../outside.json", "sha256": "0" * 64,
            }}, ())
            with self.assertRaises(ValueError):
                plan_run._fingerprinted_paths(plan, root)
