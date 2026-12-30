"""Alignment mechanics: classification, local-exception protection, receipts and rollback."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import pe_align


def make_repository(root: Path, files: dict[str, str], local_paths: list[str]) -> None:
    root.mkdir()
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    config = {"repository": {"root": "."}, "alignment": {"local_paths": local_paths}}
    (root / "authoring-config.yml").write_text(json.dumps(config), encoding="utf-8")
    for relative, text in files.items():
        (root / relative).parent.mkdir(parents=True, exist_ok=True)
        (root / relative).write_bytes(text.encode("utf-8"))


class AlignmentTests(unittest.TestCase):
    def test_folder_requires_explicit_selection_and_bootstrap(self):
        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory)
            hub, peer = work / "hub", work / "folder peer"
            make_repository(hub, {}, [])
            peer.mkdir()
            args = ["--local", str(hub), "--peer", str(peer)]
            survey = ["inventory", "--output", str(work / "survey.json")]
            with self.assertRaises(SystemExit):
                pe_align.main(args + ["--folder-peer", str(peer)] + survey)
            (peer / ".github").mkdir()
            (peer / ".github/copilot-instructions.md").write_text("owner")
            with self.assertRaises(SystemExit):
                pe_align.main(args + survey)
            args.extend(["--folder-peer", str(peer)])
            self.assertEqual(pe_align.main(args + survey), 0)
            with self.assertRaises(SystemExit):
                pe_align.main(args + survey + ["--base", "HEAD"])
            self.assertFalse((peer / ".git").exists())

    def test_preservation_is_verified_and_does_not_create_phantom_matrix_rows(self):
        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory)
            hub, peer, other = work / "hub", work / "peer", work / "other"
            path = ".github/prompts/old.prompt.md"
            make_repository(hub, {}, [])
            make_repository(peer, {path: "original"}, [".copilot/legacy/*"])
            make_repository(other, {}, [])
            entries = [(path, "localize")]
            baseline = pe_align.inventory(hub, peer, None, peer)
            pe_align.snapshot(hub, peer, entries, work / "archive")
            receipt = pe_align.apply(hub, peer, entries, work / "archive")
            self.assertEqual(pe_align.verify(hub, peer, receipt, baseline, set()), [])
            self.assertEqual(pe_align.matrix(hub, [peer, other])["rows"], [])
            saved = peer / receipt[path]["preserved"]
            saved.write_text("changed")
            self.assertTrue(pe_align.verify(hub, peer, receipt, baseline, set()))
            pe_align.rollback(work / "archive")
            self.assertEqual((peer / path).read_text(), "original")
            self.assertFalse(saved.exists())

    def test_concurrent_edit_stops_entire_set(self):
        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory)
            hub, peer = work / "hub", work / "peer"
            make_repository(hub, {".github/a": "new", ".github/b": "new"}, [])
            make_repository(peer, {".github/b": "old"}, [])
            entries = [(".github/a", "push"), (".github/b", "push")]
            pe_align.snapshot(hub, peer, entries, work / "archive")
            (peer / ".github/b").write_text("user edit")
            with self.assertRaisesRegex(ValueError, "changed since snapshot"):
                pe_align.apply(hub, peer, entries, work / "archive")
            self.assertFalse((peer / ".github/a").exists())
            self.assertEqual((peer / ".github/b").read_text(), "user edit")

    def test_round_trip(self):
        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory)
            local, peer = work / "local", work / "peer"
            make_repository(local, {
                ".github/same.md": "same",
                ".github/changed.md": "new\r\n",
                ".github/eol.md": "x\r\n",
                ".github/only-here.md": "here",
                ".github/instructions/owner.md": "local owner",
            }, [".github/instructions/owner.md"])
            make_repository(peer, {
                ".github/same.md": "same",
                ".github/changed.md": "old\n",
                ".github/eol.md": "x\n",
                ".github/only-there.md": "there",
            }, [])

            report = pe_align.inventory(local, peer, None, peer)
            states = {row["path"]: row["state"] for row in report["rows"]}
            self.assertEqual(states[".github/same.md"], "identical")
            self.assertEqual(states[".github/changed.md"], "differing")
            self.assertEqual(states[".github/only-here.md"], "local-only")
            self.assertEqual(states[".github/only-there.md"], "peer-only")
            self.assertEqual(states[".github/instructions/owner.md"], "local-exception")
            self.assertEqual(states["authoring-config.yml"], "local-exception")
            relations = {row["path"]: row.get("relation") for row in report["rows"]}
            self.assertEqual(relations[".github/eol.md"], "whitespace-only")

            entries = [(".github/changed.md", "push"), (".github/only-there.md", "pull"), (".github/only-here.md", "retire")]
            archive = work / "archive"
            pe_align.snapshot(local, peer, entries, archive)
            with self.assertRaisesRegex(ValueError, "declared local"):
                pe_align.apply(local, peer, [(".github/instructions/owner.md", "push")], archive)

            receipt = pe_align.apply(local, peer, entries, archive)
            self.assertEqual((peer / ".github/changed.md").read_bytes(), b"new\r\n")
            self.assertTrue((local / ".github/only-there.md").is_file())
            self.assertFalse((local / ".github/only-here.md").exists())
            self.assertEqual(pe_align.verify(local, peer, receipt, report, set()), [])

            (local / ".github/instructions/owner.md").write_text("edited", encoding="utf-8")
            self.assertEqual(len(pe_align.verify(local, peer, receipt, report, set())), 1)
            self.assertEqual(pe_align.verify(local, peer, receipt, report, {"local:.github/instructions/owner.md"}), [])

            pe_align.rollback(archive)
            self.assertEqual((peer / ".github/changed.md").read_bytes(), b"old\n")
            self.assertFalse((local / ".github/only-there.md").exists())
            self.assertEqual((local / ".github/only-here.md").read_text(encoding="utf-8"), "here")

    def test_matrix_groups_variants_across_peers(self):
        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory)
            make_repository(work / "hub", {".github/a.md": "hub", ".github/b.md": "same", ".github/c.md": "only hub"}, [])
            make_repository(work / "one", {".github/a.md": "old\r\n", ".github/b.md": "same", ".github/d.md": "extra"}, [])
            make_repository(work / "two", {".github/a.md": "old\n", ".github/b.md": "same", ".github/c.md": "mine"}, [".github/c.md"])

            report = pe_align.matrix(work / "hub", [work / "one", work / "two"])
            rows = {row["path"]: row for row in report["rows"]}
            self.assertNotIn(".github/b.md", rows)
            self.assertEqual(rows[".github/a.md"]["shape"], "peers-agree")
            self.assertEqual(len(rows[".github/a.md"]["variants"]), 1)
            self.assertEqual(rows[".github/c.md"]["shape"], "hub-only")
            self.assertEqual(rows[".github/c.md"]["excluded"], ["two"])
            self.assertEqual(rows[".github/d.md"]["shape"], "peers-only")
            self.assertEqual(report["decisions"], 2)

    def test_matrix_reports_split_when_one_peer_matches_hub(self):
        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory)
            make_repository(work / "hub", {".github/a.md": "hub"}, [])
            make_repository(work / "one", {".github/a.md": "hub"}, [])
            make_repository(work / "two", {".github/a.md": "different"}, [])

            report = pe_align.matrix(work / "hub", [work / "one", work / "two"])
            row = report["rows"][0]
            self.assertEqual(row["shape"], "peers-split")
            self.assertEqual(report["decisions"], 1)


if __name__ == "__main__":
    unittest.main()
