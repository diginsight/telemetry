from __future__ import annotations

import hashlib
import sys
import tempfile
import unittest
from pathlib import Path


PE_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PE_ROOT))

import guidance_graph


class GuidanceGraphTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.entry_a = "agents/migration.agent.md"
        self.entry_b = "agents/validation.agent.md"
        self.target = "context/migration.md"
        self.source = "prompts/parity.prompt.md"
        for relative, content in (
            (self.entry_a, b"migration"),
            (self.entry_b, b"validation"),
            (self.target, b"context"),
            (self.source, b"prompt"),
        ):
            path = self.root / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
        self.inventory = {
            "files": [
                {
                    "path": path,
                    "sha256": hashlib.sha256((self.root / path).read_bytes()).hexdigest(),
                }
                for path in (self.entry_a, self.entry_b)
            ],
            "capabilities": [{"name": "migration"}],
            "load_samples": [
                {
                    "task": "migration",
                    "entry": self.entry_a,
                    "sha256": self.inventory_hash(self.entry_a),
                    "entry_words": 10,
                },
                {
                    "task": "validation",
                    "entry": self.entry_b,
                    "sha256": self.inventory_hash(self.entry_b),
                    "entry_words": 12,
                },
            ],
        }
        self.references = {
            "references": [
                {"source": self.entry_a, "resolved": self.target, "class": "resolved"},
                {"source": self.entry_a, "resolved": self.target, "class": "resolved"},
                {"source": self.source, "resolved": self.entry_a, "class": "resolved"},
                {"source": self.entry_b, "target": "unresolved", "class": "live-unresolved"},
                {"source": self.entry_b, "target": "sample", "class": "example"},
            ]
        }

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def inventory_hash(self, relative: str) -> str:
        return hashlib.sha256((self.root / relative).read_bytes()).hexdigest()

    def test_counts_unique_resolved_neighbors_and_excludes_nonresolved_classes(self) -> None:
        report = guidance_graph.build_report(
            self.inventory, self.references, repository_root=self.root
        )
        validation, migration = report["routes"]
        self.assertEqual(
            (migration["inbound_neighbors"], migration["outbound_neighbors"],
             migration["coupling_score"]),
            (1, 1, 2),
        )
        self.assertEqual(validation["coupling_score"], 0)
        self.assertEqual(report["classified_reference_occurrences"]["live-unresolved"], 1)
        self.assertEqual(report["unique_resolved_edges"], 2)

    def test_unique_lowest_route_is_returned_only_when_the_score_is_unambiguous(self) -> None:
        report = guidance_graph.build_report(
            self.inventory, self.references, repository_root=self.root
        )
        self.assertEqual(
            report["unique_lowest_coupling_candidate"]["task"], "validation"
        )
        self.references["references"] = [
            {"source": self.entry_a, "resolved": self.target, "class": "resolved"},
            {"source": self.source, "resolved": self.entry_a, "class": "resolved"},
            {"source": self.entry_b, "resolved": self.target, "class": "resolved"},
            {"source": self.source, "resolved": self.entry_b, "class": "resolved"},
        ]
        tied = guidance_graph.build_report(
            self.inventory, self.references, repository_root=self.root
        )
        self.assertEqual(len(tied["lowest_coupling_candidates"]), 2)
        self.assertIsNone(tied["unique_lowest_coupling_candidate"])

    def test_missing_hash_or_changed_entry_is_reported(self) -> None:
        self.inventory["files"][0]["sha256"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "fingerprint"):
            guidance_graph.build_report(
                self.inventory, self.references, repository_root=self.root
            )
        self.inventory["files"][0]["sha256"] = self.inventory_hash(self.entry_a)
        (self.root / self.entry_a).write_text("changed", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "changed since the inventory"):
            guidance_graph.build_report(
                self.inventory, self.references, repository_root=self.root
            )

    def test_unknown_reference_class_is_not_silently_ignored(self) -> None:
        self.references["references"].append(
            {"source": self.entry_a, "target": "unknown", "class": "maybe"}
        )
        with self.assertRaisesRegex(ValueError, "unknown reference class"):
            guidance_graph.build_report(self.inventory, self.references)


if __name__ == "__main__":
    unittest.main()
