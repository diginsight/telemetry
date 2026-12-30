"""No-loss lifecycle and relocation acceptance cases."""
import base64
import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import test_doc_metadata as fixtures

UUID_ONE, UUID_TWO, doc_metadata = fixtures.UUID_ONE, fixtures.UUID_TWO, fixtures.doc_metadata


class LifecycleTests(unittest.TestCase):
    setUp = fixtures.MetadataToolTests.setUp
    tearDown = fixtures.MetadataToolTests.tearDown
    write = fixtures.MetadataToolTests.write
    document = staticmethod(fixtures.MetadataToolTests.document)
    companion = staticmethod(fixtures.MetadataToolTests.companion)

    def pair(self, name="old", identifier=UUID_ONE):
        document = self.write(f"docs/{name}.md", self.document(identifier))
        relative = doc_metadata.derive_companion_path(f"docs/{name}.md")
        companion = self.write(relative, self.companion(identifier, f"docs/{name}.md") + "\nHistory survives.\n")
        return document, companion

    def test_copy_conflict_and_explicit_fork_preserve_original_history(self):
        document, companion = self.pair()
        before = companion.read_bytes()
        copy = self.write("docs/copy.md", document.read_text(encoding="utf-8"))
        self.assertIn("duplicate-id", [r["kind"] for r in doc_metadata.reconcile(self.root, True)])
        identifier, _ = doc_metadata.new_document(copy, self.root, fork_from=UUID_ONE)
        self.assertNotEqual(identifier, UUID_ONE)
        self.assertEqual(companion.read_bytes(), before)
        self.assertEqual(doc_metadata.reconcile(self.root), [])
        self.assertIn(UUID_ONE, (self.root / doc_metadata.derive_companion_path("docs/copy.md")).read_text(encoding="utf-8"))

    def test_baselined_deletion_of_both_members_is_reported(self):
        document, companion = self.pair()
        self.assertEqual(doc_metadata.reconcile(self.root, True), [])
        document.unlink()
        companion.unlink()
        reports = doc_metadata.reconcile(self.root)
        self.assertEqual(reports[0]["kind"], "deleted-pair")
        self.assertIn("docs/old.md", reports[0]["paths"])

    def test_case_only_rename_preserves_history(self):
        document, companion = self.pair("Case")
        document.rename(document.with_suffix(".tmp"))
        document.with_suffix(".tmp").rename(document.with_name("case.md"))
        reports = doc_metadata.reconcile(self.root, True)
        self.assertEqual(reports[0]["kind"], "moved-pair")
        moved = self.root / doc_metadata.derive_companion_path("docs/case.md")
        self.assertTrue(moved.exists())
        self.assertIn(b"History survives.", moved.read_bytes())
        self.assertEqual(doc_metadata.reconcile(self.root), [])

    def test_interruption_recovers_from_exact_journal_without_hook(self):
        document, companion = self.pair()
        document.rename(document.with_name("moved.md"))
        original = doc_metadata._atomic_bytes
        def interrupted(path, data):
            original(path, data)
            if path.name == "moved.metadata.md":
                raise KeyboardInterrupt("injected interruption after durable target")
        with patch.object(doc_metadata, "_atomic_bytes", side_effect=interrupted):
            with self.assertRaises(KeyboardInterrupt):
                doc_metadata.reconcile(self.root, True)
        self.assertTrue(companion.exists())
        self.assertIn("interrupted-transaction", [r["kind"] for r in doc_metadata.reconcile(self.root)])
        doc_metadata.reconcile(self.root, True)
        self.assertFalse(companion.exists())
        self.assertEqual(doc_metadata.reconcile(self.root), [])

    def test_concurrent_mutation_retains_journal_and_both_histories(self):
        document, companion = self.pair()
        moved = document.with_name("moved.md")
        document.rename(moved)
        original = doc_metadata._atomic_bytes
        def mutate(path, data):
            original(path, data)
            if path.name == "moved.metadata.md":
                moved.write_bytes(moved.read_bytes() + b"external edit")
        before = companion.read_bytes()
        with patch.object(doc_metadata, "_atomic_bytes", side_effect=mutate):
            with self.assertRaisesRegex(RuntimeError, "guarded source"):
                doc_metadata.reconcile(self.root, True)
        self.assertEqual(companion.read_bytes(), before)
        self.assertTrue((doc_metadata._state_directory(self.root) / "pending.json").exists())
        with self.assertRaisesRegex(RuntimeError, "guarded source"):
            doc_metadata.reconcile(self.root, True)
        self.assertIn(b"external edit", moved.read_bytes())

    def test_unrelated_duplicate_does_not_block_safe_pair(self):
        document, companion = self.pair()
        document.rename(document.with_name("moved.md"))
        self.pair("duplicate", UUID_TWO)
        self.write("docs/another.md", self.document(UUID_TWO))
        reports = doc_metadata.reconcile(self.root, True)
        self.assertIn("duplicate-id", [r["kind"] for r in reports])
        self.assertFalse(companion.exists())
        self.assertTrue((self.root / doc_metadata.derive_companion_path("docs/moved.md")).exists())

    def test_external_and_drive_paths_are_rejected(self):
        self.pair()
        for relative in ("../outside.md", "C:/outside.md", "/outside.md"):
            with self.subTest(relative=relative), self.assertRaises(ValueError):
                doc_metadata.new_document(relative, self.root)

    def test_symlink_or_junction_escape_is_rejected(self):
        with tempfile.TemporaryDirectory() as outside:
            link = self.root / "escape"
            try:
                link.symlink_to(outside, target_is_directory=True)
            except OSError:
                if os.name != "nt":
                    raise
                subprocess.run(["powershell", "-NoProfile", "-Command",
                    f"New-Item -ItemType Junction -Path '{link}' -Target '{outside}' | Out-Null"],
                    check=True, capture_output=True)
            try:
                with self.assertRaises(ValueError):
                    doc_metadata._contained(self.root, "escape/history.md")
            finally:
                if link.is_symlink():
                    link.unlink()
                else:
                    os.rmdir(link)

    def test_stale_manifest_and_occupied_destination_preserve_sources(self):
        document, companion = self.pair()
        manifest = doc_metadata.relocation_manifest(self.root, ".next-metadata")
        before = companion.read_bytes()
        document.write_bytes(document.read_bytes() + b"external")
        with self.assertRaisesRegex(RuntimeError, "stale manifest document"):
            doc_metadata.apply_relocation(self.root, manifest)
        self.assertEqual(companion.read_bytes(), before)
        manifest = doc_metadata.relocation_manifest(self.root, ".next-metadata")
        target = self.write(manifest["pairs"][0]["target"], "occupied")
        with self.assertRaises(FileExistsError):
            doc_metadata.apply_relocation(self.root, manifest)
        self.assertEqual(target.read_text(encoding="utf-8"), "occupied")
        self.assertEqual(companion.read_bytes(), before)

    def test_relocation_preserves_exact_bytes_and_identity(self):
        _, companion = self.pair()
        before = companion.read_bytes()
        manifest = doc_metadata.relocation_manifest(self.root, ".next-metadata")
        doc_metadata.apply_relocation(self.root, manifest)
        self.assertFalse(companion.exists())
        target = self.root / manifest["pairs"][0]["target"]
        self.assertEqual(target.read_bytes(), before)

    def test_writer_lock_and_hook_errors_are_explicit(self):
        self.pair()
        with doc_metadata._metadata_lock(self.root):
            with self.assertRaisesRegex(RuntimeError, "writer lock"):
                doc_metadata.reconcile(self.root, True)
        output = io.StringIO()
        with patch.object(doc_metadata, "reconcile", side_effect=RuntimeError("fixture failure")), contextlib.redirect_stdout(output):
            code = doc_metadata.main(["reconcile", "--hook", "--root", str(self.root)])
        self.assertEqual(code, 2)
        self.assertIn("fixture failure", json.loads(output.getvalue())["systemMessage"])

    def test_new_pair_interruption_recovers_companion_and_source(self):
        document = self.write("docs/new.md", "---\ntitle: New\n---\n# New\n<!--\ncontext_metadata:\n  version: \"1.0.0\"\n-->\n")
        original = doc_metadata._atomic_bytes
        def interrupted(path, data):
            original(path, data)
            if path.name == "new.metadata.md":
                raise KeyboardInterrupt("injected pair creation interruption")
        with patch.object(doc_metadata, "_atomic_bytes", side_effect=interrupted):
            with self.assertRaises(KeyboardInterrupt):
                doc_metadata.new_document(document, self.root, UUID_ONE)
        doc_metadata.reconcile(self.root, True)
        self.assertIn(UUID_ONE, document.read_text(encoding="utf-8"))
        self.assertEqual(doc_metadata.reconcile(self.root), [])

    def test_lookup_by_path_and_identity_and_diagnostic_hook_drift(self):
        document, _ = self.pair()
        for query in ("docs/old.md", UUID_ONE):
            with contextlib.redirect_stdout(io.StringIO()) as output:
                self.assertEqual(doc_metadata.main(["lookup", query, "--root", str(self.root)]), 0)
            self.assertEqual(json.loads(output.getvalue())["document_id"], UUID_ONE)
        document.rename(document.with_name("moved.md"))
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(doc_metadata.main(["reconcile", "--hook", "--root", str(self.root)]), 1)
        self.assertTrue((self.root / doc_metadata.derive_companion_path("docs/old.md")).exists())

    def test_reused_identity_and_corrupt_journal_are_refused(self):
        self.pair()
        new = self.write("docs/new.md", self.document(UUID_TWO).replace(f'  document_id: "{UUID_TWO}"\n', '  version: "1.0.0"\n'))
        before = new.read_bytes()
        with self.assertRaisesRegex(ValueError, "already in use"):
            doc_metadata.new_document(new, self.root, UUID_ONE)
        self.assertEqual(new.read_bytes(), before)
        with doc_metadata._metadata_lock(self.root) as state:
            journal = state / "pending.json"
            journal.write_text("{}", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "invalid recovery journal"):
                doc_metadata._recover_transaction(self.root, state)
            self.assertTrue(journal.exists())

    def test_new_pair_is_catalogued_without_a_later_apply(self):
        document = self.write("docs/new.md", "---\ntitle: New\n---\n<!--\ncontext_metadata:\n  version: \"1.0.0\"\n-->\n")
        _, companion = doc_metadata.new_document(document, self.root, UUID_ONE)
        document.unlink()
        (self.root / companion).unlink()
        reports = doc_metadata.reconcile(self.root)
        self.assertEqual(reports[0]["kind"], "deleted-pair")
        self.assertIn("docs/new.md", reports[0]["paths"])
