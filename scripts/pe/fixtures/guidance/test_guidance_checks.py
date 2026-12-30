from __future__ import annotations

import contextlib
import hashlib
import io
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path


PE_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PE_ROOT))

import guidance_checks


class GuidanceChecksTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def test_text_writer_preserves_existing_line_endings(self) -> None:
        target = self.root / "catalog.md"
        target.write_bytes(b"old content\r\n")
        guidance_checks._write_text(target, "new content\n")
        self.assertEqual(target.read_bytes(), b"new content\r\n")

    def test_categories_require_fixed_width_subject_and_facet(self) -> None:
        for category in ("00.00-core", "09.10-artifact-engineering-consolidated", "99.99-local"):
            with self.subTest(category=category):
                self.assertEqual(
                    guidance_checks._category_for_path(f".copilot/context/{category}/topic.md"), category
                )
                self.assertEqual(
                    guidance_checks.parse_catalog_categories(f"## Categories\n| `{category}` | Topic |\n"), {category}
                )
        for category in ("010-writing", "1.00-writing", "01.0-writing", "001.00-writing",
                         "01.100-writing", "01.00-Writing", "writing"):
            with self.subTest(category=category):
                with self.assertRaises(guidance_checks.GuidanceCheckError):
                    guidance_checks._category_for_path(f".copilot/context/{category}/topic.md")
                with self.assertRaises(guidance_checks.GuidanceCheckError):
                    guidance_checks.parse_catalog_categories(f"## Categories\n| `{category}` | Topic |\n")
        self.assertIsNone(guidance_checks._category_for_path(".copilot/context/STRUCTURE-README.md"))
        facets = [f"09.{number:02d}-facet" for number in range(100)]
        self.assertTrue(all(guidance_checks.CATEGORY_RE.fullmatch(value) for value in facets))
        self.assertEqual(facets, sorted(facets))
        self.assertIsNone(guidance_checks.CATEGORY_RE.fullmatch("09.100-overflow"))

    def _write(self, relative: str, content: str) -> Path:
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8", newline="")
        return path

    def test_inline_code_link_examples_are_not_validated_as_targets(self) -> None:
        self._write(
            "article.md",
            "`[Official Documentation](URL)`\n"
            "``[Related Guide](URL) and `literal` ``\n",
        )
        result = guidance_checks.check_markdown_links(self.root, ["article.md"])
        self.assertTrue(result[0], result[1])

        self._write("article.md", "`[Official Documentation](URL)`\n[missing](missing.md)\n")
        result = guidance_checks.check_markdown_links(self.root, ["article.md"])
        self.assertFalse(result[0])
        self.assertIn("target does not resolve: missing.md", result[1])

    def test_markdown_link_exceptions_are_exact_and_exhaustive(self) -> None:
        self._write("article.md", "[known](missing.md)\n[unexpected](also-missing.md)\n")
        exceptions = [
            {
                "source": "article.md",
                "line": 1,
                "raw": "missing.md",
                "class": "B-unresolved-at-base",
                "reason": "unresolved at base",
            }
        ]
        result = guidance_checks.check_markdown_links(
            self.root, ["article.md"], exceptions=exceptions
        )
        self.assertFalse(result[0])
        self.assertIn("target does not resolve: also-missing.md", result[1])

        self._write("article.md", "[known](missing.md)\n")
        self.assertTrue(
            guidance_checks.check_markdown_links(
                self.root, ["article.md"], exceptions=exceptions
            )[0]
        )
        self._write("article.md", "[renamed](other.md)\n")
        result = guidance_checks.check_markdown_links(
            self.root, ["article.md"], exceptions=exceptions
        )
        self.assertFalse(result[0])
        self.assertIn("listed link exception was not found", result[1])

    def test_json_link_exception_ledger_loads_as_a_list(self) -> None:
        exception = {
            "source": "article.md",
            "line": 1,
            "raw": "missing.md",
            "class": "B-unresolved-at-base",
            "reason": "unresolved at base",
        }
        path = self._write("exceptions.json", json.dumps([exception]))
        self.assertEqual(guidance_checks._load_json_list(path), [exception])

    def test_live_categories_reject_integer_empty_and_conflicting_names(self) -> None:
        for root in guidance_checks.CATEGORIZED_ROOTS:
            self._write(f"{root}/09.00-artifact-engineering/topic.md", "Topic")
        self.assertTrue(guidance_checks.check_category_tree(self.root)[0])
        self._write(".github/prompts/010-writing/topic.md", "Old category")
        self.assertFalse(guidance_checks.check_category_tree(self.root)[0])
        (self.root / ".github/prompts/010-writing/topic.md").unlink()
        (self.root / ".github/prompts/010-writing").rmdir()
        self._write(".github/agents/09.00-another-subject/topic.md", "Conflicting category")
        self.assertFalse(guidance_checks.check_category_tree(self.root)[0])
        (self.root / ".github/agents/09.00-another-subject/topic.md").unlink()
        (self.root / ".github/agents/09.00-another-subject").rmdir()
        (self.root / ".copilot/context/09.15-new-facet").mkdir()
        self.assertFalse(guidance_checks.check_category_tree(self.root)[0])
        self._write(".copilot/context/09.15-new-facet/topic.md", "Inserted facet")
        self.assertTrue(guidance_checks.check_category_tree(self.root)[0])

    def _findability_fixture(self) -> dict[str, object]:
        self._write("contract.md", "# Structure contract\n")
        self._write("index.md", "Scenario map\n")
        capabilities: list[dict[str, str]] = []
        routes: dict[str, str] = {}
        targets: list[str] = []
        for index in range(1, 8):
            paths = {
                "default_entry": f"entries/scenario-{index}.md",
                "inputs": f"inputs/scenario-{index}.md",
                "result": f"results/scenario-{index}.md",
                "owner_contract": f"owners/scenario-{index}.md",
                "loading_trigger": f"triggers/scenario-{index}.md",
            }
            for field, path in paths.items():
                self._write(path, f"{field} for scenario {index}\n")
                targets.append(path)
            route = f"/scenario-{index}"
            routes[route] = paths["default_entry"]
            capabilities.append(
                {
                    "name": f"Scenario {index}",
                    **paths,
                    "default_entry": route,
                    "proof_scenario": f"Reach all five targets for scenario {index}.",
                }
            )
        return {
            "contract_path": "contract.md",
            "capabilities": capabilities,
            "routes": routes,
            "links": {"contract.md": ["index.md"], "index.md": targets},
            "maximum_links": 2,
        }

    def _bundle(self) -> dict[str, object]:
        self._write("context/article.md", "Article\n")
        self._write("context/companion.metadata.md", "History\n")
        self._write("context/index.md", "[article](article.md)\n")
        self._write(".github/agents/01.00-writing/author.agent.md", "---\nname: 01.00-writing author\n---\n")
        self._write(
            ".github/agents/01.00-writing/internal-worker.agent.md",
            "---\nname: 01.00-writing internal-worker\nuser-invocable: false\n---\n",
        )
        self._write("rule-owner.md", "old rule\n")
        self._write("capability-owner.md", "old capability\n")
        self._write("catalog.md", "old catalog\n")
        article = self.root / "context/article.md"
        digest = hashlib.sha256(article.read_bytes()).hexdigest()
        return {
            "structure": {
                "roots": [".copilot/context"],
                "artifacts": [
                    {
                        "path": "old/article.md",
                        "target_path": ".copilot/context/01.00-writing/article.md",
                        "action": "move",
                    }
                ],
                "metadata": {"root_count": 1, "artifact_count": 1},
                "categories": [
                    {
                        "id": "01.00-writing",
                        "purpose": "Writing guidance.",
                        "roots": {
                            "context": {
                                "order_scheme": "legacy",
                                "reviewed": None,
                                "sequences": [],
                                "order_exceptions": [],
                            }
                        },
                    }
                ],
            },
            "capability_register": {
                "capabilities": [
                    {
                        "name": "Write article",
                        "default_entry": "/write-article",
                        "proof_scenario": "Create a validated article.",
                    }
                ]
            },
            "contract_categories": ["01.00-writing"],
            "snapshot": {
                "paths": ["old/article.md"],
                "references": [
                    {
                        "source": "old/index.md",
                        "target": "old/article.md",
                        "resolved": True,
                    },
                    {
                        "source": "removed/source.md",
                        "target": "removed/target.md",
                        "resolved": False,
                    },
                ],
                "capabilities": ["Write article"],
                "companions": ["old/companion.metadata.md"],
            },
            "old_to_new": {
                "old/article.md": "context/article.md",
                "old/index.md": "context/index.md",
                "old/companion.metadata.md": "context/companion.metadata.md",
            },
            "current_capabilities": ["Write article"],
            "receipt": {
                "move_digests": [
                    {
                        "target": "context/article.md",
                        "expected_sha256": digest,
                        "target_sha256": digest,
                    }
                ]
            },
            "identity": {
                "visible_names": ["01.00-writing author"],
                "handoffs": ["01.00-writing internal-worker"],
                "allowlists": ["01.00-writing author", "01.00-writing internal-worker"],
            },
            "load": {
                "baseline": {
                    "always_on_words": 100,
                    "per_task_words": {"write-article": 80},
                },
                "current": {
                    "always_on_words": 90,
                    "per_task_words": {"write-article": 75},
                },
            },
            "findability": self._findability_fixture(),
            "evolution": {
                "before_rule": {"rule-owner.md": "old rule"},
                "after_rule": {"rule-owner.md": "new rule"},
                "rule_owner_paths": ["rule-owner.md"],
                "before_capability": {
                    "capability-owner.md": "old capability",
                    "catalog.md": "old catalog",
                },
                "after_capability": {
                    "capability-owner.md": "new capability",
                    "catalog.md": "new catalog",
                },
                "capability_owner_paths": ["capability-owner.md", "catalog.md"],
                "capability_catalog_path": "catalog.md",
            },
        }

    def _structure_checks_bundle(self) -> dict[str, object]:
        category = "01.00-writing"
        context_paths = [
            f".copilot/context/{category}/00.00-index-topic.md",
            f".copilot/context/{category}/10.00-article.md",
        ]
        agent_path = f".github/agents/{category}/10.00-author.agent.md"
        prompt_path = f".github/prompts/{category}/10.00-create-article.prompt.md"
        template_path = f".github/templates/{category}/10.00-article-output.template.md"
        index_path = f".copilot/context/{category}/README.md"
        for path in context_paths:
            self._write(path, "Article guidance.\n")
        self._write(agent_path, f"---\nname: {category} author\n---\nAuthor role.\n")
        self._write(prompt_path, "---\nname: create-article\n---\nCreate an article.\n")
        self._write(template_path, "Article output.\n")
        self._write(
            index_path,
            "\n".join(
                [
                    f"# {category}",
                    "",
                    "## Reading order",
                    "",
                    f"- [{context_paths[0]}](00.00-index-topic.md)",
                    f"- [{context_paths[1]}](10.00-article.md)",
                    f"- [{agent_path}](../../../.github/agents/{category}/10.00-author.agent.md)",
                    f"- [{prompt_path}](../../../.github/prompts/{category}/10.00-create-article.prompt.md)",
                    f"- [{template_path}](../../../.github/templates/{category}/10.00-article-output.template.md)",
                    "",
                    "Legacy mention: `old/article.md`",
                    "",
                ]
            ),
        )
        self._write(
            ".copilot/ops-contract.md",
            "\n".join(
                [
                    "| Operation | Writes | Result | Absorbs |",
                    "| `investigate-<subject>` | Declared outputs | Findings | — |",
                    "| `create-or-update-<subject>` | Targets | Result | — |",
                    "| `create-<subject>` | New targets | Result | — |",
                    "| `update-<subject>` | Existing targets | Result | — |",
                    "| `run` | Plans | Execution | — |",
                    "| `align` | Guidance | Convergence | — |",
                    "",
                ]
            ),
        )
        map_path = "asset/logic-map.json"
        self._write(
            map_path,
            json.dumps(
                {
                    "clauses": [
                        {
                            "id": "article-style",
                            "source": "style rule",
                            "rationale": "One owner prevents duplication.",
                            "owner": "article.md",
                        }
                    ],
                    "tree_gaps": [
                        {
                            "path": "old/article.md",
                            "disposition": "merge",
                            "rationale": "The current article owns this rule.",
                        }
                    ],
                }
            ),
        )
        flat_roots = [
            ".github/skills",
            ".github/instructions",
            ".github/prompt-snippets",
            ".github/hooks",
        ]
        skill_path = ".github/skills/example-skill/SKILL.md"
        self._write(skill_path, "A skill.\n")
        for root in flat_roots[1:]:
            (self.root / root).mkdir(parents=True, exist_ok=True)
        register_paths = [
            *context_paths,
            index_path,
            ".copilot/context/STRUCTURE-README.md",
            ".copilot/context/00.00-core/10.10-capability-map.md",
            ".copilot/context/00.00-core/README.md",
            agent_path,
            prompt_path,
            template_path,
            skill_path,
        ]
        structure_register = {
            "roots": [*guidance_checks.CATEGORIZED_ROOTS, *flat_roots],
            "artifacts": [
                {"path": path, "target_path": path, "action": "keep"}
                for path in register_paths
            ],
            "categories": [
                {
                    "id": "00.00-core",
                    "purpose": "Core guidance.",
                    "roots": {
                        "context": {
                            "order_scheme": "legacy",
                            "reviewed": None,
                            "sequences": [],
                            "order_exceptions": [],
                        }
                    },
                },
                {
                    "id": category,
                    "purpose": "Writing methods and examples.",
                    "roots": {
                        root_key: {
                            "order_scheme": "legacy",
                            "reviewed": None,
                            "sequences": [],
                            "order_exceptions": [],
                        }
                        for root_key in ("context", "agents", "prompts", "templates")
                    },
                }
            ],
        }
        self._write(".copilot/context/STRUCTURE-README.md", "Guidance structure.\n")
        self._write(
            ".copilot/context/00.00-core/10.10-capability-map.md",
            "Capability map.\n",
        )
        self._write(
            index_path,
            guidance_checks.generate_category_readme(
                category,
                structure_register,
                None,
                {"version": "1.0.0", "last_updated": "2026-11-01"},
            )
            + "Legacy mention: `old/article.md`\n",
        )
        self._write(
            ".copilot/context/00.00-core/README.md",
            guidance_checks.generate_category_readme(
                "00.00-core",
                structure_register,
                None,
                {"version": "1.0.0", "last_updated": "2026-11-01"},
            ),
        )
        structure_path = self._write(
            "structure-register.yml", json.dumps(structure_register)
        )
        self._write("new/article.md", "Current article.\n")
        return {
            "structure_checks": {
                "operations_contract": ".copilot/ops-contract.md",
                "structure_register": structure_path.relative_to(self.root).as_posix(),
                "logic_maps": [map_path],
                "markdown_sources": [f".copilot/context/{category}"],
                "aliases": {"old/article.md": "new/article.md"},
                "mentions": [
                    {
                        "source": index_path,
                        "mention": "old/article.md",
                        "target": "new/article.md",
                    }
                ],
                "category_extension": {
                    "before": [category],
                    "after": [category, "01.15-writing"],
                    "requested": "01.15-writing",
                    "exhausted": False,
                },
            }
        }

    def test_register_matches_contract_and_rejects_unknown_categories(self) -> None:
        structure = {
            "roots": [".copilot/context"],
            "artifacts": [
                {
                    "path": "old/style.md",
                    "target_path": ".copilot/context/01.00-writing/style.md",
                    "action": "move",
                }
            ],
            "metadata": {"root_count": 1, "artifact_count": 1},
            "categories": [
                {
                    "id": "01.00-writing",
                    "purpose": "Writing guidance.",
                    "roots": {
                        "context": {
                            "order_scheme": "legacy",
                            "reviewed": None,
                            "sequences": [],
                            "order_exceptions": [],
                        }
                    },
                }
            ],
        }
        capabilities = {
            "capabilities": [
                {
                    "name": "Write",
                    "default_entry": "/write",
                    "proof_scenario": "Write one page.",
                    "workers": [],
                }
            ]
        }
        self.assertTrue(
            guidance_checks.check_register_matches_contract(
                structure, capabilities, {"01.00-writing"}
            )[0]
        )
        self.assertFalse(
            guidance_checks.check_register_matches_contract(
                structure, capabilities, {"02.00-research"}
            )[0]
        )
        structure["roots"] = ["../outside"]
        with self.assertRaises(guidance_checks.GuidanceCheckError):
            guidance_checks.check_register_matches_contract(
                structure, capabilities, {"01.00-writing"}
            )

    def test_catalog_generator_reproduces_categories_and_all_routes(self) -> None:
        register_root = guidance_checks.REPOSITORY_ROOT / ".copilot" / "config" / "guidance"
        structure = guidance_checks._load_yaml(register_root / "structure-register.yml")
        register = guidance_checks._load_yaml(register_root / "capability-register.yml")
        capabilities = register["capabilities"]
        catalog = guidance_checks.generate_capability_catalog(structure, register)
        for item in capabilities:
            expected = "| " + " | ".join(
                str(item[field]).replace("|", r"\|").replace("\r", " ").replace("\n", " ")
                for field in ("name", "category", "priority", "default_entry")
            ) + " |"
            self.assertIn(expected, catalog)
        for item in register["task_routes"]:
            expected = "| " + " | ".join(
                str(item[field]).replace("|", r"\|").replace("\r", " ").replace("\n", " ")
                for field in (
                    "task",
                    "default_role_and_handoff",
                    "required_contract_input",
                    "conditional_method",
                    "result_and_proof",
                )
            ) + " |"
            self.assertIn(expected, catalog)
            for target in item["findability"].values():
                relative = guidance_checks.posixpath.relpath(
                    target, ".copilot/context/00.00-core"
                )
                self.assertIn(f"[{target}]({relative})", catalog)
        target_categories = {
            guidance_checks._category_for_path(item["target_path"])
            for item in structure["artifacts"]
            if isinstance(item.get("target_path"), str)
        }
        target_categories.discard(None)
        self.assertEqual(guidance_checks.parse_catalog_categories(catalog), target_categories)
        self.assertIn("document_id:", catalog)
        self.assertIn("**Authority:**", catalog)
        self.assertIn("## 🧭 Host-specific audience and model controls", catalog)
        self.assertIn("## ✅ Capability preservation verification", catalog)
        self.assertIn("P0 or P1", catalog)
        self.assertNotIn("Direct agent usage", catalog)
        self.assertEqual(len([item for item in capabilities if item.get("proof_scenario")]), len(capabilities))

    def test_application_facets_have_consistent_callable_names_and_agent_routes(self) -> None:
        root = guidance_checks.REPOSITORY_ROOT
        visible: set[str] = set()
        handoffs: list[str] = []
        allowlists: list[str] = []
        for path in (root / ".github/agents").rglob("*.agent.md"):
            metadata = guidance_checks.yaml.safe_load(path.read_text(encoding="utf-8").split("---", 2)[1])
            name = metadata.get("name", path.name.removesuffix(".agent.md"))
            stem = path.name.removesuffix(".agent.md")
            role = re.sub(r"^\d{2}\.\d{2}-", "", stem)
            self.assertEqual(name, f"{path.parent.name} {role}")
            role = role.removeprefix("internal-")
            self.assertFalse(role.startswith(("pe-con-", "pe-gra-", "pe-meta-", "dev-", "devdoc-", "val-", "lh-")), name)
            if metadata.get("user-invocable", True):
                visible.add(name)
            handoffs.extend(item["agent"] for item in metadata.get("handoffs", []))
            allowlists.extend(metadata.get("agents", []))
        passed, detail = guidance_checks.check_identity_resolves(root, visible, handoffs, allowlists)
        self.assertTrue(passed, detail)
        for category in ("10.00-app-development", "10.10-app-validation", "10.20-app-documentation"):
            for kind, suffix in (("agents", ".agent.md"), ("prompts", ".prompt.md")):
                paths = list((root / ".github" / kind / category).glob("*" + suffix))
                self.assertTrue(paths, category)
                for path in paths:
                    metadata = guidance_checks.yaml.safe_load(path.read_text(encoding="utf-8").split("---", 2)[1])
                    name = metadata.get("name", path.name.removesuffix(suffix))
                    stem = path.name.removesuffix(suffix)
                    role = re.sub(r"^\d{2}\.\d{2}-", "", stem)
                    self.assertEqual(name, f"{category} {role}" if kind == "agents" else role)
                    if kind == "agents":
                        role = role.removeprefix("internal-")
                        self.assertFalse(role.startswith(("dev-", "devdoc-", "val-")), name)
        for directory in guidance_checks.CATEGORIZED_ROOTS:
            for old in ("06.00-documentation", "10.00-development", "10.10-development-documentation", "11.00-validation", "15.00-migration"):
                self.assertFalse((root / directory / old).exists())

    def test_security_audience_consumers_resolve_one_contract(self) -> None:
        root = guidance_checks.REPOSITORY_ROOT
        contract = "20.91-security-audience-contract.md"
        context = ".copilot/context/10.20-app-documentation/"
        security_context = ".copilot/context/10.22-app-documentation-security/"
        templates = ".github/templates/10.20-app-documentation/"
        security_templates = ".github/templates/10.22-app-documentation-security/"
        agents = ".github/agents/10.20-app-documentation/"
        consumers = [
            context + name for name in (
                "20.30-page-shape-catalogue.md",
                "10.40-documentation-authoring-criteria.md",
                "10.50-documentation-bindings.md",
                "20.60-renderer-contract.md",
                "30.40-verification-gates.md",
                "20.20-page-set-verification.md",
            )
        ] + [
            security_context + "20.90-security-documentation-structure.md"
        ] + [
            templates + name for name in (
                "10.40-doc-chapter-overview.template.md",
            )
        ] + [
            security_templates + name for name in (
                "20.80-doc-security-category.template.md",
                "20.90-doc-security-control-family.template.md",
                "30.10-doc-security-model.template.md",
                "30.15-doc-security-internal.template.md",
                "30.20-doc-security-posture.template.md",
                "30.30-doc-security-requirement-index.template.md",
            )
        ] + [
            agents + name for name in (
                "10.90-manager.agent.md", "90.10-internal-author.agent.md",
                "90.70-internal-security-investigator.agent.md",
                "90.80-internal-verifier.agent.md",
            )
        ]
        self.assertTrue((root / security_context / contract).is_file())
        for path in consumers:
            with self.subTest(path=path):
                self.assertIn(contract, (root / path).read_text(encoding="utf-8"))
        passed, detail = guidance_checks.check_markdown_links(
            root, consumers + [security_context + contract]
        )
        self.assertTrue(passed, detail)

    def test_security_internal_shape_preserves_reader_and_gap_fields(self) -> None:
        root = guidance_checks.REPOSITORY_ROOT
        template = (root / ".github/templates/10.22-app-documentation-security/"
                    "30.15-doc-security-internal.template.md").read_text(encoding="utf-8")
        for field in (
            "classification: internal", "publish: false", "search: {exclude: true}",
            "companion_of:", "<!-- security-reader:start -->",
            "<!-- security-reader:end -->", "## 🔬 Internal analysis",
            "## 📎 APPENDIX: Summary of gaps and recommended changes",
            "| Nature |", "| Priority and rationale |", "| Disposition |",
            "| Scope and requirement links |", "| Evidence and limits |",
            "| Owner role |", "| Recommendation |", "| Closure evidence |",
            "| Alternative | Action | Pros | Cons |",
        ):
            with self.subTest(field=field):
                self.assertIn(field, template)
        self.assertLess(template.index("security-reader:end"), template.index("## 🔬 Internal analysis"))
        self.assertLess(template.index("## 🔬 Internal analysis"), template.index("## 📎 APPENDIX:"))
        self.assertLessEqual(len(template.splitlines()), 100)

    def test_security_audience_conflicting_legacy_directives_are_replaced(self) -> None:
        root = guidance_checks.REPOSITORY_ROOT
        excluded = {
            ".github/templates/10.22-app-documentation-security/30.10-doc-security-model.template.md":
                "State that protection is not established, keep the essential limitation here",
            ".github/templates/10.22-app-documentation-security/30.20-doc-security-posture.template.md":
                "State shortfalls as absences without exploit detail",
            ".github/templates/10.22-app-documentation-security/20.80-doc-security-category.template.md":
                "Keep unresolved and missing-key units in the visible gap table",
            ".github/templates/10.22-app-documentation-security/20.90-doc-security-control-family.template.md":
                "**Recommend for every limit**",
            ".copilot/context/10.20-app-documentation/30.40-verification-gates.md":
                "Posture, family, and requirement-index pages open with **At a glance**",
        }
        for path, directive in excluded.items():
            with self.subTest(path=path):
                self.assertNotIn(directive, (root / path).read_text(encoding="utf-8"))

    def test_migration_validation_is_an_overlay_not_a_second_executor(self) -> None:
        root = guidance_checks.REPOSITORY_ROOT
        contract = root / ".copilot/context/11.10-app-migration-validation/10.10-parity-contract.md"
        text = contract.read_text(encoding="utf-8")
        self.assertIn("../10.10-app-validation/00.10-validation-overview.md", text)
        self.assertIn("../11.00-app-migration/10.05-ruleset-model.md", text)
        self.assertIn("Do not duplicate the shared curator, executor, or verifier", text)
        self.assertIn("produces `DIFFERS`", text)
        self.assertIn("produces `PENDING`", text)
        self.assertFalse((root / ".github/agents/11.10-app-migration-validation").exists())
        prompt = root / ".github/prompts/11.10-app-migration-validation/00.10-run-unit-parity-validation.prompt.md"
        metadata = guidance_checks.yaml.safe_load(prompt.read_text(encoding="utf-8").split("---", 2)[1])
        self.assertEqual(metadata["name"], "run-unit-parity-validation")
        self.assertEqual(metadata["tools"], ["read", "search", "grep", "glob"])
        self.assertTrue((root / ".copilot/context/10.10-app-validation/10.40-dotnet-testing-strategies.md").is_file())
        self.assertTrue((root / ".copilot/context/11.00-app-migration/10.05-ruleset-model.md").is_file())
        self.assertFalse((root / ".copilot/context/11.00-app-migration/testing-strategies.md").exists())

    def test_category_readme_includes_order_owners_and_empty_trigger_state(self) -> None:
        structure = {
            "artifacts": [
                {
                    "target_path": ".copilot/context/01.00-writing/z-topic.md",
                    "priority": "optional",
                    "owner_capability": "Write article",
                    "loading_trigger": "",
                },
                {
                    "target_path": ".copilot/context/01.00-writing/a-topic.md",
                    "priority": "essential",
                    "owner_capability": "Review article",
                    "loading_trigger": "",
                },
            ]
        }
        readme = guidance_checks.generate_category_readme(
            "01.00-writing",
            structure,
            "Writing methods and examples.",
            {"version": "1.0.0", "last_updated": "2026-11-01"},
        )
        self.assertLess(readme.index("a-topic.md"), readme.index("z-topic.md"))
        self.assertIn('domain: "prompt-engineering"', readme)
        self.assertIn('  - "../STRUCTURE-README.md"', readme)
        self.assertIn("[A topic](a-topic.md)", readme)
        self.assertIn("## Referenced by", readme)
        self.assertIn("## References", readme)
        self.assertIn("[Guidance structure contract](../STRUCTURE-README.md)", readme)
        self.assertIn('version: "1.0.0"', readme)
        self.assertIn('last_updated: "2026-11-01"', readme)

    def test_category_readme_does_not_list_itself(self) -> None:
        structure = {
            "artifacts": [
                {
                    "target_path": ".copilot/context/01.00-writing/README.md",
                    "priority": "essential",
                    "owner_capability": "Write article",
                    "loading_trigger": "always",
                },
                {
                    "target_path": ".copilot/context/01.00-writing/article-style.md",
                    "priority": "essential",
                    "owner_capability": "Write article",
                    "loading_trigger": "when authoring",
                },
                {
                    "target_path": ".github/prompts/01.00-writing/article-create.prompt.md",
                    "priority": "supporting",
                    "owner_capability": "Create article",
                    "loading_trigger": None,
                },
            ]
        }
        readme = guidance_checks.generate_category_readme(
            "01.00-writing",
            structure,
            "Writing methods and examples.",
            {
                "version": "1.0.0",
                "last_updated": "2026-11-01",
                "document_id": "4c5a0333-081c-4dd1-9edf-cf47757cf04d",
            },
        )
        self.assertNotIn("[.copilot/context/01.00-writing/README.md](README.md)", readme)
        self.assertIn("[Article style](article-style.md)", readme)
        self.assertIn(
            "[Article create](../../../.github/prompts/01.00-writing/article-create.prompt.md)",
            readme,
        )

    def test_category_readme_uses_ordinals_before_priority_or_filename(self) -> None:
        structure = {
            "artifacts": [
                {
                    "target_path": ".copilot/context/01.00-writing/20.00-later.md",
                    "priority": "essential",
                    "owner_capability": "Write article",
                    "loading_trigger": "always",
                },
                {
                    "target_path": ".copilot/context/01.00-writing/00.00-entry.md",
                    "priority": "optional",
                    "owner_capability": "Review article",
                    "loading_trigger": "on entry",
                },
            ]
        }
        readme = guidance_checks.generate_category_readme(
            "01.00-writing",
            structure,
            "Writing methods and examples.",
            {"version": "1.0.0", "last_updated": "2026-11-01"},
        )
        self.assertLess(readme.index("00.00-entry.md"), readme.index("20.00-later.md"))

    def test_oversized_category_index_uses_complete_registered_route_indexes(self) -> None:
        category = "01.00-writing"
        purpose = "Writing methods and examples."
        metadata = {"version": "1.0.0", "last_updated": "2026-11-01"}
        structure = {
            "artifacts": [
                {
                    "target_path": (
                        f".copilot/context/{category}/10.00-writing-guidance-"
                        f"artifact-{index:03d}-with-a-descriptive-filename.md"
                    ),
                    "action": "keep",
                }
                for index in range(140)
            ],
            "categories": [
                {
                    "id": category,
                    "purpose": purpose,
                    "roots": {
                        "context": {
                            "order_scheme": "legacy",
                            "reviewed": None,
                            "sequences": [],
                            "order_exceptions": [],
                        }
                    },
                }
            ],
        }
        route_indexes = guidance_checks.generate_category_route_indexes(
            category, structure, purpose, metadata
        )
        self.assertTrue(route_indexes)
        for path, content in route_indexes.items():
            structure["artifacts"].append(
                {
                    "path": path,
                    "target_path": path,
                    "action": "keep",
                    "generated_index": True,
                }
            )
            guidance_checks._write_text(self.root / path, content)
        readme = guidance_checks.generate_category_readme(
            category, structure, purpose, metadata
        )
        index_path = f".copilot/context/{category}/README.md"
        guidance_checks._write_text(self.root / index_path, readme)

        self.assertLess(len(readme.encode("utf-8")), 12 * 1024)
        passed, detail = guidance_checks.check_category_indexes(self.root, structure)
        self.assertTrue(passed, detail)

        missing_route = next(iter(route_indexes))
        (self.root / missing_route).unlink()
        self.assertFalse(
            guidance_checks.check_category_indexes(self.root, structure)[0]
        )

    def test_category_registry_requires_purpose_and_every_populated_root_state(self) -> None:
        structure = {
            "artifacts": [
                {"target_path": ".copilot/context/01.00-writing/10.00-style.md"},
                {"target_path": ".github/agents/01.00-writing/10.00-writer.agent.md"},
            ],
            "categories": [
                {
                    "id": "01.00-writing",
                    "purpose": "Writing methods.",
                    "roots": {
                        "context": {
                            "order_scheme": "legacy",
                            "reviewed": None,
                            "sequences": [],
                            "order_exceptions": [],
                        },
                        "agents": {
                            "order_scheme": "legacy",
                            "reviewed": None,
                            "sequences": [],
                            "order_exceptions": [],
                        },
                    },
                }
            ],
        }
        self.assertTrue(guidance_checks.check_category_registry(structure)[0])
        self.assertIn("2 roots remain legacy", guidance_checks.check_category_ordering(self.root, structure)[1])

        del structure["categories"][0]["purpose"]
        result = guidance_checks.check_category_registry(structure)
        self.assertFalse(result[0])
        self.assertIn("purpose is missing", result[1])

        structure["categories"][0]["purpose"] = "Writing methods."
        del structure["categories"][0]["roots"]["agents"]
        result = guidance_checks.check_category_registry(structure)
        self.assertFalse(result[0])
        self.assertIn("root states differ", result[1])

    def test_root_order_gates_are_scoped_and_gapped_positions_need_no_parent(self) -> None:
        entry_path = ".copilot/context/01.00-writing/00.10-entry.md"
        context_path = ".copilot/context/01.00-writing/10.11-added-without-parent.md"
        agent_path = ".github/agents/01.00-writing/15.10-agent.agent.md"
        index_path = ".copilot/context/01.00-writing/README.md"
        self._write(entry_path, "Entry guidance.\n")
        self._write(context_path, "Added guidance.\n")
        self._write(agent_path, "Legacy agent.\n")
        self._write(index_path, "Generated index.\n")
        structure = {
            "artifacts": [
                {"target_path": entry_path},
                {"target_path": context_path},
                {"target_path": agent_path},
                {"target_path": index_path},
            ],
            "categories": [
                {
                    "id": "01.00-writing",
                    "purpose": "Writing methods.",
                    "roots": {
                        "context": {
                            "order_scheme": "role-bands",
                            "reviewed": "2026-11-19",
                            "sequences": [],
                            "order_exceptions": [],
                        },
                        "agents": {
                            "order_scheme": "legacy",
                            "reviewed": None,
                            "sequences": [],
                            "order_exceptions": [],
                        },
                    },
                }
            ],
        }
        self.assertTrue(guidance_checks.check_category_ordering(self.root, structure)[0])
        structure["categories"][0]["roots"]["agents"]["order_scheme"] = "role-bands"
        structure["categories"][0]["roots"]["agents"]["reviewed"] = "2026-11-19"
        self.assertFalse(guidance_checks.check_category_ordering(self.root, structure)[0])

    def test_external_sequence_uses_canonical_chapter_table_and_justified_gaps(self) -> None:
        authority = ".copilot/context/chapter-authority.md"
        first = ".copilot/context/01.00-writing/40.01-chapter-intro.md"
        third = ".copilot/context/01.00-writing/40.90-chapter-security.md"
        self._write(
            authority,
            "## Canonical chapters\n\n"
            "| Order | Chapter | Owns | Contract |\n"
            "|---|---|---|---|\n"
            "| 1 | Home | Orientation | Home contract |\n"
            "| 2 | Getting started | Build and run | Getting started contract |\n"
            "| 3 | Architecture | Structure | Architecture contract |\n",
        )
        self._write(first, "First chapter.\n")
        self._write(third, "Third chapter.\n")
        structure = {
            "artifacts": [{"target_path": first}, {"target_path": third}],
            "categories": [
                {
                    "id": "01.00-writing",
                    "purpose": "Writing methods.",
                    "roots": {
                        "context": {
                            "order_scheme": "role-bands",
                            "reviewed": "2026-11-19",
                            "sequences": [
                                {
                                    "name": "chapter-guides",
                                    "root": "context",
                                    "band": "40",
                                    "authority": authority,
                                    "members": [
                                        {"source_id": "01", "path": first},
                                        {"source_id": "03", "path": third},
                                    ],
                                    "justified_gaps": ["02"],
                                }
                            ],
                            "order_exceptions": [],
                        }
                    },
                }
            ],
        }
        self.assertTrue(guidance_checks.check_category_ordering(self.root, structure)[0])
        structure["categories"][0]["roots"]["context"]["sequences"][0][
            "justified_gaps"
        ] = []
        result = guidance_checks.check_category_ordering(self.root, structure)
        self.assertFalse(result[0])
        self.assertIn("differs from authority", result[1])

    def test_yaml_template_and_non_callable_support_formats_are_checked(self) -> None:
        template = ".github/templates/01.00-writing/10.10-site.template.yml"
        support = ".github/prompts/01.00-writing/90.10-run-contract.md"
        self._write(template, "site_name: Example\n")
        self._write(
            support,
            "---\ntitle: Run contract\ndescription: Support notes.\n---\nNotes.\n",
        )
        self.assertTrue(guidance_checks.check_template_formats(self.root)[0])
        self.assertTrue(guidance_checks.check_non_callable_support(self.root)[0])
        self._write(
            support,
            "---\ntitle: Run contract\nname: run-contract\ntools: [read]\n---\nNotes.\n",
        )
        result = guidance_checks.check_non_callable_support(self.root)
        self.assertFalse(result[0])
        self.assertIn("callable fields", result[1])
        self._write(template, "site_name: [broken\n")
        self.assertFalse(guidance_checks.check_template_formats(self.root)[0])

    def test_digest_check_compares_actual_target_bytes(self) -> None:
        path = self._write("moved/topic.md", "preserved text\n")
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        receipt = {
            "move_digests": [
                {"target": "moved/topic.md", "expected_sha256": digest, "target_sha256": digest}
            ]
        }
        self.assertTrue(guidance_checks.check_digest_equal(receipt, self.root)[0])
        path.write_text("changed text\n", encoding="utf-8")
        self.assertFalse(guidance_checks.check_digest_equal(receipt, self.root)[0])

    def test_stage_consistency_checks_resolved_links_capabilities_and_companions(self) -> None:
        self._write("context/index.md", "[article](article.md)\n")
        self._write("context/article.md", "Article\n")
        self._write("context/companion.metadata.md", "History\n")
        snapshot = {
            "paths": ["old/index.md", "old/article.md"],
            "references": [
                {"source": "old/index.md", "target": "old/article.md", "resolved": True},
                {"source": "gone/source.md", "target": "gone/target.md", "resolved": False},
            ],
            "capabilities": ["Write article"],
            "companions": ["old/companion.metadata.md"],
        }
        old_to_new = {
            "old/index.md": "context/index.md",
            "old/article.md": "context/article.md",
            "old/companion.metadata.md": "context/companion.metadata.md",
        }
        result = guidance_checks.check_stage_consistency(
            snapshot, self.root, old_to_new, ["Write article"]
        )
        self.assertTrue(result[0], result[1])

        self._write("context/index.md", "[article](missing.md)\n")
        failed_reference = guidance_checks.check_stage_consistency(
            snapshot, self.root, old_to_new, ["Write article"]
        )
        self.assertFalse(failed_reference[0])
        failed_capability = guidance_checks.check_stage_consistency(
            snapshot, self.root, old_to_new, ["Different capability"]
        )
        self.assertFalse(failed_capability[0])

    def test_stage_consistency_accepts_only_unique_basename_references(self) -> None:
        self._write("context/index.md", "See `article.md`.\n")
        self._write("docs/article.md", "Article\n")
        snapshot = {
            "paths": ["old/index.md", "old/article.md"],
            "references": [
                {"source": "old/index.md", "target": "old/article.md", "resolved": True},
            ],
            "capabilities": [],
        }
        old_to_new = {
            "old/index.md": "context/index.md",
            "old/article.md": "docs/article.md",
        }
        result = guidance_checks.check_stage_consistency(snapshot, self.root, old_to_new, [])
        self.assertTrue(result[0], result[1])

        self._write("other/article.md", "Another article\n")
        snapshot["paths"].append("other/article.md")
        ambiguous = guidance_checks.check_stage_consistency(snapshot, self.root, old_to_new, [])
        self.assertFalse(ambiguous[0])

    def test_identity_check_validates_catalog_visibility_and_handoffs(self) -> None:
        self._write(".github/agents/01.00-writing/author.agent.md", "---\nname: 01.00-writing author\n---\n")
        self._write(
            ".github/agents/01.00-writing/internal-worker.agent.md",
            "---\nname: 01.00-writing internal-worker\nuser-invocable: false\n---\n",
        )
        self.assertTrue(
            guidance_checks.check_identity_resolves(
                self.root,
                {"01.00-writing author"},
                ["01.00-writing internal-worker"],
                ["01.00-writing author"],
            )[0]
        )
        self.assertFalse(
            guidance_checks.check_identity_resolves(
                self.root,
                {"01.00-writing author", "stale-entry"},
                ["01.00-writing internal-worker"],
                [],
            )[0]
        )
        self.assertFalse(
            guidance_checks.check_identity_resolves(
                self.root,
                {"01.00-writing author"},
                ["missing-worker"],
                [],
            )[0]
        )

    def test_identity_check_strips_file_ordinal_from_agent_name(self) -> None:
        self._write(
            ".github/agents/01.00-writing/10.00-author.agent.md",
            "---\nname: 01.00-writing author\n---\n",
        )
        self.assertTrue(
            guidance_checks.check_identity_resolves(
                self.root, {"01.00-writing author"}, [], []
            )[0]
        )
        self._write(
            ".github/agents/01.00-writing/10.00-author.agent.md",
            "---\nname: 01.00-writing 10.00-author\n---\n",
        )
        self.assertFalse(
            guidance_checks.check_identity_resolves(
                self.root, {"01.00-writing 10.00-author"}, [], []
            )[0]
        )

    def test_category_names_are_explicit_exact_and_visibility_preserving(self) -> None:
        category = "10.10-development-documentation"
        name = category + " devdoc-manager"
        worker = category + " internal-devdoc-author"
        self._write(
            f".github/agents/{category}/internal-devdoc-author.agent.md",
            f'---\nname: "{worker}"\nuser-invocable: false\n---\n',
        )
        path = f".github/agents/{category}/devdoc-manager.agent.md"
        for declaration in (
            "", "name: devdoc-manager\n", f'name: "{category}--devdoc-manager"\n',
            'name: "10.00-development devdoc-manager"\n',
            f'name: "{category}  devdoc-manager"\n',
        ):
            with self.subTest(declaration=declaration):
                self._write(path, f"---\n{declaration}description: Manager\n---\n")
                self.assertFalse(
                    guidance_checks.check_identity_resolves(self.root, {name}, [worker], [worker])[0]
                )
        self._write(path, f'---\nname: "{name}"\n---\n')
        self.assertTrue(
            guidance_checks.check_identity_resolves(self.root, {name}, [worker], [worker])[0]
        )
        self.assertFalse(
            guidance_checks.check_identity_resolves(self.root, {name}, ["internal-devdoc-author"], [worker])[0]
        )
        self._write(".github/agents/loose.agent.md", "---\nname: loose\n---\n")
        self.assertFalse(
            guidance_checks.check_identity_resolves(self.root, {name, "loose"}, [worker], [worker])[0]
        )

    def test_load_check_rejects_growth_missing_samples_and_boolean_counts(self) -> None:
        baseline = {"always_on_words": 100, "per_task_words": {"write": 50}}
        current = {"always_on_words": 90, "per_task_words": {"write": 45}}
        self.assertTrue(guidance_checks.check_load(baseline, current)[0])
        self.assertFalse(
            guidance_checks.check_load(
                baseline, {"always_on_words": 101, "per_task_words": {"write": 45}}
            )[0]
        )
        self.assertFalse(
            guidance_checks.check_load(
                baseline, {"always_on_words": 90, "per_task_words": {}}
            )[0]
        )
        with self.assertRaises(guidance_checks.GuidanceCheckError):
            guidance_checks.check_load(
                {"always_on_words": True, "per_task_words": {"write": 50}},
                current,
            )

    def test_findability_requires_all_five_targets_for_seven_scenarios_within_two_links(self) -> None:
        fixture = self._findability_fixture()
        result = guidance_checks.check_findability(
            fixture["contract_path"],
            fixture["capabilities"],
            fixture["routes"],
            fixture["links"],
            self.root,
            fixture["maximum_links"],
        )
        self.assertTrue(result[0], result[1])

        fixture["links"]["index.md"].remove("inputs/scenario-1.md")
        fixture["links"]["index.md"].append("middle.md")
        fixture["links"]["middle.md"] = ["inputs/scenario-1.md"]
        self._write("middle.md", "intermediate link\n")
        too_far = guidance_checks.check_findability(
            fixture["contract_path"],
            fixture["capabilities"],
            fixture["routes"],
            fixture["links"],
            self.root,
            fixture["maximum_links"],
        )
        self.assertFalse(too_far[0])

    def test_findability_uses_links_read_from_markdown(self) -> None:
        fixture = self._findability_fixture()
        capabilities = fixture["capabilities"]
        targets = sorted(
            {
                fixture["routes"].get(path, path) if field == "default_entry" else path
                for capability in capabilities
                for field, path in capability.items()
                if field in {"default_entry", "inputs", "result", "owner_contract", "loading_trigger"}
            }
        )
        self._write("contract.md", "[Capability map](index.md)\n")
        self._write(
            "index.md",
            "\n".join(f"[{path}]({path})" for path in targets) + "\n",
        )
        links = guidance_checks.markdown_link_graph(self.root, ["contract.md", "index.md"])
        self.assertTrue(
            guidance_checks.check_findability(
                fixture["contract_path"],
                capabilities,
                fixture["routes"],
                links,
                self.root,
                fixture["maximum_links"],
            )[0]
        )
        self._write("index.md", "[only the map](index.md)\n")
        links = guidance_checks.markdown_link_graph(self.root, ["contract.md", "index.md"])
        result = guidance_checks.check_findability(
            fixture["contract_path"],
            capabilities,
            fixture["routes"],
            links,
            self.root,
            fixture["maximum_links"],
        )
        self.assertFalse(result[0])

    def test_findability_rejects_incomplete_scenario_sets_and_unsafe_paths(self) -> None:
        fixture = self._findability_fixture()
        fixture["capabilities"].pop()
        incomplete = guidance_checks.check_findability(
            fixture["contract_path"],
            fixture["capabilities"],
            fixture["routes"],
            fixture["links"],
            self.root,
            fixture["maximum_links"],
        )
        self.assertFalse(incomplete[0])
        with self.assertRaises(guidance_checks.GuidanceCheckError):
            guidance_checks._relative("https://example.invalid/contract.md", "contract path")
        with self.assertRaises(guidance_checks.GuidanceCheckError):
            guidance_checks._relative(r"C:\\outside\\contract.md", "contract path")

    def test_evolution_normalizes_paths_and_rejects_duplicate_aliases(self) -> None:
        self.assertTrue(
            guidance_checks.check_evolution(
                {"rules\\owner.md": "before"},
                {"rules/owner.md": "after"},
                {"rules/owner.md"},
                "new-rule",
            )[0]
        )
        with self.assertRaisesRegex(
            guidance_checks.GuidanceCheckError, "duplicate normalized path"
        ):
            guidance_checks.check_evolution(
                {"rules\\owner.md": "first", "./rules/owner.md": "second"},
                {},
                {"rules/owner.md"},
                "new-rule",
            )

    def test_structure_checks_cover_north_star_rules_and_reject_violations(self) -> None:
        bundle = self._structure_checks_bundle()
        checks = guidance_checks._run_structure_checks(bundle, self.root)
        self.assertEqual(
            set(checks),
            {
                "prompt-names-and-verbs",
                "file-ordinals",
                "template-formats",
                "prompt-support-shape",
                "category-root-order",
                "category-index-order",
                "markdown-links",
                "alias-aware-mentions",
                "logic-maps",
                "final-tree",
                "category-extensibility",
            },
        )
        self.assertTrue(all(result["status"] == "PASS" for result in checks.values()), checks)
        bundle_path = self.root / "structure-bundle.json"
        bundle_path.write_text(json.dumps(bundle), encoding="utf-8")
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            exit_code = guidance_checks.main(
                [
                    "check-structure",
                    "--bundle",
                    str(bundle_path),
                    "--root",
                    str(self.root),
                ]
            )
        self.assertEqual(exit_code, 0)
        self.assertEqual(len(json.loads(output.getvalue())), 11)

        self._write(
            ".github/prompts/01.00-writing/20.00-unknown-operation.prompt.md",
            "---\nname: unknown-operation\n---\n",
        )
        self.assertFalse(
            guidance_checks.check_prompt_names(
                self.root,
                guidance_checks.parse_registered_verbs(
                    (self.root / ".copilot/ops-contract.md").read_text(encoding="utf-8")
                ),
            )[0]
        )

        self._write(".copilot/context/01.00-writing/unordered.md", "No ordinal.\n")
        self.assertFalse(guidance_checks.check_file_ordinals(self.root)[0])

        structure_register = guidance_checks._load_yaml(
            self.root / "structure-register.yml"
        )
        index_path = self.root / ".copilot/context/01.00-writing/README.md"
        expected_paths = [
            item["target_path"] for item in structure_register["artifacts"]
            if item["target_path"] != ".copilot/context/01.00-writing/README.md"
        ]
        expected_paths.sort(key=guidance_checks._artifact_order)
        index_path.write_text(
            "\n".join(
                [
                    "## Reading order",
                    "",
                    *[
                        f"- [{path}](target.md)"
                        for path in reversed(expected_paths)
                    ],
                    "",
                ]
            ),
            encoding="utf-8",
        )
        self.assertFalse(
            guidance_checks.check_category_indexes(self.root, structure_register)[0]
        )

        index_path.write_text("# Empty index\n\n## Reading order\n\n", encoding="utf-8")
        self.assertFalse(
            guidance_checks.check_category_indexes(self.root, structure_register)[0]
        )

        links = guidance_checks.check_markdown_links(
            self.root,
            [".copilot/context/01.00-writing"],
            {"old/article.md": "new/article.md"},
        )
        self.assertTrue(links[0], links[1])
        self._write(
            ".copilot/context/01.00-writing/10.00-article.md",
            "[legacy](../../../old/article.md)\n",
        )
        self.assertTrue(
            guidance_checks.check_markdown_links(
                self.root,
                [".copilot/context/01.00-writing"],
                {"old/article.md": "new/article.md"},
            )[0]
        )
        self._write(
            ".copilot/context/01.00-writing/10.00-article.md",
            "[missing](missing.md)\n",
        )
        self.assertFalse(
            guidance_checks.check_markdown_links(
                self.root,
                [".copilot/context/01.00-writing"],
                {"old/article.md": "new/article.md"},
            )[0]
        )

        index_path.write_text("Legacy mention: `old/article.md`\n", encoding="utf-8")
        mentions = bundle["structure_checks"]["mentions"]
        self.assertTrue(
            guidance_checks.check_alias_mentions(
                self.root, mentions, {"old/article.md": "new/article.md"}
            )[0]
        )
        self.assertFalse(
            guidance_checks.check_alias_mentions(
                self.root, mentions, {"old/article.md": "missing/article.md"}
            )[0]
        )

        invalid_map = {
            "clauses": [
                {
                    "id": "article-style",
                    "source": "style rule",
                    "rationale": "Missing an owner and move mark.",
                }
            ],
            "tree_gaps": [],
        }
        self.assertFalse(guidance_checks.check_logic_map(invalid_map)[0])
        planned_move = {
            "clauses": [
                {
                    "id": "article-style",
                    "source": "style rule",
                    "rationale": "The map records a planned move, not its final destination.",
                    "owner": "merge lane",
                    "move_mark": "move",
                }
            ],
            "tree_gaps": [],
        }
        self.assertTrue(guidance_checks.check_logic_map(planned_move)[0])

        self._write(
            ".github/templates/01.00-writing/20.00-unregistered.template.md",
            "Unregistered.\n",
        )
        self.assertFalse(
            guidance_checks.check_final_tree(self.root, structure_register)[0]
        )
        structure_register["artifacts"].append(
            {
                "path": ".copilot/context/01.00-writing/unordered.md",
                "target_path": ".copilot/context/01.00-writing/unordered.md",
                "action": "keep",
            }
        )
        scoped_pass, scoped_detail = guidance_checks.check_final_tree(
            self.root,
            structure_register,
            category_roots=[".copilot/context/01.00-writing"],
        )
        self.assertTrue(scoped_pass, scoped_detail)
        self.assertIn("scoped roots .copilot/context/01.00-writing", scoped_detail)

        self.assertFalse(
            guidance_checks.check_category_extension(
                ["01.00-writing"], ["01.15-writing"], "01.15-writing", False
            )[0]
        )
        exhausted = [f"01.{fraction:02d}-writing" for fraction in range(100)]
        self.assertTrue(
            guidance_checks.check_category_extension(
                exhausted, exhausted, None, True, "subfolder"
            )[0]
        )
        self.assertFalse(
            guidance_checks.check_category_extension(
                exhausted,
                [*exhausted, "02.00-other"],
                "02.00-other",
                True,
                "subfolder",
            )[0]
        )

    def test_file_ordinals_exempts_fixed_structure_readme(self) -> None:
        for relative_root in guidance_checks.CATEGORIZED_ROOTS:
            (self.root / relative_root).mkdir(parents=True, exist_ok=True)
        self._write(".copilot/context/STRUCTURE-README.md", "Fixed-name structure contract.\n")
        self._write(".copilot/context/01.00-writing/10.00-writing-guidance.md", "Categorized guidance.\n")

        self.assertTrue(guidance_checks.check_file_ordinals(self.root)[0])

    def test_bundle_runs_all_seven_checks_and_requires_capability_catalog_change(self) -> None:
        bundle = self._bundle()
        results = guidance_checks._run_bundle(bundle, self.root)
        self.assertEqual(
            set(results),
            {
                "stage-consistency",
                "register-matches-contract",
                "digest-equal",
                "identity-resolves",
                "load",
                "findability",
                "evolution",
            },
        )
        self.assertTrue(
            all(result["status"] == "PASS" for result in results.values()),
            results,
        )

        bundle["evolution"]["after_capability"]["catalog.md"] = (
            bundle["evolution"]["before_capability"]["catalog.md"]
        )
        failed_evolution = guidance_checks._run_bundle(bundle, self.root)["evolution"]
        self.assertEqual(failed_evolution["status"], "FAIL")

        bundle["evolution"]["after_capability"]["catalog.md"] = "new catalog"
        bundle["evolution"]["after_capability"]["capability-owner.md"] = (
            bundle["evolution"]["before_capability"]["capability-owner.md"]
        )
        failed_artifact = guidance_checks._run_bundle(bundle, self.root)["evolution"]
        self.assertEqual(failed_artifact["status"], "FAIL")

    def test_check_command_returns_json_for_all_seven_checks(self) -> None:
        bundle_path = self.root / "bundle.json"
        bundle_path.write_text(json.dumps(self._bundle()), encoding="utf-8")
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            exit_code = guidance_checks.main(
                ["check", "--bundle", str(bundle_path), "--root", str(self.root)]
            )
        self.assertEqual(exit_code, 0)
        results = json.loads(output.getvalue())
        self.assertEqual(len(results), 7)
        self.assertTrue(all(result["status"] == "PASS" for result in results.values()))


if __name__ == "__main__":
    unittest.main()
