from __future__ import annotations

import contextlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import doc_metadata


UUID_ONE = "11111111-1111-4111-8111-111111111111"
UUID_TWO = "22222222-2222-4222-8222-222222222222"


class MetadataToolTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory(prefix="metadata-fixtures-")
        self.root = Path(self.temporary_directory.name)
        self.write(
            "authoring-config.yml",
            """repository:
  name: metadata-fixture
  root: "."
  roots:
    github: ".github"
    agents: ".github/agents"
    context: ".copilot/context"
    instructions: ".github/instructions"
    prompt_snippets: ".github/prompt-snippets"
    prompts: ".github/prompts"
    skills: ".github/skills"
    templates: ".github/templates"
    metadata: ".metadata"
    changelogs: ".copilot/changelogs"
""",
        )
        subprocess.run(["git", "init", "-q"], cwd=self.root, check=True)
        subprocess.run(
            ["git", "config", "user.email", "metadata@example.test"],
            cwd=self.root,
            check=True,
        )
        subprocess.run(
            ["git", "config", "user.name", "Metadata fixture"],
            cwd=self.root,
            check=True,
        )

    def tearDown(self) -> None:
        self.temporary_directory.cleanup()

    def write(self, relative: str, content: str) -> Path:
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8", newline="")
        return path

    def commit(self) -> None:
        subprocess.run(["git", "add", "."], cwd=self.root, check=True)
        subprocess.run(["git", "commit", "-qm", "fixture"], cwd=self.root, check=True)

    @staticmethod
    def document(document_id: str, extra: str = "") -> str:
        return (
            "---\n"
            "title: Fixture document\n"
            "---\n"
            "# Fixture\n"
            f"<!--\ncontext_metadata:\n  document_id: \"{document_id}\"\n{extra}-->\n"
        )

    @staticmethod
    def companion(document_id: str, document_path: str) -> str:
        return (
            "---\n"
            "title: Change history — Fixture\n"
            "description: Per-version change history for fixture.\n"
            f'document_id: "{document_id}"\n'
            f'document_path: "{document_path}"\n'
            "last_updated: \"2026-10-20\"\n"
            "---\n\n# Change history — Fixture\n"
        )

    def test_path_derivation_handles_hidden_roots_and_non_markdown_extensions(self) -> None:
        self.assertEqual(
            doc_metadata.derive_companion_path(".github/agents/example.agent.md"),
            ".metadata/github/agents/example.agent.metadata.md",
        )
        self.assertEqual(
            doc_metadata.derive_companion_path(
                ".github/templates/site.template.yml"
            ),
            ".metadata/github/templates/site.template.yml.metadata.md",
        )
        self.assertEqual(
            doc_metadata.derive_companion_path(".copilot/context/topic.md"),
            ".metadata/copilot/context/topic.metadata.md",
        )

    def test_metadata_paths_are_read_from_an_alternate_repository_root(self) -> None:
        self.write(
            "authoring-config.yml",
            """repository:
  name: metadata-fixture
  root: "."
  roots:
    github: "custom"
    agents: "custom/agents"
    context: "custom/context"
    instructions: "custom/instructions"
    prompt_snippets: "custom/snippets"
    prompts: "custom/prompts"
    skills: "custom/skills"
    templates: "custom/templates"
    metadata: "history"
    changelogs: "changes"
""",
        )
        document = self.write(
            "custom/agents/example.agent.md",
            "---\ntitle: Fixture agent\n---\n# Fixture\n",
        )

        _, companion = doc_metadata.new_document(
            document.relative_to(self.root), root=self.root, document_id=UUID_ONE,
        )

        self.assertEqual(
            companion,
            "history/custom/agents/example.agent.metadata.md",
        )
        self.assertTrue((self.root / companion).is_file())
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(doc_metadata.check(self.root), [])

    def test_script_companion_is_discovered_and_uses_powershell_comments(self) -> None:
        script = self.write(".github/hooks/scripts/example.ps1", "Write-Output 'fixture'\r\n")
        doc_metadata.new_document(
            script.relative_to(self.root), root=self.root, document_id=UUID_ONE,
        )
        content = script.read_bytes()
        self.assertIn(b"# script_metadata:\r\n", content)
        self.assertNotIn(b"<!--", content)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(doc_metadata.check(self.root), [])

    def test_unmarked_legacy_script_is_not_treated_as_a_metadata_document(self) -> None:
        script = self.write("pipelines/legacy.ps1", "")
        script.write_bytes(b"# legacy non-UTF-8 text: \xa0\r\n")
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(doc_metadata.check(self.root), [])

    def test_migrate_dry_run_counts_pointer_closing_and_new_placements_without_writes(self) -> None:
        pointer = self.write(
            ".github/agents/pointer.agent.md",
            '---\ntitle: Pointer\nagent_metadata:\n  changelog: ".copilot/changelogs/agents/pointer.agent.changelog.md"\n---\n',
        )
        closing = self.write(
            ".github/instructions/closing.instructions.md",
            "---\ntitle: Closing\n---\n<!--\ninstruction_metadata:\n  version: \"1.0.0\"\n-->\n",
        )
        new = self.write(
            ".github/prompt-snippets/new.md",
            "---\ntitle: New\n---\n# New\n",
        )
        site = self.write(
            ".github/templates/site.template.yml",
            '# site settings\n# template_metadata:\n#   version: "1.0.0"\n'
            '#   changelog: ".copilot/changelogs/templates/site.template.changelog.md"\n',
        )
        histories = {
            "agents/pointer.agent.changelog.md",
            "instructions/closing.instructions.changelog.md",
            "prompt-snippets/new.changelog.md",
            "templates/site.template.changelog.md",
        }
        for path in histories:
            self.write(
                f".copilot/changelogs/{path}",
                "---\nlast_updated: \"2026-10-20\"\n---\n\n# Change history\n",
            )

        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code, conflicts = doc_metadata.migrate(self.root, apply=False)

        self.assertEqual(code, 0)
        self.assertEqual(conflicts, [])
        self.assertIn("4 changelogs to 4 documents; placements 2, 1, 1; conflicts 0", output.getvalue())
        self.assertIn("changelog:", pointer.read_text(encoding="utf-8"))
        self.assertIn("instruction_metadata:", closing.read_text(encoding="utf-8"))
        self.assertIn("# New", new.read_text(encoding="utf-8"))
        self.assertIn("#   changelog:", site.read_text(encoding="utf-8"))
        self.assertFalse((self.root / ".metadata").exists())

    def test_migrate_apply_refuses_a_dirty_target_before_writing(self) -> None:
        document = self.write(
            ".github/agents/example.agent.md",
            '---\ntitle: Example\nagent_metadata:\n  changelog: ".copilot/changelogs/agents/example.agent.changelog.md"\n---\n',
        )
        changelog = self.write(
            ".copilot/changelogs/agents/example.agent.changelog.md",
            "---\nlast_updated: \"2026-10-20\"\n---\n\n# History\n",
        )
        self.commit()
        document.write_text(document.read_text(encoding="utf-8") + "# dirty\n", encoding="utf-8")

        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code, conflicts = doc_metadata.migrate(self.root, apply=True)

        self.assertEqual(code, 1)
        self.assertIn(".github/agents/example.agent.md", conflicts)
        self.assertTrue(changelog.exists())
        self.assertFalse((self.root / ".metadata/github/agents/example.agent.metadata.md").exists())

    def test_migrate_apply_preserves_history_body_and_replaces_pointer(self) -> None:
        original_body = "\r\n\r\n# History\r\n\r\n## v1.0.0 — 2026-10-20\r\n"
        document = self.write(
            ".github/agents/example.agent.md",
            '---\ntitle: Example\nagent_metadata:\n  changelog: ".copilot/changelogs/agents/example.agent.changelog.md"\n---\n',
        )
        changelog = self.write(
            ".copilot/changelogs/agents/example.agent.changelog.md",
            "---\r\nlast_updated: \"2026-10-20\"\r\n---\r\n" + original_body,
        )
        self.commit()

        code, conflicts = doc_metadata.migrate(self.root, apply=True)

        companion = self.root / ".metadata/github/agents/example.agent.metadata.md"
        self.assertEqual((code, conflicts), (0, []))
        self.assertFalse(changelog.exists())
        migrated_document = document.read_text(encoding="utf-8")
        self.assertIn('document_id: "', migrated_document)
        self.assertNotIn("changelog:", migrated_document)
        migrated_companion = companion.read_bytes().decode("utf-8-sig")
        self.assertTrue(migrated_companion.endswith(original_body))
        self.assertIn("\r\n", migrated_companion)
        self.assertNotIn("\n", migrated_companion.replace("\r\n", ""))

    def test_new_creates_id_and_companion_and_refuses_work_item_documents(self) -> None:
        self.write(".github/agents/new.agent.md", "---\ntitle: New agent\n---\n")

        identifier, companion = doc_metadata.new_document(
            ".github/agents/new.agent.md", self.root, UUID_ONE
        )

        self.assertEqual(identifier, UUID_ONE)
        self.assertEqual(companion, ".metadata/github/agents/new.agent.metadata.md")
        self.assertIn(f'document_id: "{UUID_ONE}"', (self.root / companion).read_text(encoding="utf-8"))
        work_item = self.write(
            "src/docs/90.00-issues/example.plan.md",
            "---\ntitle: Work item\nwork_item_id: example\n---\n",
        )
        with self.assertRaisesRegex(ValueError, "work-item"):
            doc_metadata.new_document(work_item, self.root, UUID_TWO)

    def test_reconcile_reports_move_missing_orphan_duplicate_and_occupied_destination(self) -> None:
        self.write("docs/new.md", self.document(UUID_ONE))
        self.write(
            ".metadata/docs/old.metadata.md",
            self.companion(UUID_ONE, "docs/old.md"),
        )
        self.write("docs/missing.md", self.document(UUID_TWO))
        self.write(
            ".metadata/docs/orphan.metadata.md",
            self.companion(
                "33333333-3333-4333-8333-333333333333", "docs/gone.md"
            ),
        )
        self.write("docs/duplicate-a.md", self.document(UUID_ONE))

        reports = doc_metadata.reconcile(self.root)
        kinds = [report["kind"] for report in reports]

        self.assertIn("duplicate-id", kinds)
        self.assertIn("orphan", kinds)

        self.write(
            "docs/move.md",
            self.document("44444444-4444-4444-8444-444444444444"),
        )
        self.write(
            ".metadata/docs/old-move.metadata.md",
            self.companion("44444444-4444-4444-8444-444444444444", "docs/old-move.md"),
        )
        self.write(
            ".metadata/docs/move.metadata.md",
            self.companion("55555555-5555-4555-8555-555555555555", "docs/occupied.md"),
        )
        self.write(
            ".metadata/docs/duplicate.metadata.md",
            self.companion("55555555-5555-4555-8555-555555555555", "docs/duplicate.md"),
        )
        self.write(
            "docs/renamed.md",
            self.document("66666666-6666-4666-8666-666666666666"),
        )
        self.write(
            ".metadata/docs/old-rename.metadata.md",
            self.companion("66666666-6666-4666-8666-666666666666", "docs/old-rename.md"),
        )
        moved_reports = doc_metadata.reconcile(self.root)
        moved_kinds = [report["kind"] for report in moved_reports]
        self.assertIn("moved-pair", moved_kinds)
        self.assertIn("duplicate-companion", moved_kinds)
        self.assertIn("occupied-destination", moved_kinds)
        self.assertIn("missing-companion", moved_kinds)
        self.assertIn("orphan", moved_kinds)

    def test_reconcile_applies_move_and_updates_document_path(self) -> None:
        identifier = "33333333-3333-4333-8333-333333333333"
        self.write("docs/renamed.md", self.document(identifier))
        old_companion = self.write(
            ".metadata/docs/old.metadata.md",
            self.companion(identifier, "docs/old.md"),
        )

        reports = doc_metadata.reconcile(self.root, apply=True)

        new_companion = self.root / ".metadata/docs/renamed.metadata.md"
        self.assertEqual(reports[0]["kind"], "moved-pair")
        self.assertFalse(old_companion.exists())
        self.assertIn(
            'document_path: "docs/renamed.md"',
            new_companion.read_text(encoding="utf-8"),
        )

    def test_reconcile_keeps_same_id_replacement_paired(self) -> None:
        document = self.write("docs/replaced.md", self.document(UUID_ONE))
        companion = self.write(
            ".metadata/docs/replaced.metadata.md",
            self.companion(UUID_ONE, "docs/replaced.md") + "\n## v1.0.0\nOriginal history\n",
        )
        original_companion = companion.read_bytes()
        document.write_text(
            self.document(UUID_ONE, extra='  version: "2.0.0"\n')
            + "\nReplacement content\n",
            encoding="utf-8",
            newline="",
        )

        reports = doc_metadata.reconcile(self.root, apply=True)

        self.assertEqual(reports, [])
        self.assertEqual(companion.read_bytes(), original_companion)

    def test_reconcile_follows_both_file_move_and_preserves_history(self) -> None:
        old_document = self.write("docs/old.md", self.document(UUID_ONE))
        old_companion = self.write(
            ".metadata/docs/old.metadata.md",
            self.companion(UUID_ONE, "docs/old.md") + "\n## v1.0.0\nHistory survives\n",
        )
        history = old_companion.read_text(encoding="utf-8").split("\n## v1.0.0", 1)[1]
        new_document = self.root / "docs/moved.md"
        new_companion = self.root / ".metadata/docs/old-moved.metadata.md"
        old_document.rename(new_document)
        old_companion.rename(new_companion)

        reports = doc_metadata.reconcile(self.root, apply=True)

        expected_companion = self.root / ".metadata/docs/moved.metadata.md"
        self.assertEqual([report["kind"] for report in reports], ["moved-pair"])
        self.assertFalse(new_companion.exists())
        moved_text = expected_companion.read_text(encoding="utf-8")
        self.assertIn('document_path: "docs/moved.md"', moved_text)
        self.assertTrue(moved_text.endswith("\n## v1.0.0" + history))

    def test_reconcile_does_not_adopt_or_delete_changed_id_history(self) -> None:
        document = self.write("docs/changed-id.md", self.document(UUID_ONE))
        companion = self.write(
            ".metadata/docs/changed-id.metadata.md",
            self.companion(UUID_ONE, "docs/changed-id.md"),
        )
        original_companion = companion.read_bytes()
        document.write_text(self.document(UUID_TWO), encoding="utf-8", newline="")

        reports = doc_metadata.reconcile(self.root, apply=True        )
        self.assertEqual(
            {(report["kind"], report.get("document_id")) for report in reports},
            {("orphan", UUID_ONE), ("missing-companion", UUID_TWO)},
        )
        self.assertIn(f'document_id: "{UUID_TWO}"', document.read_text(encoding="utf-8"))
        self.assertEqual(companion.read_bytes(), original_companion)

    def test_reconcile_preserves_one_sided_deletions_and_cannot_detect_both_deleted(self) -> None:
        deleted_document = self.write("docs/deleted-document.md", self.document(UUID_ONE))
        retained_companion = self.write(
            ".metadata/docs/deleted-document.metadata.md",
            self.companion(UUID_ONE, "docs/deleted-document.md"),
        )
        deleted_document.unlink()

        reports = doc_metadata.reconcile(self.root, apply=True)

        self.assertEqual(
            [(report["kind"], report.get("document_id")) for report in reports],
            [("orphan", UUID_ONE)],
        )
        self.assertTrue(retained_companion.exists())
        retained_companion.unlink()

        retained_document = self.write("docs/deleted-companion.md", self.document(UUID_TWO))
        deleted_companion = self.write(
            ".metadata/docs/deleted-companion.metadata.md",
            self.companion(UUID_TWO, "docs/deleted-companion.md"),
        )
        deleted_companion.unlink()

        reports = doc_metadata.reconcile(self.root, apply=True)

        self.assertEqual(
            [(report["kind"], report.get("document_id")) for report in reports],
            [("missing-companion", UUID_TWO)],
        )
        self.assertTrue(retained_document.exists())
        self.assertFalse(deleted_companion.exists())
        retained_document.unlink()

        both_deleted_document = self.write(
            "docs/both-deleted.md",
            self.document("33333333-3333-4333-8333-333333333333"),
        )
        both_deleted_companion = self.write(
            ".metadata/docs/both-deleted.metadata.md",
            self.companion("33333333-3333-4333-8333-333333333333", "docs/both-deleted.md"),
        )
        both_deleted_document.unlink()
        both_deleted_companion.unlink()

        self.assertEqual(doc_metadata.reconcile(self.root, apply=True), [])

    def test_case_only_move_uses_a_temporary_name(self) -> None:
        source = self.write(".metadata/docs/Case.metadata.md", "history")
        target = self.root / ".metadata/docs/case.metadata.md"

        doc_metadata._move_companion(source, target)

        self.assertTrue(target.exists())
        self.assertEqual(target.read_text(encoding="utf-8"), "history")
        self.assertFalse(list(target.parent.glob("*.tmp")))

    def test_hook_emits_empty_response_and_returns_failure_with_findings(self) -> None:
        empty_output = io.StringIO()
        with contextlib.redirect_stdout(empty_output):
            empty_code = doc_metadata.main(["reconcile", "--hook", "--root", str(self.root)])
        self.assertEqual((empty_code, empty_output.getvalue().strip()), (0, "{}"))

        self.write("docs/missing.md", self.document(UUID_ONE))
        report_output = io.StringIO()
        with contextlib.redirect_stdout(report_output):
            report_code = doc_metadata.main(["reconcile", "--hook", "--root", str(self.root)])
        self.assertEqual(report_code, 1)
        self.assertTrue(
            json.loads(report_output.getvalue())["systemMessage"].startswith(
                "Metadata reconciliation reports:"
            )
        )

    def test_check_reports_malformed_ids_and_leftover_changelog_keys(self) -> None:
        self.write(
            "docs/bad.md",
            "---\ntitle: Bad\n---\n<!--\ncontext_metadata:\n  document_id: \"not-a-uuid\"\n  changelog: \"old.md\"\n-->\n",
        )

        reports = doc_metadata._findings(self.root)
        kinds = [report["kind"] for report in reports]

        self.assertIn("malformed-document-id", kinds)
        self.assertIn("leftover-changelog", kinds)


if __name__ == "__main__":
    unittest.main()
