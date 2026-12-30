"""Focused tests for review fingerprint freezing, verification and staged handoff checks."""

from datetime import date
import json
import tempfile
import unittest
from pathlib import Path

import figure_evidence
import review_fingerprints as fingerprints

PAGE = (
    "---\ntitle: \"Fixture\"\n---\n\n# Fixture\n\nBody text.\n\n"
    "<!--\nverification_stamp:\n"
    "  generated: \"2026-11-20\"\n"
    "  verified: \"\"\n"
    "  template: \"10.50-fixture.template.md@1.0.0\"\n"
    "  evidence:\n"
    "    - dossier: \"_evidence/fixture/code.md\"\n"
    "      observed: \"2026-11-19\"\n"
    "  gates: \"not-run\"\n"
    "  open_gaps: 0\n"
    "-->\n"
)


class FingerprintTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.docs_root = self.root / "docs"
        self.write("docs/area/page.md", PAGE)
        self.write("docs/_evidence/fixture/code.md", "dossier\n")
        self.write("templates/10.50-fixture.template.md", "template\n")
        self.write("contract.md", "contract\n")

    def write(self, relative, text):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("utf-8"))
        return path

    def freeze(self, **options):
        return fingerprints.freeze(self.root, self.docs_root, ["area/page.md"], ["contract.md"], **options)

    def test_body_hash_ignores_only_final_stamp_fields(self):
        original = fingerprints.body_bytes(PAGE.encode("utf-8"))
        stamped = PAGE.replace('verified: ""', 'verified: "2026-11-21"').replace(
            'gates: "not-run"', "gates:\n    - content-review\n    - final-confirmation"
        )
        self.assertEqual(fingerprints.body_bytes(stamped.encode("utf-8")), original)
        for changed in (PAGE.replace("Body text.", "Body text!"), PAGE.replace("open_gaps: 0", "open_gaps: 1")):
            with self.subTest(changed=changed):
                self.assertNotEqual(fingerprints.body_bytes(changed.encode("utf-8")), original)

    def test_body_hash_keeps_fields_outside_the_stamp(self):
        page = PAGE.replace("Body text.", "  verified: prose outside the stamp")
        self.assertIn(b"verified: prose outside the stamp", fingerprints.body_bytes(page.encode("utf-8")))

    def test_body_hash_keeps_nested_evidence_and_previous_stamp_fields(self):
        page = PAGE.replace(
            "  open_gaps: 0",
            '  previous_stamp:\n    verified: "2026-11-19"\n    gates: pass\n  open_gaps: 0',
        )
        original = fingerprints.body_bytes(page.encode("utf-8"))
        for changed in (
            page.replace('    verified: "2026-11-19"', '    verified: "2026-11-18"'),
            page.replace("    gates: pass", "    gates: fail"),
        ):
            with self.subTest(changed=changed):
                self.assertNotEqual(fingerprints.body_bytes(changed.encode("utf-8")), original)

    def test_verify_separates_full_and_body_changes(self):
        manifest = self.freeze()
        self.assertEqual(fingerprints.verify(self.root, manifest), [])
        self.write("docs/area/page.md", PAGE.replace('verified: ""', 'verified: "2026-11-21"'))
        self.assertEqual(fingerprints.verify(self.root, manifest), ["page full hash changed: area/page.md"])
        self.write("docs/area/page.md", PAGE.replace("Body text.", "Changed."))
        self.write("contract.md", "changed\n")
        self.assertEqual(
            fingerprints.verify(self.root, manifest),
            [
                "page full hash changed: area/page.md",
                "page body hash changed: area/page.md",
                "input hash changed: contract.md",
            ],
        )

    def test_stamp_inputs_resolve_docs_root_then_repository_root(self):
        manifest = self.freeze(template_root=self.root / "templates", include_stamp_inputs=True)
        self.assertEqual(
            sorted(manifest["inputs"]),
            ["contract.md", "docs/_evidence/fixture/code.md", "templates/10.50-fixture.template.md"],
        )
        self.write("docs/area/page.md", PAGE.replace('"_evidence/fixture/code.md"', '"docs/_evidence/fixture/code.md"'))
        manifest = self.freeze(include_stamp_inputs=True)
        self.assertIn("docs/_evidence/fixture/code.md", manifest["inputs"])

    def test_missing_page_fails_freeze(self):
        with self.assertRaises(fingerprints.FingerprintError):
            fingerprints.freeze(self.root, self.docs_root, ["area/missing.md"], [])

    def test_template_basename_resolves_recursively_across_category_split(self):
        target = ".github/templates/10.22-app-documentation-security/10.50-fixture.template.md"
        self.write(target, "security template\n")
        manifest = self.freeze(template_root=self.root / ".github/templates", include_stamp_inputs=True)
        self.assertIn(target, manifest["inputs"])

    def test_missing_or_ambiguous_template_basename_fails(self):
        root = self.root / ".github/templates"
        with self.assertRaisesRegex(fingerprints.FingerprintError, "missing template"):
            self.freeze(template_root=root, include_stamp_inputs=True)
        self.write(".github/templates/10.50-fixture.template.md", "root template\n")
        self.write(".github/templates/security/10.50-fixture.template.md", "security template\n")
        with self.assertRaisesRegex(fingerprints.FingerprintError, "ambiguous template"):
            self.freeze(template_root=root, include_stamp_inputs=True)
        self.write(
            "docs/area/page.md",
            PAGE.replace('"10.50-fixture.template.md@', '"security/10.50-fixture.template.md@'),
        )
        manifest = self.freeze(template_root=root, include_stamp_inputs=True)
        self.assertIn(".github/templates/security/10.50-fixture.template.md", manifest["inputs"])
        self.assertNotIn(".github/templates/10.50-fixture.template.md", manifest["inputs"])

    def handoff(self, **overrides):
        manifest_path = self.root / "review/manifest.json"
        manifest_path.parent.mkdir(parents=True, exist_ok=True)
        manifest_path.write_text(json.dumps(self.freeze()), encoding="utf-8")
        handoff = {
            "owner_authorization": "Owner requested review.",
            "requested_stages": ["content-review", "final-confirmation"],
            "current_stage": "content-review",
            "reviewer": "fixture reviewer",
            "scope": ["area/page.md"],
            "manifest": "manifest.json",
            "permitted_final_stamp_fields": ["verified", "gates"],
            **overrides,
        }
        path = self.root / "review/handoff.json"
        path.write_text(json.dumps(handoff), encoding="utf-8")
        return path

    def test_complete_handoff_passes(self):
        self.assertEqual(fingerprints.check_handoff(self.root, self.handoff()), [])

    def test_incomplete_or_inconsistent_handoff_fails(self):
        cases = {
            "missing reviewer": ({"reviewer": ""}, "missing field: reviewer"),
            "unknown stage": ({"requested_stages": ["final-confirmation", "content-review"]}, "requested_stages"),
            "stage not requested": ({"requested_stages": ["content-review"], "current_stage": "final-confirmation"}, "current_stage"),
            "extra stamp field": ({"permitted_final_stamp_fields": ["verified", "template"]}, "permitted_final_stamp_fields"),
            "scope mismatch": ({"scope": ["area/page.md", "area/other.md"]}, "scope does not equal"),
        }
        for name, (override, expected) in cases.items():
            with self.subTest(name=name):
                problems = fingerprints.check_handoff(self.root, self.handoff(**override))
                self.assertTrue(any(expected in problem for problem in problems), problems)

    def test_handoff_fails_when_a_bound_input_changed(self):
        path = self.handoff()
        self.write("contract.md", "changed\n")
        self.assertEqual(fingerprints.check_handoff(self.root, path), ["input hash changed: contract.md"])


    def test_changed_dossier_or_template_invalidates_proof_with_unchanged_body(self):
        manifest = self.freeze(template_root=self.root / "templates", include_stamp_inputs=True)
        for relative in ("docs/_evidence/fixture/code.md", "templates/10.50-fixture.template.md"):
            with self.subTest(changed=relative):
                original = (self.root / relative).read_bytes()
                self.write(relative, "changed\n")
                self.assertEqual(fingerprints.verify(self.root, manifest), [f"input hash changed: {relative}"])
                (self.root / relative).write_bytes(original)
        self.assertEqual(fingerprints.verify(self.root, manifest), [])

    def test_reviewer_bundle_binds_figure_asset_digest(self):
        page = PAGE.replace(
            "Body text.",
            "![Fixture view](assets/view.png)\n\n*Fixture [view](https://example.invalid/view).*",
        )
        page_path = self.write("docs/area/page.md", page)
        self.write("docs/area/assets/view.png", "pixels\n")
        evidence = figure_evidence.resolve_page(
            figure_evidence.parse_page(page, "area/page.md"), page_path, {}, as_of=date(2026, 11, 20)
        )
        bundle = sorted(figure_evidence.page_assets(evidence, self.root))
        self.assertEqual(bundle, ["docs/area/assets/view.png"])
        manifest = fingerprints.freeze(self.root, self.docs_root, ["area/page.md"], ["contract.md", *bundle])
        self.write("docs/area/assets/view.png", "other pixels\n")
        self.assertEqual(fingerprints.verify(self.root, manifest), ["input hash changed: docs/area/assets/view.png"])

    def test_only_verified_and_gates_are_exempt_from_the_body_hash(self):
        original = fingerprints.body_bytes(PAGE.encode("utf-8"))
        for changed in (
            PAGE.replace("10.50-fixture.template.md@1.0.0", "10.50-fixture.template.md@1.1.0"),
            PAGE.replace('      observed: "2026-11-19"', '      observed: "2026-11-20"'),
            PAGE.replace('  generated: "2026-11-20"', '  generated: "2026-11-21"'),
        ):
            with self.subTest(changed=changed):
                self.assertNotEqual(fingerprints.body_bytes(changed.encode("utf-8")), original)

    def test_covered_duplicate_reuses_proof_and_local_override_needs_focused_check(self):
        self.write("docs/area/other.md", PAGE.replace("Fixture", "Other"))
        manifest = fingerprints.freeze(self.root, self.docs_root, ["area/page.md", "area/other.md"], ["contract.md"])
        # A repeated report of the already-fixed caption defect: nothing it depends on changed.
        self.assertEqual(fingerprints.verify(self.root, manifest), [])
        self.write("docs/area/other.md", PAGE.replace("Fixture", "Other").replace("Body text.", "Local override."))
        self.assertEqual(
            fingerprints.verify(self.root, manifest),
            ["page full hash changed: area/other.md", "page body hash changed: area/other.md"],
        )
        self.write("docs/area/other.md", PAGE.replace("Fixture", "Other"))
        self.write("contract.md", "shared caption rule changed\n")
        self.assertEqual(fingerprints.verify(self.root, manifest), ["input hash changed: contract.md"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
