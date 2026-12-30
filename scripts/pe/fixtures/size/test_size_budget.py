from __future__ import annotations

import contextlib
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import size_budget


FIXTURE_DIR = Path(__file__).resolve().parent


class SizeBudgetTests(unittest.TestCase):
    def test_budget_table_path_comes_from_alternate_repository_metadata(self) -> None:
        with tempfile.TemporaryDirectory(prefix="budget-root-") as temporary:
            root = Path(temporary)
            (root / "authoring-config.yml").write_text(
                """repository:
  root: "."
  guidance_paths:
    system_parameters: "standards/system-parameters.md"
""",
                encoding="utf-8",
            )
            table = root / "standards" / "system-parameters.md"
            table.parent.mkdir(parents=True)
            table.write_text(
                "## Token Budgets\n\n| Parameter | Value |\n"
                "| Context file max | 321 tokens |\n",
                encoding="utf-8",
            )

            budgets = size_budget._parse_budget_table(root=root)

        self.assertEqual(budgets["Context file max"], size_budget.Budget(321, "tokens"))

    def test_budget_rows_are_parsed_from_fixture_table(self) -> None:
        budgets = size_budget._parse_budget_table(FIXTURE_DIR / "budget-table.md")
        self.assertEqual(budgets["Context file max"], size_budget.Budget(2500, "tokens"))
        self.assertEqual(budgets["Template file max"], size_budget.Budget(100, "lines"))
        self.assertEqual(
            size_budget.budget_for(
                ".copilot/context/example.md",
                budget_file=FIXTURE_DIR / "budget-table.md",
            ),
            2500,
        )

    def test_measure_tokens(self) -> None:
        result = size_budget.measure("example.md", "Hello, world!")
        encoding = size_budget._token_encoding()
        if encoding is None:
            self.assertEqual(result, size_budget.Measurement(3, "tokens", "approx"))
        else:
            self.assertEqual(
                result,
                size_budget.Measurement(
                    len(encoding.encode("Hello, world!")), "tokens", "tiktoken"
                ),
            )

    def test_measure_template_lines(self) -> None:
        self.assertEqual(
            size_budget.measure(".github/templates/example.md", "first\nsecond\n"),
            size_budget.Measurement(2, "lines", "lines"),
        )

    def test_measure_uses_labeled_approximation_when_tiktoken_is_unavailable(self) -> None:
        with patch.object(size_budget, "tiktoken", None):
            self.assertEqual(
                size_budget.measure("example.md", "12345"),
                size_budget.Measurement(2, "tokens", "approx"),
            )

    def test_classifies_all_four_budget_statuses(self) -> None:
        self.assertEqual(size_budget.classify(10, 10, 12), "within")
        self.assertEqual(size_budget.classify(11, 10, 10), "over-new")
        self.assertEqual(size_budget.classify(13, 10, 12), "over-grown")
        self.assertEqual(size_budget.classify(12, 10, 13), "over-held")

    def test_exit_code_passes_when_only_overheld(self) -> None:
        with (
            patch.object(size_budget, "_parse_budget_table", return_value={
                "Context file max": size_budget.Budget(10, "tokens")
            }),
            patch.object(size_budget, "_baseline_content", return_value="baseline"),
            patch.object(size_budget, "_validate_commit"),
            patch.object(size_budget, "measure", side_effect=[
                size_budget.Measurement(12, "tokens", "tiktoken"),
                size_budget.Measurement(13, "tokens", "tiktoken"),
            ]),
        ):
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                result = size_budget.main(
                    ["--baseline", "HEAD", ".copilot/context/example.md"]
                )
        self.assertEqual(result, 0)
        self.assertIn("over-held", output.getvalue())
        self.assertIn("size: pass", output.getvalue())

    def test_exit_code_fails_for_new_or_grown_overages(self) -> None:
        with (
            patch.object(size_budget, "_parse_budget_table", return_value={
                "Context file max": size_budget.Budget(10, "tokens")
            }),
            patch.object(size_budget, "measure", return_value=(
                size_budget.Measurement(12, "tokens", "tiktoken")
            )),
            patch.object(size_budget, "_validate_commit"),
            patch.object(size_budget, "_baseline_content", return_value=None),
        ):
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                result = size_budget.main(
                    ["--baseline", "HEAD", ".copilot/context/example.md"]
                )
        self.assertEqual(result, 1)
        self.assertIn("over-new", output.getvalue())
        self.assertIn("size: fail", output.getvalue())

    def test_absent_baseline_file_is_classified_as_new(self) -> None:
        with (
            patch.object(size_budget, "_parse_budget_table", return_value={
                "Context file max": size_budget.Budget(10, "tokens")
            }),
            patch.object(
                size_budget,
                "measure",
                return_value=size_budget.Measurement(12, "tokens", "tiktoken"),
            ),
            patch.object(size_budget, "_validate_commit"),
            patch.object(size_budget, "_baseline_content", return_value=None),
        ):
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                result = size_budget.main(
                    ["--baseline", "HEAD", ".copilot/context/new-file.md"]
                )
        self.assertEqual(result, 1)
        self.assertIn("over-new", output.getvalue())
        self.assertNotIn("baseline ", output.getvalue())

    def test_unmapped_file_is_reported_without_a_budget(self) -> None:
        with patch.object(
            size_budget,
            "measure",
            return_value=size_budget.Measurement(2, "tokens", "tiktoken"),
        ):
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                result = size_budget.main(["unmapped.txt"])
        self.assertEqual(result, 0)
        self.assertIn("budget n/a, unbudgeted", output.getvalue())


if __name__ == "__main__":
    unittest.main()
