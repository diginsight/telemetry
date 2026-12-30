"""Check the planner's portable parser without repository security adapters."""

from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from scripts.docs import traceability_records as records


class PortableRecordTests(unittest.TestCase):
    def test_planner_package_and_direct_entry_points_need_no_security_or_renderer_modules(self):
        root = Path(__file__).resolve().parents[2]
        probe = """
import importlib.abc
from pathlib import Path
import runpy
import sys

class RejectHostAdapters(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname.rsplit(".", 1)[-1] in {
            "traceability_anchors", "requirement_page_projection",
            "security_catalogue_export", "markdown", "mkdocs",
        }:
            raise AssertionError(f"unexpected dependency: {fullname}")

sys.meta_path.insert(0, RejectHostAdapters())
root = Path(sys.argv[1])
mode = sys.argv[2]
sys.path.insert(0, str(root if mode == "package" else root / "scripts" / "docs"))
if mode == "package":
    from scripts.docs import doc_change_planner as planner
    assert planner.traceability_records._stamp(
        "<!--\\nverification_stamp:\\n  open_gaps: 0\\n-->\\n"
    ).open_gaps == 0
else:
    sys.argv = ["doc_change_planner.py", "--help"]
    runpy.run_path(str(root / "scripts" / "docs" / "doc_change_planner.py"), run_name="__main__")
"""
        for mode in ("package", "direct"):
            with self.subTest(mode=mode):
                result = subprocess.run(
                    [sys.executable, "-I", "-B", "-c", probe, str(root), mode],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_duplicate_records_and_fenced_examples_do_not_become_live_evidence(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as directory:
            path = Path(directory) / "code.md"
            path.write_bytes(
                b"\xef\xbb\xbf---\r\nchange_manifest:\r\n  state: complete\r\n"
                b"  retired: [code-old-route]\r\n---\r\n"
                b"## `code-live-route` Route\r\n"
                b"| `code-live-route` | Active |\r\n"
                b"## `code-old-route` Retired route\r\n"
                b"```markdown\r\n## `code-example-only` Example\r\n```\r\n"
            )
            before = path.read_bytes()
            index = records._dossier_index(path)
            self.assertEqual(index.records, frozenset({"code-old-route"}))
            self.assertEqual(index.duplicate_records, frozenset({"code-live-route"}))
            self.assertEqual(index.retired, frozenset({"code-old-route"}))
            self.assertEqual(index.changed_records, frozenset({"code-old-route"}))
            self.assertEqual(path.read_bytes(), before)

    def test_stamp_rejects_duplicate_active_fields_without_using_nested_gap_counts(self):
        nested = (
            "<!--\nverification_stamp:\n  open_gaps: 2\n"
            "  evidence:\n    - dossier: _evidence/component/code.md\n"
            "      open_gaps: 9\n-->\n"
        )
        stamp = records._stamp(nested)
        self.assertEqual(stamp.open_gaps, 2)
        self.assertEqual(stamp.dossiers, frozenset({"_evidence/component/code.md"}))
        duplicate = records._stamp(nested.replace("  open_gaps: 2", "  open_gaps: 2\n  open_gaps: 0"))
        self.assertIsNone(duplicate.open_gaps)
        self.assertIn("duplicate active verification stamp field", duplicate.open_gaps_error)


if __name__ == "__main__":
    unittest.main()
