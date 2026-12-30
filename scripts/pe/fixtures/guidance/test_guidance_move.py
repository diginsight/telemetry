from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


PE_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PE_ROOT))

import guidance_move


class GuidanceMoveTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.source = ".copilot/context/old/topic.md"
        self.target = ".copilot/context/090-writing/topic.md"
        self.companion = ".metadata/copilot/context/old/topic.metadata.md"
        self.companion_target = ".metadata/copilot/context/090-writing/topic.metadata.md"
        self.plan = "src/docs/90.00-issues/209901/example.plan.md"
        self.inactive_plan = "src/docs/90.00-issues/209901/closed.plan.md"
        self.reference = ".github/prompts/example.prompt.md"
        self.script = "scripts/example.py"
        self.repository_metadata = "authoring-config.yml"
        self.generated = "src/docs/07-other-components/generated.md"
        self.fixture = "scripts/pe/fixtures/guidance/unchanged.md"
        self._write(
            self.source,
            "See [topic](topic.md) and [layout](metadata-layout.md).\n",
        )
        self._write(".copilot/context/old/metadata-layout.md", "Metadata layout\n")
        self._write(
            self.companion,
            "Historical path: .copilot/context/old/topic.md\n",
        )
        self._write(
            self.reference,
            "[topic](../../.copilot/context/old/topic.md)\nagent: legacy-worker\n",
        )
        self._write(
            self.script,
            'guidance_path = ".copilot/context/old/topic.md"\n',
        )
        self._write(
            self.repository_metadata,
            'repository:\n  guidance_paths:\n    system_parameters: ".copilot/context/old/topic.md"\n',
        )
        self._write(
            self.plan,
            "\n".join(
                [
                    "---",
                    'status: "in-progress"',
                    "execution_history: [legacy-worker]",
                    "executor:",
                    "  delegates:",
                    '    - "legacy-worker — current delegate"',
                    "---",
                    "| Pending | .copilot/context/old/topic.md | 🟡 todo |",
                    "| Complete | .copilot/context/old/topic.md | ✅ done |",
                    "<!-- inline .copilot/context/old/topic.md -->",
                    "<!--",
                    "execution_history: legacy-worker",
                    "path: .copilot/context/old/topic.md 🟡 todo",
                    "-->",
                    "| After comment | .copilot/context/old/topic.md | 🟡 todo |",
                    "",
                ]
            ),
        )
        self._write(
            self.inactive_plan,
            "\n".join(
                [
                    "---",
                    'status: "done"',
                    "executor:",
                    "  delegates:",
                    '    - "legacy-worker — completed delegate"',
                    "---",
                    "# Closed plan",
                    "",
                ]
            ),
        )
        self._write(self.generated, "Generated reference: .copilot/context/old/topic.md\n")
        self._write(self.fixture, "Fixture reference: .copilot/context/old/topic.md\n")
        self.original = self._snapshot()
        self.manifest = {
            "version": 1,
            "batch": "guidance-fixture",
            "moves": [
                {"source": self.source, "target": self.target},
                {"source": self.companion, "target": self.companion_target},
            ],
            "rewrites": [{"old": "legacy-worker", "new": "internal-legacy-worker"}],
        }

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def test_callable_rename_updates_current_executor_and_run_guide_not_history(self) -> None:
        for status in ("draft", "actionable", "in-progress"):
            with self.subTest(status=status):
                text = (
                    f"---\nstatus: {status}\nexecution_history: [legacy-worker]\n"
                    "executor:\n  agent: legacy-worker\n  entry: Select legacy-worker\n"
                    "  delegates: [legacy-worker]\n---\n"
                    "## How to run this plan\nSelect legacy-worker.\nKeep legacy-worker.extension.\n"
                    "<!-- legacy-worker -->\n"
                    "| Previous session | legacy-worker | ✅ done |\n"
                    "### Previous setup (✅ done)\nInvoked legacy-worker.\n"
                    "### Next setup\nInvoke legacy-worker.\n"
                    "## Prior observations\nRan legacy-worker.\n"
                )
                result = guidance_move._rewrite_plan_pending_rows(
                    text, self.plan, self.plan, [], self.manifest["rewrites"]
                )
                self.assertIn("  agent: internal-legacy-worker\n", result)
                self.assertIn("  entry: Select internal-legacy-worker\n", result)
                self.assertIn("  delegates: [internal-legacy-worker]\n", result)
                self.assertIn("Select internal-legacy-worker.\n", result)
                self.assertIn("Keep legacy-worker.extension.\n", result)
                self.assertIn("execution_history: [legacy-worker]", result)
                self.assertIn("<!-- legacy-worker -->", result)
                self.assertIn("| Previous session | legacy-worker | ✅ done |", result)
                self.assertIn("Invoked legacy-worker.", result)
                self.assertIn("Invoke internal-legacy-worker.", result)
                self.assertIn("Ran legacy-worker.", result)
        closed = text.replace("status: in-progress", "status: done")
        self.assertEqual(
            guidance_move._rewrite_plan_pending_rows(
                closed, self.plan, self.plan, [], self.manifest["rewrites"]
            ),
            closed,
        )

    def _write(self, relative: str, content: str) -> None:
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8", newline="")

    def _snapshot(self) -> dict[str, bytes]:
        return {
            path.relative_to(self.root).as_posix(): path.read_bytes()
            for path in self.root.rglob("*")
            if path.is_file()
        }

    def test_batch_moves_with_rewrites_digest_map_history_and_generated_page_skips(self) -> None:
        journal_path = self.root / "batch-journal.json"
        result = guidance_move.apply_batch(self.manifest, self.root, journal_path)

        self.assertFalse((self.root / self.source).exists())
        self.assertTrue((self.root / self.target).is_file())
        self.assertEqual(
            result["old_to_new"],
            {self.source: self.target, self.companion: self.companion_target},
        )
        self.assertEqual(result["moves"], 2)
        self.assertEqual(len(result["move_digests"]), 2)
        for item in result["move_digests"]:
            target_bytes = (self.root / item["target"]).read_bytes()
            self.assertEqual(item["expected_sha256"], item["target_sha256"])
            self.assertEqual(
                item["target_sha256"],
                guidance_move._sha256(target_bytes),
            )

        reference = (self.root / self.reference).read_text(encoding="utf-8")
        script = (self.root / self.script).read_text(encoding="utf-8")
        repository_metadata = (self.root / self.repository_metadata).read_text(encoding="utf-8")
        plan = (self.root / self.plan).read_text(encoding="utf-8")
        inactive_plan = (self.root / self.inactive_plan).read_text(encoding="utf-8")
        pending_row = next(line for line in plan.splitlines() if line.startswith("| Pending |"))
        completed_row = next(line for line in plan.splitlines() if line.startswith("| Complete |"))
        after_comment = next(
            line for line in plan.splitlines() if line.startswith("| After comment |")
        )
        self.assertIn("../../.copilot/context/090-writing/topic.md", reference)
        moved_source = (self.root / self.target).read_text(encoding="utf-8")
        self.assertIn("[layout](../old/metadata-layout.md)", moved_source)
        self.assertIn(".copilot/context/090-writing/topic.md", script)
        self.assertIn(".copilot/context/090-writing/topic.md", repository_metadata)
        self.assertNotIn(".copilot/context/old/topic.md", repository_metadata)
        self.assertIn("internal-legacy-worker", reference)
        self.assertNotIn("agent: legacy-worker", reference)
        self.assertIn('    - "internal-legacy-worker — current delegate"', plan)
        self.assertIn("execution_history: [legacy-worker]", plan)
        self.assertIn("execution_history: legacy-worker", plan)
        self.assertIn('    - "legacy-worker — completed delegate"', inactive_plan)
        self.assertIn(".copilot/context/090-writing/topic.md", pending_row)
        self.assertNotIn(".copilot/context/090-writing/topic.md", completed_row)
        self.assertIn(".copilot/context/old/topic.md | ✅ done", completed_row)
        self.assertIn("path: .copilot/context/old/topic.md 🟡 todo", plan)
        self.assertIn(".copilot/context/090-writing/topic.md | 🟡 todo", after_comment)
        self.assertEqual(
            (self.root / self.companion_target).read_bytes(),
            self.original[self.companion],
        )
        self.assertEqual(
            (self.root / self.generated).read_bytes(),
            self.original[self.generated],
        )
        self.assertEqual(
            (self.root / self.fixture).read_bytes(),
            self.original[self.fixture],
        )
        self.assertTrue(journal_path.is_file())

    def test_reverse_restores_every_original_byte_and_replay_is_non_mutating(self) -> None:
        journal_path = self.root / "batch-journal.json"
        result = guidance_move.apply_batch(self.manifest, self.root, journal_path)
        journal = guidance_move._load_journal(journal_path)

        reversed_result = guidance_move.reverse_batch(journal, self.root)
        self.assertEqual(reversed_result["restored_files"], len(journal["preimages"]))
        journal_path.unlink()
        self.assertEqual(self._snapshot(), self.original)

        replay = guidance_move.replay_batch(self.manifest, self.root)
        self.assertEqual(replay["replay"], "pass")
        self.assertEqual(replay["replayed_moves"], result["moves"])
        self.assertEqual(self._snapshot(), self.original)

    def test_explicit_reference_files_are_rewritten_and_reversible(self) -> None:
        manifest = {
            **self.manifest,
            "reference_files": [self.generated],
        }
        journal_path = self.root / "explicit-reference-journal.json"

        guidance_move.apply_batch(manifest, self.root, journal_path)

        rewritten = (self.root / self.generated).read_text(encoding="utf-8")
        self.assertIn(".copilot/context/090-writing/topic.md", rewritten)
        self.assertNotIn(".copilot/context/old/topic.md", rewritten)
        journal = guidance_move._load_journal(journal_path)
        self.assertEqual(journal["reference_files"], [self.generated])
        self.assertIn(self.generated, journal["rewritten_files"])

        guidance_move.reverse_batch(journal, self.root)
        journal_path.unlink()
        self.assertEqual(self._snapshot(), self.original)

    def test_scoped_link_repairs_repoint_and_unlink_exact_occurrences(self) -> None:
        self._write(
            self.generated,
            "[moved](old/topic.md#section) [moved](old/topic.md) [retired](old/retired.md)\n",
        )
        before = self._snapshot()
        manifest = {
            **self.manifest,
            "reference_files": [self.generated],
            "link_repairs": [
                {
                    "page": self.generated,
                    "target": "old/topic.md",
                    "current_target": "new/topic.md",
                    "resolution": "repoint",
                    "count": 2,
                },
                {
                    "page": self.generated,
                    "target": "old/retired.md",
                    "resolution": "unlink-retired-target",
                    "count": 1,
                },
            ],
        }
        journal_path = self.root / "link-repair-journal.json"

        guidance_move.apply_batch(manifest, self.root, journal_path)

        rewritten = (self.root / self.generated).read_text(encoding="utf-8")
        self.assertEqual(
            rewritten,
            "[moved](new/topic.md#section) [moved](new/topic.md) `retired`\n",
        )
        journal = guidance_move._load_journal(journal_path)
        self.assertEqual(len(journal["link_repairs"]), 2)

        guidance_move.reverse_batch(journal, self.root)
        journal_path.unlink()
        self.assertEqual(self._snapshot(), before)

    def test_explicit_file_updates_and_creations_are_journaled_and_reversible(self) -> None:
        created = ".github/prompts/new.prompt.md"
        retired = ".github/prompts/legacy.prompt.md"
        self._write(retired, "Retired after the replacement is created.\n")
        before = self._snapshot()
        updated_content = "Updated register content.\n"
        created_content = "---\nname: new-prompt\n---\n"
        manifest = {
            **self.manifest,
            "retirements": [{"source": retired, "successor": created}],
            "aliases": {retired: created},
            "file_updates": [
                {
                    "path": self.repository_metadata,
                    "expected_sha256": guidance_move._sha256(
                        (self.root / self.repository_metadata).read_bytes()
                    ),
                    "content": updated_content,
                }
            ],
            "file_creations": [{"path": created, "content": created_content}],
        }
        journal_path = self.root / "explicit-writes-journal.json"

        result = guidance_move.apply_batch(manifest, self.root, journal_path)

        self.assertEqual(result["file_updates"], 1)
        self.assertEqual(result["file_creations"], 1)
        self.assertEqual(result["retirements"], 1)
        self.assertEqual(
            (self.root / self.repository_metadata).read_text(encoding="utf-8"),
            updated_content,
        )
        self.assertEqual(
            (self.root / created).read_text(encoding="utf-8"),
            created_content,
        )
        journal = guidance_move._load_journal(journal_path)
        self.assertEqual(journal["file_creations"], [created])

        reversed_result = guidance_move.reverse_batch(journal, self.root)
        journal_path.unlink()
        self.assertEqual(reversed_result["removed_created_files"], 1)
        self.assertEqual(self._snapshot(), before)

    def test_file_update_requires_the_fingerprinted_input_hash(self) -> None:
        manifest = {
            **self.manifest,
            "file_updates": [
                {
                    "path": self.repository_metadata,
                    "expected_sha256": "0" * 64,
                    "content": "Updated register content.\n",
                }
            ],
        }

        with self.assertRaisesRegex(guidance_move.GuidanceMoveError, "input hash"):
            guidance_move.apply_batch(
                manifest, self.root, self.root / "invalid-update-journal.json"
            )

    def test_update_only_batch_replay_restores_original_bytes(self) -> None:
        before = self._snapshot()
        updated_content = "Updated register content.\n"
        manifest = {
            "version": 1,
            "batch": "update-only",
            "moves": [],
            "file_updates": [
                {
                    "path": self.repository_metadata,
                    "expected_sha256": guidance_move._sha256(
                        (self.root / self.repository_metadata).read_bytes()
                    ),
                    "content": updated_content,
                }
            ],
        }

        replay = guidance_move.replay_batch(manifest, self.root)

        self.assertEqual(replay["replay"], "pass")
        self.assertEqual(replay["restored_files"], 1)
        self.assertEqual(self._snapshot(), before)

    def test_required_move_source_hashes_are_verified(self) -> None:
        manifest = {
            **self.manifest,
            "require_source_hashes": True,
            "moves": [
                {
                    **item,
                    "expected_sha256": guidance_move._sha256(
                        (self.root / item["source"]).read_bytes()
                    ),
                }
                for item in self.manifest["moves"]
            ],
        }
        journal_path = self.root / "fingerprinted-moves-journal.json"

        guidance_move.apply_batch(manifest, self.root, journal_path)
        guidance_move.reverse_batch(guidance_move._load_journal(journal_path), self.root)
        journal_path.unlink()
        self.assertEqual(self._snapshot(), self.original)

        stale = {
            **manifest,
            "moves": [
                {**manifest["moves"][0], "expected_sha256": "0" * 64},
                manifest["moves"][1],
            ],
        }
        with self.assertRaisesRegex(guidance_move.GuidanceMoveError, "source hash"):
            guidance_move.apply_batch(
                stale, self.root, self.root / "stale-source-journal.json"
            )

    def test_alias_mentions_retirements_and_empty_folder_pruning_reverse_cleanly(self) -> None:
        empty_retired = ".github/agents/legacy-empty/retired.agent.md"
        retained_retired = ".github/agents/legacy-kept/retired.agent.md"
        keep_file = ".github/agents/legacy-kept/keep.txt"
        self._write(empty_retired, "Retired after mapping.\n")
        self._write(retained_retired, "Retired after mapping.\n")
        self._write(keep_file, "Keep this unrelated file.\n")
        reference = self.root / self.reference
        reference.write_text(
            reference.read_text(encoding="utf-8")
            + f"Retired entries: {empty_retired}, {retained_retired}\n",
            encoding="utf-8",
            newline="",
        )
        before = self._snapshot()
        manifest = {
            **self.manifest,
            "retirements": [
                {"source": empty_retired, "successor": self.target},
                {"source": retained_retired, "successor": self.target},
            ],
            "aliases": {
                empty_retired: self.target,
                retained_retired: self.target,
            },
        }
        journal_path = self.root / "retirement-journal.json"
        result = guidance_move.apply_batch(manifest, self.root, journal_path)

        updated_reference = reference.read_text(encoding="utf-8")
        self.assertNotIn(empty_retired, updated_reference)
        self.assertNotIn(retained_retired, updated_reference)
        self.assertEqual(updated_reference.count(self.target), 3)
        self.assertEqual(result["retirements"], 2)
        self.assertIn(".github/agents/legacy-empty", result["pruned_directories"])
        self.assertFalse((self.root / empty_retired).exists())
        self.assertFalse((self.root / ".github/agents/legacy-empty").exists())
        self.assertTrue((self.root / ".github/agents/legacy-kept").is_dir())
        self.assertEqual((self.root / keep_file).read_text(encoding="utf-8"), "Keep this unrelated file.\n")

        journal = guidance_move._load_journal(journal_path)
        self.assertIn(".github/agents/legacy-empty", journal["pruned_directories"])
        self.assertIn(".metadata/copilot/context/old", journal["pruned_directories"])
        self.assertNotIn(".github/agents/legacy-kept", journal["pruned_directories"])
        reversed_result = guidance_move.reverse_batch(journal, self.root)
        journal_path.unlink()
        self.assertEqual(reversed_result["restored_retirements"], 2)
        self.assertTrue((self.root / ".github/agents/legacy-empty").is_dir())
        self.assertEqual(self._snapshot(), before)

    def test_coverage_inventory_paths_are_rewritten_and_reversible(self) -> None:
        inventory = "src/docs/_evidence/_page-inventory.md"
        retired = ".copilot/context/old/retired.md"
        successor = ".copilot/context/090-writing/replacement.md"
        move_digest = "1" * 64
        retirement_digest = "2" * 64
        self._write(retired, "Retired source.\r\n")
        self._write(successor, "Replacement.\r\n")
        original_inventory = (
            "---\r\n"
            "title: Coverage inventory\r\n"
            "coverage_inputs:\r\n"
            f"  {retired}: {retirement_digest}\r\n"
            f"  {self.source}: {move_digest}\r\n"
            "---\r\n"
            "Body.\r\n"
        )
        self._write(inventory, original_inventory)
        before = self._snapshot()
        manifest = {
            **self.manifest,
            "retirements": [{"source": retired, "successor": successor}],
            "coverage_inventories": [inventory],
        }
        journal_path = self.root / "coverage-inventory-journal.json"

        result = guidance_move.apply_batch(manifest, self.root, journal_path)

        updated_inventory = (self.root / inventory).read_bytes()
        self.assertEqual(
            updated_inventory,
            (
                "---\r\n"
                "title: Coverage inventory\r\n"
                "coverage_inputs:\r\n"
                f"  {self.target}: {move_digest}\r\n"
                f"  {retired}: {retirement_digest}\r\n"
                "---\r\n"
                "Body.\r\n"
            ).encode("utf-8"),
        )
        self.assertNotIn(b"\n", updated_inventory.replace(b"\r\n", b""))
        self.assertEqual(
            result["coverage_inputs_rewritten"],
            [
                {
                    "inventory": inventory,
                    "source": self.source,
                    "target": self.target,
                    "digest": move_digest,
                }
            ],
        )
        self.assertEqual(
            result["coverage_inputs_dependents"],
            [{"inventory": inventory, "path": retired, "digest": retirement_digest}],
        )

        journal = guidance_move._load_journal(journal_path)
        self.assertIn(inventory, journal["preimages"])
        guidance_move.reverse_batch(journal, self.root)
        journal_path.unlink()
        self.assertEqual(self._snapshot(), before)

    def test_fractional_move_updates_pair_pointer_but_preserves_history(self) -> None:
        history = "Historical source: .copilot/context/old/topic.md\r\n"
        self._write(
            self.companion,
            f'---\r\ndocument_path: "{self.source}"\r\n---\r\n{history}',
        )
        self.manifest["moves"][0]["target"] = ".copilot/context/01.00-writing/topic.md"
        self.manifest["moves"][1]["target"] = ".metadata/copilot/context/01.00-writing/topic.metadata.md"
        journal = self.root / "fractional-journal.json"
        guidance_move.apply_batch(self.manifest, self.root, journal)
        actual = (self.root / self.manifest["moves"][1]["target"]).read_bytes()
        self.assertIn(b'document_path: ".copilot/context/01.00-writing/topic.md"\r\n', actual)
        self.assertTrue(actual.endswith(history.encode("utf-8")))
        guidance_move.reverse_batch(guidance_move._load_journal(journal), self.root)
        self.assertIn(self.source, (self.root / self.companion).read_text(encoding="utf-8"))

    def test_archives_and_closed_plan_pending_text_are_not_rewritten(self) -> None:
        for path in (".copilot/changelogs/topic.md", ".copilot/metadata/topic.md"):
            self._write(path, self.source)
        self._write(self.inactive_plan, f"---\nstatus: done\n---\n{self.source} 🟡 todo\n")
        before = self._snapshot()
        guidance_move.apply_batch(self.manifest, self.root, self.root / "history-journal.json")
        for path in (".copilot/changelogs/topic.md", ".copilot/metadata/topic.md", self.inactive_plan):
            self.assertEqual((self.root / path).read_bytes(), before[path])

    def test_existing_targets_and_unsafe_paths_are_rejected_without_changes(self) -> None:
        (self.root / self.target).parent.mkdir(parents=True, exist_ok=True)
        (self.root / self.target).write_text("do not overwrite", encoding="utf-8")
        before = self._snapshot()
        with self.assertRaisesRegex(guidance_move.GuidanceMoveError, "target already exists"):
            guidance_move.apply_batch(
                {"version": 1, "moves": [{"source": self.source, "target": self.target}]},
                self.root,
                self.root / "rejected-journal.json",
            )
        self.assertEqual(self._snapshot(), before)
        with self.assertRaisesRegex(guidance_move.GuidanceMoveError, "repository-relative"):
            guidance_move._repo_path(r"C:\\outside\\secret.md", "source")

    def test_failed_write_rolls_back_partial_outputs(self) -> None:
        journal_path = self.root / "failed-journal.json"
        original_replace = os.replace
        calls = 0

        def fail_second_replace(source: str, target: str) -> None:
            nonlocal calls
            calls += 1
            if calls == 2:
                raise OSError("fixture write failure")
            original_replace(source, target)

        with patch.object(guidance_move.os, "replace", side_effect=fail_second_replace):
            with self.assertRaisesRegex(guidance_move.GuidanceMoveError, "rolled back"):
                guidance_move.apply_batch(self.manifest, self.root, journal_path)

        self.assertEqual(self._snapshot(), self.original)
        self.assertFalse(journal_path.exists())

    def test_tampered_journal_paths_are_rejected(self) -> None:
        journal_path = self.root / "invalid-journal.json"
        journal_path.write_text(
            json.dumps(
                {
                    "format": 1,
                    "moves": [{"source": "old.md", "target": "../outside.md"}],
                    "old_to_new": {"old.md": "../outside.md"},
                    "preimages": {"old.md": "eA=="},
                    "postimages": {"../outside.md": "0" * 64},
                }
            ),
            encoding="utf-8",
        )
        with self.assertRaisesRegex(guidance_move.GuidanceMoveError, "escapes the repository"):
            guidance_move._load_journal(journal_path)


if __name__ == "__main__":
    unittest.main()
