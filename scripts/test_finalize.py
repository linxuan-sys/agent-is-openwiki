#!/usr/bin/env python3
"""Tests for openwiki-finalize.py. Run: python3 scripts/test_finalize.py"""
import contextlib
import hashlib
import io
import json
import os
import pathlib
import shutil
import sqlite3
import stat
import subprocess
import sys
import tempfile
import unittest

import importlib.util

# The script name has a hyphen, so it cannot be imported normally.
_SCRIPT = pathlib.Path(__file__).parent / "openwiki-finalize.py"
_spec = importlib.util.spec_from_file_location("finalize", _SCRIPT)
finalize = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(finalize)


class TempWiki(unittest.TestCase):
    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp())
        self.wiki = self.tmp / "openwiki"
        self.wiki.mkdir()

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def write(self, rel, text):
        p = self.wiki / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        # Use builtin open() with newline="" for Python 3.9+ compatibility
        with open(p, "w", encoding="utf-8", newline="") as f:
            f.write(text)
        return p


class TestStateWrite(TempWiki):
    def test_snapshot_writes_state_atomically(self):
        """A crash mid-write must never truncate the baseline: the file is
        written beside itself and renamed into place, leaving no .tmp behind."""
        self.write("quickstart.md", "# Q\n\nBody.\n")
        finalize.write_state(self.wiki)
        state = finalize.state_path_for(self.wiki)
        self.assertTrue(state.is_file())
        self.assertFalse(state.with_name(state.name + ".tmp").exists())
        self.assertIsNotNone(finalize.read_state(state))


class TestFrontmatter(TempWiki):
    def test_missing_frontmatter_is_backfilled_and_flagged(self):
        p = self.write("quickstart.md", "# My Repo\n\nA thing that does stuff.\n")
        finalize.pass_frontmatter(self.wiki)
        out = p.read_text(encoding="utf-8")
        self.assertTrue(out.startswith("---\n"))
        fields, body = finalize.split_frontmatter(out)
        parsed = finalize.parse_fields(fields)
        self.assertEqual(parsed["type"], "Reference")
        self.assertEqual(parsed["title"], "My Repo")
        # Upstream derives type and title only: a guessed description is worse
        # than none, so none is written.
        self.assertNotIn("description", parsed)
        self.assertEqual(parsed["openwiki_generated"], "true")
        self.assertIn("# My Repo", body)

    def test_valid_frontmatter_is_left_byte_identical(self):
        original = '---\ntype: Playbook\ntitle: Kept\n---\n\n# Kept\n\nBody.\n'
        p = self.write("kept.md", original)
        finalize.pass_frontmatter(self.wiki)
        self.assertEqual(p.read_text(encoding="utf-8"), original)

    def test_unknown_extension_fields_survive(self):
        original = (
            "---\ntype: Metric\nowner_team: platform\n"
            "custom_nested:\n  a: 1\n---\n\n# M\n\nBody.\n"
        )
        p = self.write("metric.md", original)
        finalize.pass_frontmatter(self.wiki)
        out = p.read_text(encoding="utf-8")
        self.assertIn("owner_team: platform", out)
        self.assertIn("custom_nested:", out)
        self.assertIn("  a: 1", out)

    def test_frontmatter_without_type_gains_type_and_keeps_fields(self):
        p = self.write("notype.md", "---\ntitle: Existing\nowner: me\n---\n\n# H\n\nB.\n")
        finalize.pass_frontmatter(self.wiki)
        out = p.read_text(encoding="utf-8")
        parsed = finalize.parse_fields(finalize.split_frontmatter(out)[0])
        self.assertEqual(parsed["type"], "Reference")
        self.assertEqual(parsed["title"], "Existing")
        self.assertEqual(parsed["owner"], "me")

    def test_reserved_files_are_never_given_concept_frontmatter(self):
        i = self.write("index.md", "# Index\n\n- [a](a.md)\n")
        l = self.write("log.md", "# Log\n\nentry\n")
        finalize.pass_frontmatter(self.wiki)
        self.assertNotIn("type:", i.read_text(encoding="utf-8"))
        self.assertNotIn("type:", l.read_text(encoding="utf-8"))

    def test_plan_file_gets_no_frontmatter(self):
        """FIX 1: _plan.md is a scratch file the agent deletes itself; the
        finalizer must never treat it as a concept page."""
        plan = self.write("_plan.md", "# Plan\n\nscratch notes\n")
        finalize.pass_frontmatter(self.wiki)
        self.assertNotIn("type:", plan.read_text(encoding="utf-8"))

    def test_sidebar_file_gets_no_frontmatter(self):
        """_sidebar.md is the Docsify navigation partial, not a concept page.
        Front matter injected here renders as nav content."""
        sidebar = self.write("_sidebar.md", "<!-- nav -->\n\n- [Home](/index.md)\n")
        finalize.pass_frontmatter(self.wiki)
        self.assertNotIn("type:", sidebar.read_text(encoding="utf-8"))

    def test_instructions_md_is_never_a_concept(self):
        p = self.write("INSTRUCTIONS.md", "# Instructions\n\nDo not touch.\n")
        self.write("quickstart.md", "# Quickstart\n\nStart.\n")
        finalize.pass_frontmatter(self.wiki)
        finalize.pass_indexes(self.wiki)
        self.assertNotIn("type:", p.read_text(encoding="utf-8"))
        index = (self.wiki / "index.md").read_text(encoding="utf-8")
        self.assertNotIn("INSTRUCTIONS.md", index)
        self.assertNotIn("Instructions", index)

    def test_crlf_frontmatter_is_byte_identical(self):
        """A valid CRLF file should not be modified."""
        original = "---\r\ntype: Playbook\r\ntitle: Kept\r\n---\r\n\r\n# Kept\r\n\r\nBody.\r\n"
        p = self.write("kept_crlf.md", original)
        finalize.pass_frontmatter(self.wiki)
        # Use builtin open() with newline="" for Python 3.9+ compatibility
        with open(p, encoding="utf-8", newline="") as f:
            result = f.read()
        self.assertEqual(result, original)

    def test_crlf_file_without_type_gains_type_preserving_crlf(self):
        """A CRLF file missing type should gain it without normalizing line endings."""
        original = "---\r\ntitle: Existing\r\nowner: me\r\n---\r\n\r\n# H\r\n\r\nB.\r\n"
        p = self.write("notype_crlf.md", original)
        finalize.pass_frontmatter(self.wiki)
        # Use builtin open() with newline="" for Python 3.9+ compatibility
        with open(p, encoding="utf-8", newline="") as f:
            out = f.read()
        # Should still use CRLF
        self.assertIn("\r\n", out)
        # Parse and verify fields
        parsed = finalize.parse_fields(finalize.split_frontmatter(out)[0])
        self.assertEqual(parsed["type"], "Reference")
        self.assertEqual(parsed["title"], "Existing")
        self.assertEqual(parsed["owner"], "me")

    def test_lf_behavior_unchanged(self):
        """Verify LF files still work as before."""
        p = self.write("lf_test.md", "# Title\n\nDescription.\n")
        finalize.pass_frontmatter(self.wiki)
        out = p.read_text(encoding="utf-8")
        # Should be LF, not CRLF
        self.assertNotIn("\r\n", out)
        self.assertTrue(out.startswith("---\n"))


class TestIndexes(TempWiki):
    def test_root_index_carries_okf_version_only(self):
        self.write("quickstart.md", "# Quickstart\n\nStart here.\n")
        finalize.pass_indexes(self.wiki)
        out = (self.wiki / "index.md").read_text(encoding="utf-8")
        self.assertTrue(out.startswith('---\nokf_version: "0.2"\n---\n'))
        self.assertIn("- [Quickstart](quickstart.md)", out)

    def test_subdirectory_index_has_no_frontmatter(self):
        self.write("arch/overview.md", "# Overview\n\nText.\n")
        finalize.pass_indexes(self.wiki)
        out = (self.wiki / "arch" / "index.md").read_text(encoding="utf-8")
        self.assertFalse(out.startswith("---"))
        self.assertIn("- [Overview](overview.md)", out)

    def test_root_index_links_subdirectories(self):
        self.write("arch/overview.md", "# Overview\n\nText.\n")
        finalize.pass_indexes(self.wiki)
        out = (self.wiki / "index.md").read_text(encoding="utf-8")
        self.assertIn("- [Arch](arch/index.md)", out)

    def test_label_falls_back_to_filename_when_no_h1(self):
        self.write("no-heading.md", "Just prose, no heading.\n")
        finalize.pass_indexes(self.wiki)
        out = (self.wiki / "index.md").read_text(encoding="utf-8")
        self.assertIn("- [No Heading](no-heading.md)", out)

    def test_entries_are_sorted_for_stability(self):
        self.write("b.md", "# Bee\n\nx\n")
        self.write("a.md", "# Ay\n\nx\n")
        finalize.pass_indexes(self.wiki)
        out = (self.wiki / "index.md").read_text(encoding="utf-8")
        self.assertLess(out.index("(a.md)"), out.index("(b.md)"))

    def test_orphaned_directory_index_is_removed_and_not_linked(self):
        """Directory with real page -> index created. Delete page -> index is
        removed (it is generated, and pass_links never inspects a reserved
        index, so its dead link would otherwise survive forever)."""
        # Create a page in root and arch
        self.write("quickstart.md", "# Quickstart\n\nStart here.\n")
        self.write("arch/overview.md", "# Overview\n\nText.\n")
        finalize.pass_indexes(self.wiki)
        # Verify parent linked the arch directory
        parent_out = (self.wiki / "index.md").read_text(encoding="utf-8")
        self.assertIn("- [Arch](arch/index.md)", parent_out)
        # Verify arch/index.md was created
        self.assertTrue((self.wiki / "arch" / "index.md").exists())

        # Delete the real page from arch, leaving only the index
        (self.wiki / "arch" / "overview.md").unlink()

        # Run finalizer again
        finalize.pass_indexes(self.wiki)
        # Parent index should no longer link arch
        parent_out = (self.wiki / "index.md").read_text(encoding="utf-8")
        self.assertNotIn("arch", parent_out)
        # But root still links quickstart
        self.assertIn("- [Quickstart](quickstart.md)", parent_out)
        # The orphaned index is gone, not left behind pointing at a dead page
        self.assertFalse((self.wiki / "arch" / "index.md").exists())

    def test_root_index_survives_losing_every_page(self):
        """The root index is regenerated empty rather than removed: the wiki
        still needs an entry point, and a second run is a no-op."""
        self.write("quickstart.md", "# Quickstart\n\nStart here.\n")
        finalize.pass_indexes(self.wiki)
        self.assertIn("- [Quickstart](quickstart.md)",
                      (self.wiki / "index.md").read_text(encoding="utf-8"))

        (self.wiki / "quickstart.md").unlink()
        finalize.pass_indexes(self.wiki)
        root = (self.wiki / "index.md").read_text(encoding="utf-8")
        self.assertTrue((self.wiki / "index.md").exists())
        self.assertNotIn("quickstart", root)
        self.assertIn("okf_version", root)

        # Idempotent: nothing changes on the next pass
        before = root
        self.assertEqual(finalize.pass_indexes(self.wiki), [])
        self.assertEqual((self.wiki / "index.md").read_text(encoding="utf-8"),
                         before)

    def test_plan_file_is_never_an_index_entry_or_counted_as_content(self):
        """FIX 1: _plan.md must not appear in any index, and a directory
        holding only _plan.md must not be treated as having real content."""
        self.write("quickstart.md", "# Quickstart\n\nStart here.\n")
        self.write("_plan.md", "# Plan\n\nscratch notes\n")
        self.write("scratch/_plan.md", "# Plan\n\nscratch notes\n")
        finalize.pass_indexes(self.wiki)
        root_out = (self.wiki / "index.md").read_text(encoding="utf-8")
        self.assertNotIn("_plan", root_out)
        self.assertNotIn("scratch", root_out)
        # A directory holding only _plan.md has no real content: no index.
        self.assertFalse((self.wiki / "scratch" / "index.md").exists())

    def test_sidebar_file_is_never_an_index_entry_or_counted_as_content(self):
        """_sidebar.md must not appear in any index, and a directory holding
        only a sidebar must not be treated as having real content."""
        self.write("quickstart.md", "# Quickstart\n\nStart here.\n")
        self.write("_sidebar.md", "<!-- nav -->\n\n- [Home](/index.md)\n")
        self.write("nav/_sidebar.md", "<!-- nav -->\n\n- [Home](/index.md)\n")
        finalize.pass_indexes(self.wiki)
        root_out = (self.wiki / "index.md").read_text(encoding="utf-8")
        self.assertNotIn("_sidebar", root_out)
        self.assertNotIn("nav", root_out)
        # A directory holding only _sidebar.md has no real content: no index.
        self.assertFalse((self.wiki / "nav" / "index.md").exists())

    def test_parenthesized_and_spaced_filenames_get_resolvable_hrefs(self):
        """FIX 5: render_index must not author a broken href for filenames
        containing '(', ')' or a space."""
        self.write("foo(1).md", "# Foo One\n\nBody.\n")
        self.write("has space.md", "# Has Space\n\nBody.\n")
        finalize.pass_indexes(self.wiki)
        out = (self.wiki / "index.md").read_text(encoding="utf-8")
        self.assertIn("(foo%281%29.md)", out)
        self.assertIn("(has%20space.md)", out)


class TestExcludedDirs(TempWiki):
    """openwiki/experience/ accumulates across runs instead of being regenerated,
    so every finalizer pass must treat it as invisible."""

    def seed(self):
        self.write("quickstart.md", "# Quickstart\n\nStart here.\n")
        self.write("experience/index.md", "# Experience\n\n- [a](candidates/a.md): P + C + F\n")
        self.write("experience/decisions.md", "# Decisions\n\nNothing yet.\n")
        return self.write(
            "experience/candidates/a.md",
            "# Seed paths missed the gate hook\n\nSee [b](missing.md).\n",
        )

    def test_no_frontmatter_is_backfilled_under_an_excluded_dir(self):
        p = self.seed()
        original = p.read_text(encoding="utf-8")
        finalize.pass_frontmatter(self.wiki)
        self.assertEqual(p.read_text(encoding="utf-8"), original)

    def test_no_index_is_written_inside_an_excluded_dir(self):
        self.seed()
        finalize.pass_indexes(self.wiki)
        target = self.wiki / "experience" / "candidates" / "index.md"
        self.assertFalse(target.exists(), "wrote an index into the experience layer")

    def test_root_index_links_a_populated_experience_dir(self):
        """OW-9: the exclusion keeps the finalizer from WRITING inside the
        layer; it must not make the layer unreachable. An accumulating
        knowledge base nobody can navigate to gets forgotten, so the root
        index carries exactly one fixed entry pointing at the authored
        experience/index.md -- which the finalizer still never rewrites."""
        self.seed()
        finalize.pass_indexes(self.wiki)
        root = (self.wiki / "index.md").read_text(encoding="utf-8")
        self.assertIn("quickstart.md", root)
        self.assertIn("- [Experience](experience/index.md)", root)
        self.assertEqual(root.count("experience/index.md"), 1)

    def test_root_index_omits_an_experience_dir_with_no_index(self):
        """The entry is a link this script authors, so it is only written when
        its target exists -- otherwise pass_links would annotate the root index
        as broken on the very next pass."""
        self.write("quickstart.md", "# Quickstart\n\nStart here.\n")
        self.write("experience/candidates/a.md", "# A\n\nBody.\n")
        finalize.pass_indexes(self.wiki)
        root = (self.wiki / "index.md").read_text(encoding="utf-8")
        self.assertNotIn("experience", root)

    def test_root_index_omits_an_experience_dir_holding_only_an_index(self):
        """An index-only stub has no pages behind it, so it is treated like
        any other empty directory: not linked."""
        self.write("quickstart.md", "# Quickstart\n\nStart here.\n")
        self.write("experience/index.md", "# Experience\n\nNothing yet.\n")
        finalize.pass_indexes(self.wiki)
        root = (self.wiki / "index.md").read_text(encoding="utf-8")
        self.assertNotIn("experience", root)

    def test_nested_experience_dir_is_still_never_linked(self):
        """Only a root-level experience/ is the feature. The nested case stays
        fully excluded -- see TestReportExcludedDirs for why it warns."""
        self.write("concepts/a.md", "# A\n\nBody.\n")
        self.write("concepts/experience/index.md", "# Experience\n\nBody.\n")
        self.write("concepts/experience/b.md", "# B\n\nBody.\n")
        finalize.pass_indexes(self.wiki)
        nested = (self.wiki / "concepts" / "index.md").read_text(encoding="utf-8")
        self.assertNotIn("experience", nested)

    def test_root_experience_link_is_not_flagged_broken(self):
        """End-to-end: the entry this script authors must survive the link
        pass that runs immediately after it."""
        self.seed()
        finalize.pass_indexes(self.wiki)
        finalize.pass_links(self.wiki)
        root = (self.wiki / "index.md").read_text(encoding="utf-8")
        self.assertIn("- [Experience](experience/index.md)", root)
        self.assertNotIn(MARKER, root)

    def test_authored_experience_index_is_left_byte_identical(self):
        self.seed()
        p = self.wiki / "experience" / "index.md"
        original = p.read_text(encoding="utf-8")
        finalize.pass_indexes(self.wiki)
        self.assertEqual(p.read_text(encoding="utf-8"), original)

    def test_broken_links_under_an_excluded_dir_are_not_annotated(self):
        p = self.seed()
        finalize.pass_links(self.wiki)
        self.assertNotIn("openwiki: broken internal link", p.read_text(encoding="utf-8"))

    def test_no_provenance_stamp_lands_under_an_excluded_dir(self):
        p = self.seed()
        state = finalize.state_path_for(self.wiki)
        finalize.write_state(self.wiki)
        finalize.pass_provenance(self.wiki, "test-actor", "2026-09-17T00:00:00.000Z", state)
        self.assertNotIn("generated:", p.read_text(encoding="utf-8"))


class TestReportExcludedDirs(TempWiki):
    """A populated excluded directory must be reported, not silently dropped
    (Tiger 1: EXCLUDED_DIRS matches by name at any depth with no warning)."""

    def test_populated_top_level_excluded_dir_is_not_reported(self):
        """openwiki/experience/ directly under the wiki root is intentional,
        documented, and expected -- it is the feature, not the bug. A healthy
        repo with it populated must print nothing, or the warning becomes
        noise on every run and buries the nested case it exists to catch."""
        p = self.write("experience/candidates/a.md", "# A\n\nSomething.\n")
        warnings = finalize.report_excluded_dirs(self.wiki)
        self.assertEqual(warnings, [])
        self.assertTrue(p.exists())

    def test_empty_excluded_dir_produces_no_warning(self):
        (self.wiki / "experience").mkdir()
        self.assertEqual(finalize.report_excluded_dirs(self.wiki), [])

    def test_wiki_with_no_excluded_dir_produces_no_warning(self):
        self.write("quickstart.md", "# Quickstart\n\nBody.\n")
        self.assertEqual(finalize.report_excluded_dirs(self.wiki), [])

    def test_nested_excluded_dir_is_reported(self):
        """The dangerous case: an excluded directory nested under a real
        concept directory, not the committed top-level openwiki/experience/."""
        p = self.write("concepts/experience/design.md", "# Design\n\nBody.\n")
        warnings = finalize.report_excluded_dirs(self.wiki)
        self.assertEqual(len(warnings), 1)
        self.assertIn(str(p.parent), warnings[0])

    def test_report_writes_nothing(self):
        self.write("experience/index.md", "# Experience\n\nSomething.\n")
        self.write("quickstart.md", "# Quickstart\n\nBody.\n")
        before = {
            str(f): f.stat().st_mtime_ns
            for f in self.wiki.rglob("*") if f.is_file()
        }
        finalize.report_excluded_dirs(self.wiki)
        after = {
            str(f): f.stat().st_mtime_ns
            for f in self.wiki.rglob("*") if f.is_file()
        }
        self.assertEqual(before, after)

    def test_main_prints_warning_for_nested_excluded_dir(self):
        """End-to-end: main() calls the reporting pass and the message
        reaches stdout, matching pass_indexes' diagnostic style."""
        self.write("concepts/experience/design.md", "# Design\n\nBody.\n")
        script = pathlib.Path(__file__).parent / "openwiki-finalize.py"
        r = subprocess.run(
            [sys.executable, str(script), str(self.wiki)],
            capture_output=True, text=True, timeout=10,
        )
        self.assertEqual(r.returncode, 0)
        self.assertIn("openwiki-finalize: excluded directory has markdown", r.stdout)
        self.assertIn(str(self.wiki / "concepts" / "experience"), r.stdout)


class TestAuthoredArea(TempWiki):
    """openwiki/glossary.md and openwiki/decisions/ are hand-written and carry
    no repository evidence, so every pass must treat them as invisible, while
    links *to* them still resolve. EXCLUDED_FILES/EXCLUDED_DIRS are what enforce
    that; without them pass_frontmatter would backfill the glossary,
    pass_provenance would stamp it, and pass_indexes would both link it and
    write an index into decisions/.
    """

    GLOSSARY = "# \u672f\u8bed\u8868\n\n**Claims \u53f0\u8d26**\uff1a\u8bb0\u5f55\u65ad\u8a00\u7684\u51fa\u5904\u3002\n"
    DECISION = "# \u7528 SQLite \u53f0\u8d26\n\n\u9875\u9762\u5185\u8054\u51fa\u5904\u4f1a\u5728\u91cd\u5199\u9875\u9762\u65f6\u4e22\u5931\u3002\n"

    def seed(self):
        self.write("quickstart.md", "# Quickstart\n\nStart here.\n")
        glossary = self.write("glossary.md", self.GLOSSARY)
        decision = self.write("decisions/0001-claims-ledger.md", self.DECISION)
        return glossary, decision

    def test_frontmatter_pass_leaves_both_byte_identical(self):
        glossary, decision = self.seed()
        finalize.pass_frontmatter(self.wiki)
        self.assertEqual(glossary.read_text(encoding="utf-8"), self.GLOSSARY)
        self.assertEqual(decision.read_text(encoding="utf-8"), self.DECISION)

    def test_no_index_is_written_into_decisions(self):
        self.seed()
        finalize.pass_indexes(self.wiki)
        self.assertFalse((self.wiki / "decisions" / "index.md").exists())

    def test_root_index_links_the_glossary(self):
        """The glossary is the authored area's only entry point: nothing else
        links it, so the root index owes it exactly one fixed entry. It is not
        indexed as a page -- it stays out of pass_frontmatter and provenance."""
        self.seed()
        finalize.pass_indexes(self.wiki)
        root = (self.wiki / "index.md").read_text(encoding="utf-8")
        self.assertIn("quickstart.md", root)
        self.assertIn("](glossary.md)", root)

    def test_root_index_links_decisions_once_its_index_exists(self):
        """decisions/ stays unreachable until someone authors its index.md;
        the excluded-directory rule then gives the root one entry."""
        self.seed()
        finalize.pass_indexes(self.wiki)
        self.assertNotIn("decisions", (self.wiki / "index.md").read_text(encoding="utf-8"))
        (self.wiki / "decisions" / "index.md").write_text("# Decisions\n\n- 0001\n", encoding="utf-8")
        finalize.pass_indexes(self.wiki)
        root = (self.wiki / "index.md").read_text(encoding="utf-8")
        self.assertIn("decisions/index.md", root)

    def test_provenance_pass_stamps_neither(self):
        glossary, decision = self.seed()
        finalize.write_state(self.wiki)
        finalize.pass_provenance(
            self.wiki, "m", "2026-09-07T12:00:00Z", finalize.state_path_for(self.wiki))
        self.assertNotIn("generated", glossary.read_text(encoding="utf-8"))
        self.assertNotIn("generated", decision.read_text(encoding="utf-8"))

    def test_a_link_to_the_glossary_is_not_a_broken_link(self):
        """The exclusion keeps the script from WRITING there; it must not make
        the glossary unreachable. pass_links only requires the target to exist
        on disk, so a prose link resolves and gets no marker."""
        self.seed()
        page = self.write("concepts/terms.md", "# Terms\n\nSee [glossary](../glossary.md).\n")
        finalize.pass_links(self.wiki)
        self.assertNotIn("broken internal link", page.read_text(encoding="utf-8"))

    def test_only_the_root_glossary_is_excluded(self):
        """The exclusion is root-only: a nested concepts/glossary.md is an
        ordinary page and must stay in every pass, or unrelated repositories
        would silently lose a page named like ours."""
        self.seed()
        nested = self.write("concepts/glossary.md", "# 领域词\n")
        seen = {str(p.relative_to(self.wiki)) for p in finalize.markdown_files(self.wiki)}
        self.assertIn("concepts/glossary.md", seen)
        self.assertNotIn("glossary.md", seen)
        finalize.pass_frontmatter(self.wiki)
        self.assertIn("openwiki_generated", nested.read_text(encoding="utf-8"))

    def test_full_run_is_idempotent_over_the_authored_area(self):
        self.seed()
        script = pathlib.Path(__file__).parent / "openwiki-finalize.py"
        before = {
            str(f.relative_to(self.wiki)): f.read_bytes()
            for f in self.wiki.rglob("*") if f.is_file()
        }
        for _ in range(2):
            r = subprocess.run(
                [sys.executable, str(script), str(self.wiki)],
                capture_output=True, text=True, timeout=10,
            )
            self.assertEqual(r.returncode, 0, r.stderr)
        after = {
            str(f.relative_to(self.wiki)): f.read_bytes()
            for f in self.wiki.rglob("*")
            if f.is_file() and ("glossary" in str(f) or "decisions" in str(f))
        }
        for rel, blob in after.items():
            self.assertEqual(before[rel], blob, rel)
        self.assertEqual(
            set(after),
            {k for k in before if "glossary" in k or "decisions" in k},
            "a full run deleted authored content",
        )
        self.assertNotIn("decisions/index.md", after)


class TestVersionBanner(TempWiki):
    """OW-9: a stale installed copy must announce itself.

    Three separate incidents traced back to an out-of-date finalizer doing the
    wrong thing in silence -- most recently a 0.5.x copy regenerating an
    authored openwiki/experience/index.md and stamping its candidates. The
    output gave no way to tell which copy ran. Printing the version on every
    run turns a silent wrong answer into a visible one.
    """

    def _run(self, *args):
        script = pathlib.Path(__file__).parent / "openwiki-finalize.py"
        return subprocess.run(
            [sys.executable, str(script), *args],
            capture_output=True, text=True, timeout=10,
        )

    def test_version_is_printed_on_a_normal_run(self):
        self.write("a.md", "# A\n\nBody.\n")
        r = self._run(str(self.wiki))
        self.assertEqual(r.returncode, 0)
        self.assertIn("openwiki-finalize: version %s" % finalize.VERSION, r.stdout)

    def test_version_is_printed_in_snapshot_mode(self):
        self.write("a.md", "# A\n\nBody.\n")
        r = self._run("--snapshot", str(self.wiki))
        self.assertEqual(r.returncode, 0)
        self.assertIn("openwiki-finalize: version %s" % finalize.VERSION, r.stdout)

    def test_version_is_printed_even_when_the_wiki_is_missing(self):
        """The no-such-directory path returns early. It still has to say which
        copy ran -- 'nothing to do' from a stale script is the most misleading
        output this tool can produce."""
        r = self._run(str(self.tmp / "nope"))
        self.assertEqual(r.returncode, 0)
        self.assertIn("openwiki-finalize: version %s" % finalize.VERSION, r.stdout)

    def test_version_matches_the_npm_manifest(self):
        """The npm manifest is the version users install by. A VERSION constant
        that drifts from it would report a number nobody can act on."""
        repo = pathlib.Path(__file__).parent.parent
        manifest = json.loads(
            (repo / "package.json").read_text(encoding="utf-8"))
        self.assertEqual(finalize.VERSION, manifest["version"])


MARKER = "openwiki: broken internal link"


class TestLinks(TempWiki):
    def test_broken_link_is_annotated_and_kept(self):
        p = self.write("a.md", "# A\n\nSee [gone](missing.md).\n")
        finalize.pass_links(self.wiki)
        out = p.read_text(encoding="utf-8")
        self.assertIn("[gone](missing.md)", out)   # link preserved
        self.assertIn(MARKER, out)
        self.assertIn("missing.md", out.split(MARKER)[1])

    def test_valid_link_is_not_annotated(self):
        self.write("b.md", "# B\n\nBody.\n")
        p = self.write("a.md", "# A\n\nSee [b](b.md).\n")
        finalize.pass_links(self.wiki)
        self.assertNotIn(MARKER, p.read_text(encoding="utf-8"))

    def test_valid_anchor_passes_and_missing_anchor_fails(self):
        self.write("b.md", "# B\n\n## Real Section\n\nBody.\n")
        ok = self.write("ok.md", "# OK\n\n[x](b.md#real-section)\n")
        bad = self.write("bad.md", "# Bad\n\n[x](b.md#nope)\n")
        finalize.pass_links(self.wiki)
        self.assertNotIn(MARKER, ok.read_text(encoding="utf-8"))
        self.assertIn(MARKER, bad.read_text(encoding="utf-8"))

    def test_external_links_are_ignored_and_root_absolute_is_flagged(self):
        """A scheme points outside the wiki; a root-absolute href points at
        nothing a repository consumer can resolve, so it is a broken link."""
        p = self.write("a.md", "# A\n\n[x](https://example.com)\n")
        finalize.pass_links(self.wiki)
        self.assertNotIn(MARKER, p.read_text(encoding="utf-8"))
        p = self.write("b.md", "# B\n\n[y](/abs/path.md)\n")
        finalize.pass_links(self.wiki)
        self.assertIn("root-absolute", p.read_text(encoding="utf-8"))

    def test_image_links_are_not_checked(self):
        p = self.write("a.md", "# A\n\n![alt](missing.png)\n")
        finalize.pass_links(self.wiki)
        self.assertNotIn(MARKER, p.read_text(encoding="utf-8"))

    def test_link_inside_inline_code_is_not_checked(self):
        p = self.write("a.md", "# A\n\nWrite `[x](missing.md)` to link.\n")
        finalize.pass_links(self.wiki)
        self.assertNotIn(MARKER, p.read_text(encoding="utf-8"))

    def test_same_file_anchor_is_checked(self):
        ok = self.write("ok.md", "# OK\n\n## Real\n\n[x](#real)\n")
        bad = self.write("bad.md", "# Bad\n\n[x](#nope)\n")
        finalize.pass_links(self.wiki)
        self.assertNotIn(MARKER, ok.read_text(encoding="utf-8"))
        self.assertIn(MARKER, bad.read_text(encoding="utf-8"))

    def test_github_line_anchor_is_not_checked(self):
        self.write("a.md", "# A\n\n## Real\n")
        p = self.write("b.md", "# B\n\n[x](a.md#L10-L20)\n")
        finalize.pass_links(self.wiki)
        self.assertNotIn(MARKER, p.read_text(encoding="utf-8"))

    def test_link_escaping_the_repository_root_is_flagged(self):
        p = self.write("a.md", "# A\n\n[x](../../../../etc/hosts)\n")
        finalize.pass_links(self.wiki)
        self.assertIn("escapes the repository root", p.read_text(encoding="utf-8"))

    def test_combining_marks_are_part_of_the_slug(self):
        """`Cafe` + U+0301 slugifies to "cafe" + mark, exactly as GitHub does,
        so the mark-free spelling is a different (broken) anchor."""
        p = self.write("a.md", "# A\n\n## Cafe\u0301\n\n[x](#cafe)\n")
        finalize.pass_links(self.wiki)
        self.assertIn(MARKER, p.read_text(encoding="utf-8"))

    def test_link_outside_wiki_that_exists_is_valid(self):
        (self.tmp / "README.md").write_text("# Readme\n", encoding="utf-8")
        p = self.write("a.md", "# A\n\n[readme](../README.md)\n")
        finalize.pass_links(self.wiki)
        self.assertNotIn(MARKER, p.read_text(encoding="utf-8"))

    def test_second_run_does_not_duplicate_marker(self):
        p = self.write("a.md", "# A\n\n[gone](missing.md)\n")
        finalize.pass_links(self.wiki)
        first = p.read_text(encoding="utf-8")
        finalize.pass_links(self.wiki)
        self.assertEqual(p.read_text(encoding="utf-8"), first)
        self.assertEqual(first.count(MARKER), 1)

    def test_marker_disappears_once_target_exists(self):
        p = self.write("a.md", "# A\n\n[b](b.md)\n")
        finalize.pass_links(self.wiki)
        self.assertIn(MARKER, p.read_text(encoding="utf-8"))
        self.write("b.md", "# B\n\nBody.\n")
        finalize.pass_links(self.wiki)
        self.assertNotIn(MARKER, p.read_text(encoding="utf-8"))

    def test_idempotence_with_no_trailing_newline(self):
        """FIX 1: File with no trailing newline must remain byte-identical on re-run."""
        p = self.write("a.md", "# A\n\n[gone](missing.md)")  # no trailing \n
        finalize.pass_links(self.wiki)
        first = p.read_text(encoding="utf-8")
        finalize.pass_links(self.wiki)
        second = p.read_text(encoding="utf-8")
        self.assertEqual(second, first, "Second run must be byte-identical")
        # Verify marker is present and appears only once
        self.assertIn(MARKER, first)
        self.assertEqual(first.count(MARKER), 1)

    def test_links_in_frontmatter_are_not_annotated(self):
        """FIX 2: Broken links inside YAML frontmatter should be ignored."""
        p = self.write("a.md",
            "---\n"
            "type: Reference\n"
            "title: Test\n"
            "description: See [broken](nope.md) link\n"
            "---\n\n"
            "# A\n\n[valid](b.md)\n"
        )
        self.write("b.md", "# B\n\nBody.\n")
        finalize.pass_links(self.wiki)
        out = p.read_text(encoding="utf-8")
        # The broken link in frontmatter must NOT get a marker; frontmatter is unchanged
        frontmatter = out.split("---")[1]
        self.assertIn("description: See [broken](nope.md) link", frontmatter)
        self.assertNotIn(MARKER, frontmatter)
        # Overall file has no markers (valid body link, ignored frontmatter)
        self.assertNotIn(MARKER, out)

    def test_links_in_fenced_code_blocks_are_not_annotated(self):
        """FIX 3: Links inside fenced code blocks should not be annotated."""
        p = self.write("a.md",
            "# A\n\n"
            "Example:\n\n"
            "```markdown\n"
            "[broken](missing.md)\n"
            "```\n\n"
            "[valid](b.md)\n"
        )
        self.write("b.md", "# B\n\nBody.\n")
        finalize.pass_links(self.wiki)
        out = p.read_text(encoding="utf-8")
        # The broken link inside the fence should NOT get a marker
        lines = out.split("\n")
        fence_section = "\n".join(lines[3:6])  # The ``` ... ``` part
        self.assertNotIn(MARKER, fence_section)
        # Overall file should have no marker since only the fenced link is broken
        self.assertNotIn(MARKER, out)

    def test_duplicate_headings_are_disambiguated(self):
        """FIX 4: Duplicate heading slugs should be disambiguated like GitHub."""
        self.write("b.md",
            "# B\n\n"
            "## Dup\n\n"
            "First duplicate.\n\n"
            "## Dup\n\n"
            "Second duplicate.\n\n"
            "## Dup\n\n"
            "Third duplicate.\n"
        )
        p = self.write("a.md",
            "# A\n\n"
            "[first](b.md#dup)\n"
            "[second](b.md#dup-1)\n"
            "[third](b.md#dup-2)\n"
        )
        finalize.pass_links(self.wiki)
        out = p.read_text(encoding="utf-8")
        # All three links should be valid (GitHub-style disambiguation)
        self.assertNotIn(MARKER, out)

    def test_tilde_fenced_code_blocks_are_not_annotated(self):
        """FIX 1 (Round 2): Links inside ~~~ fenced code blocks should not be annotated."""
        p = self.write("a.md",
            "# A\n\n"
            "Example:\n\n"
            "~~~markdown\n"
            "[broken](missing.md)\n"
            "~~~\n\n"
            "[valid](b.md)\n"
        )
        self.write("b.md", "# B\n\nBody.\n")
        finalize.pass_links(self.wiki)
        out = p.read_text(encoding="utf-8")
        # The broken link inside the ~~~ fence should NOT get a marker
        lines = out.split("\n")
        fence_section = "\n".join(lines[3:6])  # The ~~~ ... ~~~ part
        self.assertNotIn(MARKER, fence_section)
        self.assertNotIn(MARKER, out)

    def test_tilde_fence_containing_backtick_fence(self):
        """FIX 1 (Round 2): ~~~ fence is not closed by ``` line."""
        p = self.write("a.md",
            "# A\n\n"
            "~~~\n"
            "[broken](missing.md)\n"
            "```\n"
            "not closed\n"
            "~~~\n"
        )
        finalize.pass_links(self.wiki)
        out = p.read_text(encoding="utf-8")
        # Backticks inside ~~~ should not close the fence
        self.assertNotIn(MARKER, out)

    def test_crlf_file_with_broken_link_preserves_crlf(self):
        """FIX 2 (Round 2): CRLF file with broken link stays CRLF throughout."""
        original = "---\r\ntype: Reference\r\ntitle: Test\r\n---\r\n\r\n# A\r\n\r\n[broken](missing.md)\r\n"
        p = self.write("a.md", original)
        # Use open() with newline="" to read as-is (preserve CRLF)
        with open(p, encoding="utf-8", newline="") as f:
            before = f.read()
        self.assertEqual(before, original)

        finalize.pass_links(self.wiki)

        # Verify the file still has CRLF and marker is present
        with open(p, encoding="utf-8", newline="") as f:
            after = f.read()
        self.assertIn("\r\n", after, "File should preserve CRLF line endings")
        self.assertIn(MARKER, after, "File should have marker for broken link")

        # Second run must be byte-identical (idempotent)
        finalize.pass_links(self.wiki)
        with open(p, encoding="utf-8", newline="") as f:
            second = f.read()
        self.assertEqual(second, after, "Second run must be byte-identical")

    def test_crlf_marker_line_has_uniform_endings(self):
        """FIX 3 (Round 3): Marker line in CRLF file must have CRLF, not mixed."""
        original = "# CRLF\r\n\r\n[bad](missing.md)\r\n"
        p = self.write("a.md", original)

        finalize.pass_links(self.wiki)

        with open(p, encoding="utf-8", newline="") as f:
            after = f.read()

        # Verify all lines use CRLF (including marker line)
        lines = after.split("\n")
        for line in lines[:-1]:  # All but last empty element from split
            self.assertTrue(
                line.endswith("\r"),
                f"Line should end with CRLF but ends with: {repr(line[-3:])}"
            )

        # Verify marker is present
        self.assertIn(MARKER, after)

        # Second run must be byte-identical (idempotent)
        finalize.pass_links(self.wiki)
        with open(p, encoding="utf-8", newline="") as f:
            second = f.read()
        self.assertEqual(second, after, "Second run must be byte-identical")

    def test_crlf_no_trailing_newline_with_broken_link(self):
        """Interaction test: CRLF file with no trailing newline + broken link."""
        original = "# CRLF\r\n\r\n[bad](missing.md)"  # No trailing newline
        p = self.write("a.md", original)

        with open(p, encoding="utf-8", newline="") as f:
            before = f.read()
        self.assertEqual(before, original)

        finalize.pass_links(self.wiki)

        with open(p, encoding="utf-8", newline="") as f:
            after = f.read()

        # Should have marker and maintain CRLF in original lines
        self.assertIn(MARKER, after)
        self.assertIn("\r\n", after)

        # Second run must be byte-identical
        finalize.pass_links(self.wiki)
        with open(p, encoding="utf-8", newline="") as f:
            second = f.read()
        self.assertEqual(second, after, "Second run must be byte-identical")

    def test_stray_marker_at_byte_zero_does_not_accumulate(self):
        """A hand-authored/older-version marker sitting at offset 0 (no preceding
        newline) must still be stripped and regenerated cleanly, not stacked."""
        original = (
            "<!-- %s: missing.md - target not found -->\n"
            "# A\n\n[gone](missing.md)\n" % MARKER
        )
        p = self.write("a.md", original)

        finalize.pass_links(self.wiki)
        first = p.read_text(encoding="utf-8")
        self.assertEqual(first.count(MARKER), 1)
        self.assertIn("[gone](missing.md)", first)

        finalize.pass_links(self.wiki)
        second = p.read_text(encoding="utf-8")
        self.assertEqual(second, first)
        self.assertEqual(second.count(MARKER), 1)

    def test_stray_marker_at_byte_zero_clears_once_target_exists(self):
        """Self-correction must also work when the stray marker starts the file."""
        original = (
            "<!-- %s: b.md - target not found -->\n"
            "# A\n\n[b](b.md)\n" % MARKER
        )
        p = self.write("a.md", original)

        finalize.pass_links(self.wiki)
        self.assertIn(MARKER, p.read_text(encoding="utf-8"))

        self.write("b.md", "# B\n\nBody.\n")
        finalize.pass_links(self.wiki)
        after = p.read_text(encoding="utf-8")
        self.assertNotIn(MARKER, after)
        self.assertIn("[b](b.md)", after)

    def test_stray_marker_at_byte_zero_crlf(self):
        """Same stray-marker-at-offset-0 case, but in CRLF form."""
        original = (
            "<!-- %s: missing.md - target not found -->\r\n"
            "# A\r\n\r\n[gone](missing.md)\r\n" % MARKER
        )
        p = self.write("a.md", original)

        finalize.pass_links(self.wiki)
        with open(p, encoding="utf-8", newline="") as f:
            first = f.read()
        self.assertEqual(first.count(MARKER), 1)
        self.assertIn("\r\n", first)
        self.assertNotIn("\n", first.replace("\r\n", ""))  # no bare-LF snuck in

        finalize.pass_links(self.wiki)
        with open(p, encoding="utf-8", newline="") as f:
            second = f.read()
        self.assertEqual(second, first, "Second run must be byte-identical")
        self.assertEqual(second.count(MARKER), 1)

    def test_marker_shaped_comment_in_fence_survives_stripping(self):
        """FIX 2: a marker-shaped HTML comment quoted inside a fenced code
        block is content (e.g. documentation of the marker format itself)
        and must be left byte-identical across runs, while a real marker
        outside the fence is still stripped and correctly re-added."""
        fenced_marker = "<!-- %s: missing.md - target not found -->" % MARKER
        p = self.write("a.md",
            "# A\n\n"
            "This is what a marker looks like:\n\n"
            "```html\n"
            "%s\n"
            "```\n\n"
            "[gone](missing.md)\n" % fenced_marker
        )
        finalize.pass_links(self.wiki)
        first = p.read_text(encoding="utf-8")
        # The fenced marker-shaped comment must survive verbatim.
        self.assertIn(fenced_marker, first)
        # A real marker for the actual broken link must be added, exactly once.
        self.assertEqual(first.count(MARKER), 2)  # one in the fence, one real

        finalize.pass_links(self.wiki)
        second = p.read_text(encoding="utf-8")
        self.assertEqual(second, first, "Second run must be byte-identical")
        self.assertIn(fenced_marker, second)


class TestIdempotence(TempWiki):
    def snapshot(self):
        # os.walk defaults to followlinks=False: it must never descend into
        # a symlinked directory (a loop back to self.wiki included), the
        # same rule finalize._iter_dirs applies.
        result = {}
        for dirpath, dirnames, filenames in os.walk(self.wiki, followlinks=False):
            dirnames.sort()
            for name in sorted(filenames):
                if name.endswith(".md"):
                    p = pathlib.Path(dirpath) / name
                    with open(p, encoding="utf-8", newline="") as f:
                        result[str(p.relative_to(self.wiki))] = f.read()
        return result

    def run_cli(self, *extra):
        script = pathlib.Path(__file__).parent / "openwiki-finalize.py"
        # A generous but finite timeout: a symlink loop that somehow got
        # walked into should fail this test loudly, not hang the suite.
        return subprocess.run(
            [sys.executable, str(script)] + list(extra) + [str(self.wiki)],
            capture_output=True, text=True, timeout=10,
        )

    def full_run(self):
        snap = self.run_cli("--snapshot")
        self.assertEqual(snap.returncode, 0, snap.stderr)
        fin = self.run_cli()
        self.assertEqual(fin.returncode, 0, fin.stderr)

    def test_two_consecutive_full_runs_are_byte_identical(self):
        self.write("quickstart.md", "# Quickstart\n\nStart. See [arch](arch/overview.md).\n")
        self.write("arch/overview.md", "# Overview\n\nSee [gone](nope.md) and [qs](../quickstart.md).\n")
        self.write("kept.md", '---\ntype: Playbook\nowner: me\n---\n\n# Kept\n\nBody.\n')

        self.full_run()
        after_one = self.snapshot()
        state = self.tmp / ".openwiki-run.json"
        self.assertTrue(state.exists(), "finalize mode writes the rolling baseline")
        self.full_run()
        self.assertEqual(self.snapshot(), after_one)

    def test_snapshot_rebuilds_an_unreadable_baseline(self):
        """A corrupt baseline must not masquerade as 'baseline kept': that ran
        every later finalize with no baseline, so nothing was ever stamped."""
        self.write("a.md", '---\ntype: Playbook\ntitle: A\n---\n\n# A\n\nB.\n')
        (self.tmp / ".openwiki-run.json").write_text("{ truncated", encoding="utf-8")
        snap = self.run_cli("--snapshot")
        self.assertIn("baseline unreadable", snap.stdout)
        entries = json.loads((self.tmp / ".openwiki-run.json").read_text(encoding="utf-8"))
        self.assertEqual([e["page"] for e in entries], ["a.md"])
        self.write("a.md", '---\ntype: Playbook\ntitle: A\n---\n\n# A\n\nChanged.\n')
        fin = self.run_cli()
        self.assertIn("provenance 1", fin.stdout)

    def test_unreadable_baseline_is_reported_not_silent(self):
        self.write("a.md", '---\ntype: Playbook\ntitle: A\n---\n\n# A\n\nB.\n')
        (self.tmp / ".openwiki-run.json").write_text("nope", encoding="utf-8")
        fin = self.run_cli()
        self.assertIn("baseline unreadable", fin.stdout)
        self.assertIn("pages left unstamped", fin.stdout)

    def test_reporting_pass_does_not_break_idempotence(self):
        """The new reporting pass must never write, so a wiki with a nested
        excluded directory (the dangerous case) still reaches a true no-op."""
        self.write("quickstart.md", "# Quickstart\n\nStart here.\n")
        self.write("concepts/experience/design.md", "# Design\n\nBody.\n")

        self.full_run()
        after_one = self.snapshot()
        self.full_run()
        self.assertEqual(self.snapshot(), after_one)

    def test_a_populated_experience_layer_stays_byte_identical(self):
        self.write("quickstart.md", "# Quickstart\n\nStart. See [arch](arch/overview.md).\n")
        self.write("arch/overview.md", "# Overview\n\nBody.\n")
        self.write("experience/index.md", "# Experience\n\n- [a](candidates/a.md): P + C + F\n")
        self.write("experience/decisions.md", "# Decisions\n\nNothing yet.\n")
        self.write("experience/candidates/a.md", "# A\n\nSee [gone](nope.md).\n")

        self.full_run()
        after_one = self.snapshot()
        self.full_run()
        self.assertEqual(self.snapshot(), after_one)

    def test_bare_finalize_without_snapshot_keeps_stamps_and_bodies(self):
        """A finalize run that was not preceded by --snapshot has no baseline,
        so it must not guess: no page is stamped, and the warning says why.
        Without this guard every page's `generated.at` is rewritten with the
        current clock on every bare finalize."""
        page = self.write(
            "kept.md",
            "---\ntype: Playbook\ngenerated: { by: old, at: 2026-01-01T00:00:00Z }\n---\n"
            "\n# Kept\n\nBody.\n")
        before = page.read_text(encoding="utf-8")
        r = self.run_cli()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("provenance skipped", r.stdout)
        self.assertEqual(page.read_text(encoding="utf-8"), before)

    def test_bare_finalize_without_snapshot_does_not_stamp_a_fresh_page(self):
        page = self.write("fresh.md", "# Fresh\n\nBody.\n")
        r = self.run_cli()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("generated:", page.read_text(encoding="utf-8"))

    def test_snapshot_then_finalize_stamps_only_the_page_that_changed(self):
        # Baseline first, then the pages appear: that is the real order
        # (Step 2 snapshot, Phase 2 workers, Step 3b finalize).
        self.assertEqual(self.run_cli("--snapshot").returncode, 0)
        changed = self.write("a.md", "# A\n\nOne.\n")
        kept = self.write("b.md", "# B\n\nTwo.\n")
        self.assertEqual(self.run_cli().returncode, 0)
        kept_before = kept.read_text(encoding="utf-8")
        self.assertIn("generated: { by:", kept_before)
        self.assertEqual(self.run_cli("--snapshot").returncode, 0)
        changed.write_text("# A\n\nOne, edited.\n", encoding="utf-8")
        self.assertEqual(self.run_cli().returncode, 0)
        self.assertEqual(kept.read_text(encoding="utf-8"), kept_before)
        self.assertIn("One, edited.", changed.read_text(encoding="utf-8"))

    def test_hand_edit_before_a_bare_finalize_is_stamped(self):
        # 滚动基线让"改完直接收尾、忘了先快照"也能正确盖戳。
        page = self.write("a.md", "# A\n\nOne.\n")
        self.full_run()
        self.write("a.md", "# A\n\nTwo.\n")
        r = self.run_cli()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("provenance 1", r.stdout)
        self.assertIn("generated: { by:", page.read_text(encoding="utf-8"))

    def test_snapshot_after_the_edit_keeps_the_rolling_baseline(self):
        # 快照不覆盖既有基线：它抹不掉"上次运行之后"的改动。
        self.write("a.md", "# A\n\nOne.\n")
        self.full_run()
        self.write("a.md", "# A\n\nTwo.\n")
        snap = self.run_cli("--snapshot")
        self.assertEqual(snap.returncode, 0, snap.stderr)
        self.assertIn("baseline kept", snap.stdout)
        self.assertIn("provenance 1", self.run_cli().stdout)

    def test_second_bare_finalize_is_a_no_op(self):
        self.write("a.md", "# A\n\nOne.\n")
        self.full_run()
        after_one = self.snapshot()
        r = self.run_cli()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("provenance 0", r.stdout)
        self.assertEqual(self.snapshot(), after_one)

    def test_exit_zero_on_missing_directory(self):
        script = pathlib.Path(__file__).parent / "openwiki-finalize.py"
        r = subprocess.run(
            [sys.executable, str(script), str(self.tmp / "does-not-exist")],
            capture_output=True, text=True,
        )
        self.assertEqual(r.returncode, 0)

    def test_exit_zero_on_unreadable_content(self):
        self.write("ok.md", "# OK\n\nFine.\n")
        p = self.write("bad.md", "# Bad\n")
        p.write_bytes(b"\xff\xfe not utf-8 \xff")
        r = self.run_cli("--snapshot")
        self.assertEqual(r.returncode, 0)
        r = self.run_cli()
        self.assertEqual(r.returncode, 0)

    def test_whitespace_actor_falls_back_to_default(self):
        """An empty/whitespace --actor (possibly newline-bearing) must not be
        interpolated into front matter; it falls back to openwiki-cc."""
        script = pathlib.Path(__file__).parent / "openwiki-finalize.py"
        # Stamping needs a baseline, and the baseline is taken before the page
        # is written (Step 2 precedes the workers), so the page must appear
        # after the snapshot to be seen as changed.
        self.assertEqual(self.run_cli("--snapshot").returncode, 0)
        p = self.write("a.md", "# A\n\nB.\n")
        r = subprocess.run(
            [sys.executable, str(script), "--actor", " \n ",
             str(self.wiki)],
            capture_output=True, text=True, timeout=10,
        )
        self.assertEqual(r.returncode, 0, r.stderr)
        out = p.read_text(encoding="utf-8")
        self.assertIn("generated: { by: openwiki-cc, at:", out)

    def test_exit_zero_and_siblings_finalized_with_readonly_file(self):
        """FIX 3: one unwritable file must cost only that file, not the run.
        A read-only file that needs a change is skipped (with a message),
        but every other file still gets finalized."""
        good = self.write("quickstart.md", "# Quickstart\n\nBody.\n")
        readonly = self.write("locked.md", "# Locked\n\nBody.\n")
        readonly.chmod(stat.S_IREAD)
        try:
            # Migration now happens in --snapshot mode; default mode only
            # stamps/indexes/links. Run the full sequence.
            snap = self.run_cli("--snapshot")
            self.assertEqual(snap.returncode, 0, snap.stderr)
            r = self.run_cli()

            self.assertEqual(r.returncode, 0)
            with open(good, encoding="utf-8", newline="") as f:
                out = f.read()
            self.assertTrue(
                out.startswith("---\n"),
                "sibling file must still be finalized: %r" % out,
            )
            with open(readonly, encoding="utf-8", newline="") as f:
                locked_out = f.read()
            self.assertFalse(
                locked_out.startswith("---\n"),
                "read-only file must be skipped, not silently succeed",
            )
        finally:
            # Restore write permission so tearDown's rmtree can clean up.
            readonly.chmod(stat.S_IREAD | stat.S_IWRITE)

    def test_parenthesized_filename_is_a_true_no_op_second_run(self):
        """FIX 5: a filename with parens/spaces must not cause the
        indexes/links dance to repeat forever -- the second run must be a
        true no-op, and no broken-link marker may appear."""
        self.write("foo(1).md", "# Foo One\n\nBody.\n")
        self.write("has space.md", "# Has Space\n\nBody.\n")

        self.full_run()
        after_one = self.snapshot()
        self.assertNotIn("openwiki: broken internal link",
                          after_one.get("index.md", ""))

        snap = self.run_cli("--snapshot")
        self.assertEqual(snap.returncode, 0, snap.stderr)
        second = self.run_cli()
        self.assertEqual(second.returncode, 0, second.stderr)
        after_two = self.snapshot()

        self.assertEqual(after_one, after_two)
        self.assertIn("indexes 0, links 0, provenance 0", second.stdout)

    def test_symlinked_directory_converges_and_does_not_escape_wiki(self):
        """FIX 6 regression: a symlinked directory must be invisible to the
        index machinery end to end -- not just skipped when generating its
        own index. render_index must not list it as an entry either, or the
        parent index.md forever references a linkdir/index.md that never
        exists, pass_links forever re-flags it broken, and the wiki never
        reaches a no-op."""
        outside = self.tmp / "outside"
        outside.mkdir()
        (outside / "page.md").write_text("# Page\n\nBody.\n", encoding="utf-8")
        link = self.wiki / "linkdir"
        try:
            link.symlink_to(outside, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("symlinks not supported on this platform/filesystem")

        self.write("quickstart.md", "# Quickstart\n\nStart here.\n")

        self.full_run()
        after_one = self.snapshot()

        self.assertFalse((outside / "index.md").exists(),
                          "must never write outside openwiki/")
        self.assertFalse((self.wiki / "linkdir" / "index.md").exists())
        self.assertNotIn("linkdir", after_one.get("index.md", ""),
                          "a symlinked directory must not be listed as an index entry")

        snap = self.run_cli("--snapshot")
        self.assertEqual(snap.returncode, 0, snap.stderr)
        second = self.run_cli()
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertIn("indexes 0, links 0, provenance 0", second.stdout)
        after_two = self.snapshot()
        self.assertEqual(after_one, after_two, "second run must be byte-identical")

        snap = self.run_cli("--snapshot")
        self.assertEqual(snap.returncode, 0, snap.stderr)
        third = self.run_cli()
        self.assertEqual(third.returncode, 0, third.stderr)
        self.assertIn("indexes 0, links 0, provenance 0", third.stdout)
        self.assertEqual(self.snapshot(), after_two, "third run must be byte-identical")

    def test_symlink_loop_does_not_hang_and_still_converges(self):
        """A symlinked directory that loops back on itself must not be
        walked into at all (see _iter_dirs), so it can never cause a hang,
        and the rest of the wiki still reaches a true no-op."""
        loop = self.wiki / "loop"
        try:
            loop.symlink_to(self.wiki, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("symlinks not supported on this platform/filesystem")

        self.write("quickstart.md", "# Quickstart\n\nStart here.\n")

        self.full_run()
        after_one = self.snapshot()
        self.assertNotIn("loop", after_one.get("index.md", ""))

        snap = self.run_cli("--snapshot")
        self.assertEqual(snap.returncode, 0, snap.stderr)
        second = self.run_cli()
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertIn("indexes 0, links 0, provenance 0", second.stdout)
        self.assertEqual(self.snapshot(), after_one, "second run must be byte-identical")

    def test_symlinked_file_is_skipped(self):
        """A symlinked *file* is an escape vector too: the link lives inside
        openwiki/ but its target can be any file on disk, so stamping or
        backfilling through it would write outside the wiki. Every pass must
        treat it as invisible, exactly like a symlinked directory."""
        real = self.tmp / "real.md"
        real.write_text("# Real\n\nBody.\n", encoding="utf-8")
        link = self.wiki / "linked.md"
        try:
            link.symlink_to(real)
        except (OSError, NotImplementedError):
            self.skipTest("symlinks not supported on this platform/filesystem")

        self.full_run()
        self.assertEqual(real.read_text(encoding="utf-8"), "# Real\n\nBody.\n")
        # No real page remains, so there is no index to link the link from.
        self.assertFalse((self.wiki / "index.md").exists())


class TestPunctuatedAnchors(TempWiki):
    def test_anchor_across_dropped_punctuation_is_not_annotated(self):
        """A heading with punctuation between words yields a doubled hyphen.

        GitHub drops the punctuation but hyphenates both surrounding spaces,
        so "## Install - any agent" is reachable as "#install--any-agent".
        Collapsing the run produced a false positive that annotated correct
        links in this repository's own docs.
        """
        self.write("b.md", "# B\n\n## Install \u2014 any agent, one command\n\nBody.\n")
        both = self.write("both.md", "# Both\n\n[x](b.md#install--any-agent-one-command)\n")
        collapsed = self.write("collapsed.md", "# C\n\n[x](b.md#install-any-agent-one-command)\n")
        finalize.pass_links(self.wiki)
        self.assertNotIn(MARKER, both.read_text(encoding="utf-8"))
        self.assertNotIn(MARKER, collapsed.read_text(encoding="utf-8"))

    def test_a_genuinely_missing_anchor_is_still_annotated(self):
        self.write("b.md", "# B\n\n## Install \u2014 any agent\n\nBody.\n")
        bad = self.write("bad.md", "# Bad\n\n[x](b.md#install--nope)\n")
        finalize.pass_links(self.wiki)
        self.assertIn(MARKER, bad.read_text(encoding="utf-8"))


class TestOpenwikiignore(TempWiki):
    """The ignore file is a read boundary for the whole run, the structural
    passes included: an ignored path is never migrated, stamped or indexed."""

    def ignore(self, *lines):
        (self.tmp / ".openwikiignore").write_text("\n".join(lines) + "\n", encoding="utf-8")

    def test_ignored_directory_is_never_migrated_or_indexed(self):
        self.ignore("openwiki/vendor/")
        kept = self.write("vendor/raw.md", "# raw\n")
        self.write("real.md", '---\ntype: Playbook\ntitle: R\ndescription: d.\n---\n\nBody.\n')
        finalize.pass_frontmatter(self.wiki)
        self.assertEqual(kept.read_text(encoding="utf-8"), "# raw\n")
        finalize.pass_indexes(self.wiki)
        self.assertFalse((self.wiki / "vendor" / "index.md").exists())
        self.assertNotIn("raw.md", (self.wiki / "index.md").read_text(encoding="utf-8"))

    def test_ignored_glob_excludes_a_page_from_the_state(self):
        self.ignore("*.draft.md")
        self.write("a.draft.md", "# draft\n")
        self.write("b.md", '---\ntype: Playbook\ntitle: B\ndescription: d.\n---\n\nBody.\n')
        finalize.write_state(self.wiki)
        pages = [e["page"] for e in json.loads(
            (self.tmp / ".openwiki-run.json").read_text(encoding="utf-8"))]
        self.assertEqual(pages, ["b.md"])

    def test_comments_and_blank_lines_are_not_patterns(self):
        self.ignore("# vendor is fine", "", "openwiki/skip-me.md")
        self.write("keep.md", '---\ntype: Playbook\ntitle: K\ndescription: d.\n---\n\nBody.\n')
        self.write("skip-me.md", '---\ntype: Playbook\ntitle: S\ndescription: d.\n---\n\nBody.\n')
        finalize.write_state(self.wiki)
        pages = [e["page"] for e in json.loads(
            (self.tmp / ".openwiki-run.json").read_text(encoding="utf-8"))]
        self.assertEqual(pages, ["keep.md"])

    def test_no_ignore_file_leaves_every_page_visible(self):
        self.write("a.md", '---\ntype: Playbook\ntitle: A\ndescription: d.\n---\n\nBody.\n')
        finalize.write_state(self.wiki)
        pages = [e["page"] for e in json.loads(
            (self.tmp / ".openwiki-run.json").read_text(encoding="utf-8"))]
        self.assertEqual(pages, ["a.md"])


class TestSnapshot(TempWiki):
    def state_path(self):
        return self.tmp / ".openwiki-run.json"

    def test_snapshot_records_body_hash_excluding_frontmatter(self):
        import hashlib
        self.write("a.md", '---\ntype: Playbook\ntitle: A\n---\n\n# A\n\nBody here.\n')
        finalize.write_state(self.wiki)
        import json
        entries = json.loads(self.state_path().read_text(encoding="utf-8"))
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["page"], "a.md")
        self.assertEqual(entries[0]["bodyHash"],
                         hashlib.sha256(b"\n# A\n\nBody here.\n").hexdigest())
        self.assertNotIn("generated", entries[0])

    def test_snapshot_records_prior_generated_event(self):
        self.write("a.md", '---\ntype: Playbook\ntitle: A\ngenerated: { by: m, at: 2026-01-01T00:00:00Z }\n---\n\n# A\n\nB.\n')
        finalize.write_state(self.wiki)
        import json
        entries = json.loads(self.state_path().read_text(encoding="utf-8"))
        self.assertEqual(entries[0]["generated"], {"by": "m", "at": "2026-01-01T00:00:00Z"})

    def test_snapshot_migrates_frontmatter_first(self):
        p = self.write("bare.md", "# Bare\n\nProse.\n")
        finalize.write_state(self.wiki)
        self.assertTrue(p.read_text(encoding="utf-8").startswith("---\n"))

    def test_snapshot_overwrites_stale_state(self):
        self.state_path().write_text("STALE", encoding="utf-8")
        self.write("a.md", "# A\n\nB.\n")
        finalize.write_state(self.wiki)
        import json
        entries = json.loads(self.state_path().read_text(encoding="utf-8"))
        self.assertEqual(entries[0]["page"], "a.md")

    def test_snapshot_skips_reserved_pages(self):
        self.write("index.md", "# Idx\n")
        self.write("real.md", "# Real\n\nB.\n")
        finalize.write_state(self.wiki)
        import json
        pages = [e["page"] for e in json.loads(self.state_path().read_text(encoding="utf-8"))]
        self.assertEqual(pages, ["real.md"])


class TestProvenancePrimitives(TempWiki):
    def test_set_replaces_existing_event_in_place(self):
        text = '---\ntype: Playbook\ntitle: A\ngenerated: { by: old, at: 2020-01-01T00:00:00Z }\n---\n\n# A\n\nB.\n'
        out = finalize.set_generated_event(text, "m", "2026-09-07T12:00:00Z")
        fields, _ = finalize.split_frontmatter(out)
        self.assertEqual(finalize.parse_fields(fields)["type"], "Playbook")
        self.assertIn("generated: { by: m, at: 2026-09-07T12:00:00Z }", out)
        self.assertNotIn("by: old", out)

    def test_set_appends_when_absent(self):
        text = '---\ntype: Playbook\ntitle: A\n---\n\n# A\n\nB.\n'
        out = finalize.set_generated_event(text, "m", "2026-09-07T12:00:00Z")
        self.assertIn("generated: { by: m, at: 2026-09-07T12:00:00Z }", out)
        self.assertTrue(finalize.split_frontmatter(out)[1].endswith("# A\n\nB.\n"))

    def test_set_without_at_omits_at(self):
        text = '---\ntype: Playbook\n---\n\n# A\n'
        out = finalize.set_generated_event(text, "m", None)
        self.assertIn("generated: { by: m }", out)

    def test_remove_field_drops_legacy_timestamp(self):
        text = '---\ntype: Playbook\ntimestamp: 2024-01-01\ntitle: A\n---\n\n# A\n'
        out = finalize.remove_field(text, "timestamp")
        self.assertNotIn("timestamp", out)
        self.assertIn("title: A", out)

    def test_canonicalize_terminal_endings(self):
        self.assertEqual(finalize.canonicalize_terminal("# A\n\n"), "# A\n")
        self.assertEqual(finalize.canonicalize_terminal("# A"), "# A\n")
        self.assertEqual(finalize.canonicalize_terminal("# A\n\n\n"), "# A\n")
        self.assertEqual(finalize.canonicalize_terminal("# A\r\n\r\n"), "# A\n")

    def test_restore_puts_back_tampered_event(self):
        tampered = '---\ntype: P\ngenerated: { by: impostor, at: 2030-01-01T00:00:00Z }\n---\n\n# A\n'
        out = finalize.restore_generated_event(
            tampered, {"by": "m", "at": "2026-09-07T12:00:00Z"})
        self.assertIn("generated: { by: m, at: 2026-09-07T12:00:00Z }", out)

    def test_restore_removes_stamp_when_previously_unstamped(self):
        stamped = '---\ntype: P\ngenerated: { by: m, at: 2026-09-07T12:00:00Z }\n---\n\n# A\n'
        out = finalize.restore_generated_event(stamped, None)
        self.assertNotIn("generated", out)
        self.assertIn("type: P", out)

    def test_repair_removes_invalid_generated_but_keeps_translation_marker(self):
        text = ('---\ntype: P\ngenerated: someday-maybe\n'
                'openwiki_translation_pending: true\n---\n\n# A\n')
        out = finalize.repair_frontmatter(text)
        self.assertNotIn("generated:", out)
        self.assertIn("openwiki_translation_pending: true", out)

    def test_repair_removes_empty_optional_scalars(self):
        text = '---\ntype: P\ntitle:\n---\n\n# A\n'
        out = finalize.repair_frontmatter(text)
        self.assertNotIn("title:", out)
        self.assertIn("type: P", out)


class TestProvenancePass(TempWiki):
    def run_snapshot(self):
        finalize.write_state(self.wiki)

    def test_changed_body_is_stamped_and_legacy_timestamp_removed(self):
        self.write("a.md", '---\ntype: Playbook\ntitle: A\ntimestamp: 2024-01-01\n---\n\n# A\n\nOld.\n')
        self.run_snapshot()
        p = self.wiki / "a.md"
        t = p.read_text(encoding="utf-8")
        p.write_text(t.replace("Old.", "New."), encoding="utf-8")
        changed = finalize.pass_provenance(
            self.wiki, "m", "2026-09-07T12:00:00Z", finalize.state_path_for(self.wiki))
        out = p.read_text(encoding="utf-8")
        self.assertIn(changed[0], str(p))
        self.assertIn("generated: { by: m, at: 2026-09-07T12:00:00Z }", out)
        self.assertNotIn("timestamp", out)
        self.assertTrue(out.endswith("\n") and not out.endswith("\n\n"))

    def test_new_page_absent_from_snapshot_is_stamped(self):
        self.write("a.md", "# A\n\nB.\n")
        self.run_snapshot()
        p = self.write("fresh.md", "# Fresh\n\nNew.\n")
        finalize.pass_provenance(
            self.wiki, "m", "2026-09-07T12:00:00Z", finalize.state_path_for(self.wiki))
        self.assertIn("generated: { by: m, at:", p.read_text(encoding="utf-8"))

    def test_frontmatter_only_change_preserves_prior_stamp(self):
        self.write("a.md", '---\ntype: P\ngenerated: { by: m, at: 2026-01-01T00:00:00Z }\n---\n\n# A\n\nB.\n')
        self.run_snapshot()
        p = self.wiki / "a.md"
        t = p.read_text(encoding="utf-8")
        p.write_text(t.replace("type: P", "type: Playbook"), encoding="utf-8")
        finalize.pass_provenance(
            self.wiki, "m", "2026-09-07T12:00:00Z", finalize.state_path_for(self.wiki))
        out = p.read_text(encoding="utf-8")
        self.assertIn("generated: { by: m, at: 2026-01-01T00:00:00Z }", out)
        self.assertIn("type: Playbook", out)

    def test_missing_snapshot_file_stamps_nothing(self):
        """No baseline is not evidence of change. Stamping every page here
        would rewrite each `generated.at` with the current clock, so a bare
        finalize (no preceding --snapshot) would silently lie about when the
        bodies last changed."""
        p = self.write("a.md", "# A\n\nB.\n")
        changed = finalize.pass_provenance(
            self.wiki, "m", "2026-09-07T12:00:00Z", finalize.state_path_for(self.wiki))
        self.assertEqual(changed, [])
        self.assertNotIn("generated:", p.read_text(encoding="utf-8"))

    def test_changed_page_without_any_frontmatter_gets_type_and_stamp(self):
        self.run_snapshot()
        p = self.write("bare.md", "# Bare\n\nProse.\n")
        finalize.pass_provenance(
            self.wiki, "m", "2026-09-07T12:00:00Z", finalize.state_path_for(self.wiki))
        out = p.read_text(encoding="utf-8")
        fields = finalize.parse_fields(finalize.split_frontmatter(out)[0])
        self.assertEqual(fields["type"], "Reference")
        self.assertIn("generated: { by: m, at:", out)
        self.assertEqual(fields["openwiki_generated"], "true")


class TestShippedCopy(unittest.TestCase):
    """Every canonical/shipped pair must stay byte-identical.

    Editing a canonical file without refreshing its shipped twin would make
    installed skills (Codex, opencode) silently run stale logic. Adding a
    fourth pair is a one-line addition to SHIPPED_PAIRS, not a new test.
    """

    SHIPPED_PAIRS = [
        ("scripts/openwiki-finalize.py",
         ".agents/skills/openwiki/scripts/openwiki-finalize.py"),
    ]

    def test_shipped_copies_are_byte_identical_to_their_canonical_source(self):
        repo = pathlib.Path(__file__).parent.parent
        for canonical_rel, shipped_rel in self.SHIPPED_PAIRS:
            with self.subTest(canonical=canonical_rel, shipped=shipped_rel):
                canonical = repo / canonical_rel
                shipped = repo / shipped_rel
                self.assertTrue(canonical.exists(), "missing canonical: %s" % canonical)
                self.assertTrue(shipped.exists(), "missing shipped copy: %s" % shipped)
                self.assertEqual(canonical.read_bytes(), shipped.read_bytes())

    def test_skill_mode_docs_ship_inside_the_skill(self):
        """observe/distill are mode docs, not slash commands: they live inside the
        skill directory so every install layout carries them, with no repo-root
        commands/ twin to drift from."""
        repo = pathlib.Path(__file__).parent.parent
        names = {p.name for p in
                 (repo / ".agents/skills/openwiki/commands").glob("*.md")}
        self.assertEqual(names, {"observe.md", "distill.md"})


DOCS = (".agents/skills/openwiki/SKILL.md",)


def _resolution_snippet(doc):
    """Pull the fenced shell block that resolves the finalizer path."""
    lines = (pathlib.Path(__file__).parent.parent / doc).read_text().splitlines()
    blocks, cur = [], None
    for line in lines:
        if line.startswith("```"):
            if cur is None:
                cur = []
            else:
                blocks.append("\n".join(cur))
                cur = None
            continue
        if cur is not None:
            cur.append(line)
    for b in blocks:
        if "openwiki-finalize.py" in b and "for d in" in b:
            return b
    raise AssertionError("no resolution block found in %s" % doc)


class TestFinalizerResolution(unittest.TestCase):
    """The documented resolution must reject a stale candidate.

    A machine can hold several installs at different versions (a hand-copied
    ~/.agents skill alongside a checkout). Picking by path order alone hands the
    agent a finalizer that rejects --snapshot mid-run, so it degrades silently
    instead of failing. Resolution must probe for the capability it will use.
    """

    CURRENT = '#!/usr/bin/env python3\nprint("usage: [-h] [--snapshot] [--actor ACTOR] [wiki]")\n'
    STALE = '#!/usr/bin/env python3\nprint("usage: [-h] [wiki]")\n'

    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def _plant(self, rel, body):
        path = self.tmp / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body)
        path.chmod(path.stat().st_mode | stat.S_IXUSR)
        return path

    def _resolve(self, doc):
        env = dict(os.environ)
        env["HOME"] = str(self.tmp / "home")
        out = subprocess.run(
            ["sh", "-c", _resolution_snippet(doc)],
            cwd=self.tmp / "repo", env=env,
            capture_output=True, text=True,
        )
        return out.stdout.strip()

    def test_stale_candidate_is_skipped_for_a_current_one(self):
        for doc in DOCS:
            with self.subTest(doc=doc):
                self._plant("home/.agents/skills/openwiki/scripts/openwiki-finalize.py", self.STALE)
                current = self._plant("repo/scripts/openwiki-finalize.py", self.CURRENT)
                self.assertEqual(self._resolve(doc), str(current.relative_to(self.tmp / "repo")))

    def test_resolves_to_nothing_when_every_candidate_is_stale(self):
        for doc in DOCS:
            with self.subTest(doc=doc):
                self._plant("home/.agents/skills/openwiki/scripts/openwiki-finalize.py", self.STALE)
                self._plant("repo/scripts/openwiki-finalize.py", self.STALE)
                self.assertEqual(self._resolve(doc), "")

    def test_repo_source_wins_over_a_global_skill_install(self):
        """A checkout beats a hand-installed global copy."""
        for doc in DOCS:
            with self.subTest(doc=doc):
                self._plant("home/.agents/skills/openwiki/scripts/openwiki-finalize.py", self.CURRENT)
                self._plant("repo/scripts/openwiki-finalize.py", self.CURRENT)
                env = dict(os.environ)
                env["HOME"] = str(self.tmp / "home")
                out = subprocess.run(
                    ["sh", "-c", _resolution_snippet(doc)],
                    cwd=self.tmp / "repo", env=env, capture_output=True, text=True,
                )
                self.assertEqual(out.stdout.strip(), "scripts/openwiki-finalize.py")

    def test_resolution_does_not_depend_on_ls_operand_ordering(self):
        """`ls` sorts operands; the eza alias many users install does not."""
        for doc in DOCS:
            with self.subTest(doc=doc):
                self.assertNotIn("ls ", _resolution_snippet(doc))


class TestDocClaims(unittest.TestCase):
    def test_allowlist_does_not_grant_ls_for_the_lookup(self):
        """The lookup probes with `python3 --help`; Bash(ls:*) would cover nothing."""
        text = (pathlib.Path(__file__).parent.parent /
                ".agents/skills/openwiki/SKILL.md").read_text()
        self.assertNotIn('"Bash(ls:*)"', text)

    def test_no_claim_that_every_installed_copy_is_identical(self):
        """CI compares two in-repo paths at one commit, not installs on a machine."""
        for doc in DOCS:
            with self.subTest(doc=doc):
                text = (pathlib.Path(__file__).parent.parent / doc).read_text()
                self.assertNotIn("Every copy is byte-identical", text)

    def test_planner_is_told_never_to_plan_the_experience_subtree(self):
        """A planned experience page gets rewritten by a Phase 2 worker, which
        has no traces to read and replaces observations with code docs."""
        for doc in DOCS:
            with self.subTest(doc=doc):
                text = (pathlib.Path(__file__).parent.parent / doc).read_text()
                phrase = ("绝不要把其下的页放进计划" if doc.endswith("SKILL.md")
                          else "never include a page under it in the plan")
                self.assertIn(phrase, text)


class ClaimsWiki(TempWiki):
    """Shared fixture for the claims gate: a repo root with a source tree and
    a sqlite claim ledger (.openwiki-claims.db) beside the wiki."""

    PAGE = '---\ntype: Reference\n---\n\n# A\n\nBody.\n'

    def source(self, rel, text):
        p = self.tmp / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
        return p

    def ledger(self, page_id, claims):
        """Seed rows directly so a fixture can pick any status or shape."""
        path = finalize.claims_db_path(self.wiki)
        db = sqlite3.connect(path)
        try:
            for statement in finalize._CLAIMS_SCHEMA:
                db.execute(statement)
            for c in claims:
                db.execute(
                    "INSERT OR REPLACE INTO claims "
                    "(page_id, id, statement, evidence, status) VALUES (?, ?, ?, ?, ?)",
                    (page_id, c["id"], c.get("statement", ""),
                     json.dumps(c.get("evidence", [])), c.get("status", "current")))
            db.commit()
        finally:
            db.close()
        return path

    def claim(self, cid="c1", evidence=None, status="current", **extra):
        record = {
            "id": cid,
            "statement": "A thing that does stuff.",
            "evidence": ["repo://src/a.py#L1-L2"] if evidence is None else evidence,
            "status": status,
        }
        record.update(extra)
        return record

    def statuses(self, page_id="a"):
        return [r[3] for r in self.rows(page_id)]

    def rows(self, page_id="a"):
        db = sqlite3.connect(finalize.claims_db_path(self.wiki))
        try:
            return db.execute(
                "SELECT id, statement, evidence, status FROM claims "
                "WHERE page_id = ? ORDER BY id", (page_id,)).fetchall()
        finally:
            db.close()

    def source_hashes(self):
        db = sqlite3.connect(finalize.claims_db_path(self.wiki))
        try:
            return dict(db.execute("SELECT path, sha FROM source_hashes"))
        finally:
            db.close()

    def snapshot(self):
        """The --snapshot window: page state plus the evidence sha baseline."""
        finalize.write_state(self.wiki)
        finalize.refresh_source_hashes(self.wiki)

    def run_pass(self):
        return finalize.pass_claims(self.wiki)


class TestClaims(ClaimsWiki):
    def test_unreadable_ledger_is_reported_not_silently_counted_as_zero(self):
        """A ledger file that cannot be opened means no claim was checked; the
        run must say so instead of reporting a bare 'claims 0'."""
        p = self.write("a.md", self.PAGE)
        (self.tmp / ".openwiki-claims.db").write_text("not a database", encoding="utf-8")
        self.snapshot()
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.run_pass()
        self.assertIn("claims ledger unreadable", buf.getvalue())
        self.assertIn("# A", p.read_text(encoding="utf-8"))

    def test_missing_evidence_file_marks_stale_and_annotates_the_page(self):
        p = self.write("a.md", self.PAGE)
        self.ledger("a", [self.claim(evidence=["repo://src/gone.py#L1-L2"])])
        self.snapshot()
        self.run_pass()
        out = p.read_text(encoding="utf-8")
        self.assertIn(
            "<!-- openwiki: stale claim c1: evidence file not found: src/gone.py -->", out)
        self.assertIn("# A", out)                      # prose preserved
        self.assertTrue(out.rstrip().endswith("-->"))  # marker at the body end
        self.assertEqual(self.statuses(), ["stale"])

    def test_line_range_out_of_bounds_marks_stale(self):
        self.source("src/a.py", "one\ntwo\n")
        p = self.write("a.md", self.PAGE)
        self.ledger("a", [self.claim(evidence=["repo://src/a.py#L10-L20"])])
        self.snapshot()
        self.run_pass()
        out = p.read_text(encoding="utf-8")
        self.assertIn("evidence line range out of bounds: src/a.py#L10-L20", out)
        self.assertIn("(file has 2 lines)", out)
        self.assertEqual(self.statuses(), ["stale"])

    def test_source_changed_after_snapshot_marks_stale(self):
        self.source("src/a.py", "one\ntwo\n")
        p = self.write("a.md", self.PAGE)
        self.ledger("a", [self.claim()])
        self.snapshot()
        self.source("src/a.py", "one\ntwo\nthree\n")  # range still valid, sha differs
        self.run_pass()
        self.assertIn("evidence source changed: src/a.py", p.read_text(encoding="utf-8"))
        self.assertEqual(self.statuses(), ["stale"])

    def test_verified_evidence_leaves_page_and_ledger_byte_identical(self):
        self.source("src/a.py", "one\ntwo\n")
        p = self.write("a.md", self.PAGE)
        ledger = self.ledger("a", [self.claim()])
        self.snapshot()
        before_page, before_ledger = p.read_bytes(), ledger.read_bytes()
        self.assertEqual(self.run_pass(), [])
        self.assertEqual(p.read_bytes(), before_page)
        self.assertEqual(ledger.read_bytes(), before_ledger)
        self.assertEqual(self.statuses(), ["current"])

    def test_stale_claim_restores_to_current_and_removes_the_marker(self):
        self.source("src/a.py", "one\ntwo\n")
        p = self.write("a.md", self.PAGE)
        self.ledger("a", [self.claim()])
        self.snapshot()
        self.source("src/a.py", "drifted\n")
        self.run_pass()
        self.assertIn("openwiki: stale claim c1", p.read_text(encoding="utf-8"))

        self.source("src/a.py", "one\ntwo\n")
        self.snapshot()
        self.run_pass()
        self.assertEqual(p.read_text(encoding="utf-8"), self.PAGE)  # exact round trip
        self.assertEqual(self.statuses(), ["current"])

    def test_second_run_does_not_duplicate_the_marker(self):
        p = self.write("a.md", self.PAGE)
        ledger = self.ledger("a", [self.claim(evidence=["repo://src/gone.py"])])
        self.snapshot()
        self.run_pass()
        first_page, first_ledger = p.read_bytes(), ledger.read_bytes()
        self.assertEqual(first_page.count(b"openwiki: stale claim c1"), 1)
        self.run_pass()
        self.assertEqual(p.read_bytes(), first_page)
        self.assertEqual(ledger.read_bytes(), first_ledger)

    def test_two_claims_get_one_marker_each(self):
        p = self.write("a.md", self.PAGE)
        self.ledger("a", [
            self.claim("c1", evidence=["repo://src/gone.py"]),
            self.claim("c2", evidence=["repo://src/also-gone.py"]),
        ])
        self.snapshot()
        self.run_pass()
        out = p.read_text(encoding="utf-8")
        self.assertEqual(out.count("openwiki: stale claim"), 2)
        self.assertIn("stale claim c1:", out)
        self.assertIn("stale claim c2:", out)
        self.assertEqual(self.statuses(), ["stale", "stale"])

    def test_no_ledger_database_skips_the_gate_entirely(self):
        p = self.write("a.md", self.PAGE)
        finalize.write_state(self.wiki)
        state = finalize.state_path_for(self.wiki)
        before_page, before_state = p.read_bytes(), state.read_bytes()
        self.assertEqual(self.run_pass(), [])
        self.assertEqual(p.read_bytes(), before_page)
        self.assertEqual(state.read_bytes(), before_state)
        self.assertNotIn("sourceHashes", before_state.decode("utf-8"))
        self.assertFalse(finalize.claims_db_path(self.wiki).exists())

    def test_snapshot_records_source_hashes_in_the_ledger(self):
        self.source("src/a.py", "one\ntwo\n")
        self.write("a.md", self.PAGE)
        self.ledger("a", [self.claim()])
        self.snapshot()
        entries = json.loads(
            finalize.state_path_for(self.wiki).read_text(encoding="utf-8"))
        self.assertEqual([e["page"] for e in entries], ["a.md"])
        self.assertNotIn("sourceHashes", json.dumps(entries))
        self.assertEqual(self.source_hashes(),
                         {"src/a.py": hashlib.sha256(b"one\ntwo\n").hexdigest()})

    def test_snapshot_only_hashes_cited_sources(self):
        self.source("src/a.py", "one\ntwo\n")
        self.source("src/uncited.py", "ignored\n")
        self.write("a.md", self.PAGE)
        self.ledger("a", [self.claim()])
        self.snapshot()
        self.assertEqual(list(self.source_hashes()), ["src/a.py"])

    def test_nested_page_uses_the_double_underscore_ledger_name(self):
        p = self.write("arch/overview.md", self.PAGE)
        self.ledger("arch/overview", [self.claim(evidence=["repo://src/gone.py"])])
        self.snapshot()
        self.run_pass()
        self.assertIn("openwiki: stale claim c1", p.read_text(encoding="utf-8"))
        self.assertEqual(self.statuses("arch/overview"), ["stale"])

    def test_non_repo_evidence_is_left_unchecked(self):
        self.source("src/a.py", "one\ntwo\n")
        p = self.write("a.md", self.PAGE)
        self.ledger("a", [self.claim(evidence=[
            "https://example.com/spec", "repo://src/a.py#L1-L2"])])
        self.snapshot()
        self.assertEqual(self.run_pass(), [])
        self.assertNotIn("openwiki: stale claim", p.read_text(encoding="utf-8"))

    def test_evidence_escaping_the_repository_is_stale(self):
        p = self.write("a.md", self.PAGE)
        self.ledger("a", [self.claim(evidence=["repo://../secret.py#L1-L2"])])
        self.snapshot()
        self.run_pass()
        self.assertIn("evidence escapes repository: ../secret.py",
                      p.read_text(encoding="utf-8"))
        self.assertEqual(self.statuses(), ["stale"])

    def test_stale_without_a_baseline_is_not_restored(self):
        """finalize consumes the state file, so a repeat run has no sha
        baseline. It must not 'confirm' a claim it cannot verify."""
        self.source("src/a.py", "one\ntwo\n")
        marker = "<!-- openwiki: stale claim c1: evidence source changed: src/a.py -->\n"
        p = self.write("a.md", self.PAGE + marker)
        self.ledger("a", [self.claim(status="stale")])
        before = p.read_bytes()
        self.run_pass()  # no snapshot: nothing to compare against
        self.assertEqual(p.read_bytes(), before)
        self.assertEqual(self.statuses(), ["stale"])

    def test_reserved_pages_are_not_claim_reconciled(self):
        p = self.write("index.md", "# Index\n")
        self.ledger("index", [self.claim(evidence=["repo://src/gone.py"])])
        self.snapshot()
        self.run_pass()
        self.assertNotIn("openwiki: stale claim", p.read_text(encoding="utf-8"))

    def test_malformed_ledgers_never_break_the_pass(self):
        """Rule 1: a hand-authored ledger with the wrong shape costs that
        claim its check, not the whole finalize run."""
        p = self.write("a.md", self.PAGE)
        db_path = finalize.claims_db_path(self.wiki)
        db_path.write_bytes(b"this is not a sqlite database at all")
        self.snapshot()
        self.assertEqual(self.run_pass(), [])
        self.assertEqual(p.read_text(encoding="utf-8"), self.PAGE)
        db_path.unlink()
        self.ledger("a", [
            self.claim("c1", evidence="{not json"),
            self.claim("c2", evidence=7),
        ])
        self.assertEqual(self.run_pass(), [])
        self.assertEqual(p.read_text(encoding="utf-8"), self.PAGE)

    def test_crlf_page_keeps_crlf_and_converges(self):
        self.source("src/a.py", "one\ntwo\n")
        original = "---\r\ntype: Reference\r\n---\r\n\r\n# A\r\n\r\nBody.\r\n"
        p = self.write("a.md", original)
        self.ledger("a", [self.claim()])
        self.snapshot()
        self.source("src/a.py", "drifted\r\n")
        self.run_pass()
        with open(p, encoding="utf-8", newline="") as f:
            first = f.read()
        self.assertIn("openwiki: stale claim c1", first)
        self.assertNotIn("\n", first.replace("\r\n", ""))  # no bare LF snuck in
        self.run_pass()
        with open(p, encoding="utf-8", newline="") as f:
            self.assertEqual(f.read(), first)


class TestClaimsSubmit(ClaimsWiki):
    def test_id_less_claims_get_sequential_ids(self):
        summary = finalize.claims_submit(self.wiki, "a", {"claims": [
            {"statement": "one", "evidence": ["repo://src/a.py"]},
            {"statement": "two", "evidence": []},
        ]})
        self.assertEqual(summary["added"], 2)
        self.assertEqual(summary["created"], ["c1", "c2"])
        self.assertEqual([r[0] for r in self.rows()], ["c1", "c2"])
        again = finalize.claims_submit(self.wiki, "a", {"claims": [
            {"statement": "three", "evidence": []}]})
        self.assertEqual(again["created"], ["c3"])

    def test_revision_overwrites_only_the_named_claim(self):
        self.ledger("a", [
            self.claim("c1", evidence=["repo://src/gone.py"]),
            self.claim("c2", evidence=["repo://src/keep.py"], status="stale"),
        ])
        summary = finalize.claims_submit(self.wiki, "a", {"claims": [
            {"id": "c1", "statement": "revised", "evidence": ["repo://src/a.py"]}]})
        self.assertEqual(summary["revised"], 1)
        self.assertEqual(summary["added"], 0)
        rows = {r[0]: r for r in self.rows()}
        self.assertEqual(rows["c1"][1], "revised")
        self.assertEqual(rows["c1"][3], "current")
        self.assertEqual(rows["c2"][1], "A thing that does stuff.")
        self.assertEqual(rows["c2"][3], "stale")  # unnamed row untouched

    def test_confirmed_flips_stale_to_current_and_retracted_deletes(self):
        self.ledger("a", [
            self.claim("c1", status="stale"),
            self.claim("c2", status="stale"),
            self.claim("c3"),
        ])
        summary = finalize.claims_submit(self.wiki, "a", {
            "confirmedClaimIds": ["c1"], "retractedClaimIds": ["c2"]})
        self.assertEqual(summary["confirmed"], 1)
        self.assertEqual(summary["retracted"], 1)
        rows = {r[0]: r[3] for r in self.rows()}
        self.assertEqual(rows, {"c1": "current", "c3": "current"})

    def test_missing_wiki_dir_is_an_error_not_a_stray_ledger(self):
        """Wrong cwd is the common mistake: sqlite would happily create an
        empty ledger under $HOME while the real one stays untouched."""
        stray = self.tmp / "nope" / "openwiki"
        with self.assertRaises(ValueError) as ctx:
            finalize.claims_submit(stray, "a", {"claims": [
                {"statement": "s", "evidence": []}]})
        self.assertIn("no such wiki directory", str(ctx.exception))
        self.assertFalse((self.tmp / "nope").exists())

    def test_submit_creates_the_ledger_but_pass_never_does(self):
        self.assertFalse(finalize.claims_db_path(self.wiki).exists())
        self.assertEqual(self.run_pass(), [])
        self.assertFalse(finalize.claims_db_path(self.wiki).exists())
        finalize.claims_submit(self.wiki, "a", {"claims": [
            {"statement": "s", "evidence": []}]})
        self.assertTrue(finalize.claims_db_path(self.wiki).exists())

    def test_cli_summary_and_created_ids(self):
        payload = self.tmp / "payload.json"
        payload.write_text(json.dumps({"claims": [
            {"statement": "s", "evidence": ["repo://src/a.py"]}]}), encoding="utf-8")
        script = pathlib.Path(__file__).parent / "openwiki-finalize.py"
        result = subprocess.run(
            [sys.executable, str(script), "claims-submit", "a", str(payload),
             "--wiki", str(self.wiki)],
            capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("claims-submit a: 1 new, 0 revised, 0 confirmed, 0 retracted",
                      result.stdout)
        self.assertIn("+ c1", result.stdout)


    def test_marker_left_by_an_out_of_band_reconciliation_is_dropped(self):
        # claims-submit 先把 claim 改回 current，页上标记就得由 gate 清掉。
        src = self.source("src/a.py", "one\n")
        self.ledger("a", [self.claim(evidence=["repo://src/a.py#L1-L1"])])
        page = self.write("a.md", self.PAGE)
        self.snapshot()  # 记录源哈希
        src.write_text("one\ntwo\n", encoding="utf-8")
        self.run_pass()  # 标 stale
        self.assertIn("stale claim c1", page.read_text(encoding="utf-8"))
        finalize.claims_submit(self.wiki, "a", {"claims": [
            self.claim(evidence=["repo://src/a.py#L1-L2"])]})
        self.run_pass()
        self.assertNotIn("stale claim c1", page.read_text(encoding="utf-8"))

    def test_cli_rejects_a_bare_path_evidence(self):
        # 裸路径写进账本后，收尾的 gate 只当"不是它能检查的证据"放过，
        # worker 的错就再没人发现。所以提交时就拒。
        payload = self.tmp / "payload.json"
        payload.write_text(json.dumps({"claims": [
            {"statement": "s", "evidence": ["src/a.py"]}]}), encoding="utf-8")
        script = pathlib.Path(__file__).parent / "openwiki-finalize.py"
        result = subprocess.run(
            [sys.executable, str(script), "claims-submit", "a", str(payload),
             "--wiki", str(self.wiki)],
            capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 1)
        self.assertIn("repo://", result.stdout)
        self.assertFalse(finalize.claims_db_path(self.wiki).exists(),
                         "bad payload must not create the ledger")


class TestIssues(ClaimsWiki):
    def _issues(self):
        import contextlib
        import io
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = finalize.print_issues(self.wiki)
        return code, buf.getvalue()

    def test_no_ledger_prints_none(self):
        code, out = self._issues()
        self.assertEqual(code, 0)
        self.assertEqual(out.strip(), "- (none)")

    def test_stale_rows_print_in_the_planner_format(self):
        self.ledger("a", [
            self.claim("c1", evidence=["repo://src/a.py#L1-L2"], status="stale"),
            self.claim("c2"),
        ])
        code, out = self._issues()
        self.assertEqual(code, 0)
        self.assertEqual(out.strip(),
                         "- a: c1 (stale) -> repo://src/a.py#L1-L2")


class TestInitBaseline(unittest.TestCase):
    """init 的第一步跑在 wiki 目录还不存在的时候。基线必须是"什么都没有"，
    否则收尾没有状态可比，worker 写出的每一页都拿不到 generated 戳。"""

    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp())
        self.wiki = self.tmp / "openwiki"   # 故意不建

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def run_cli(self, *extra):
        script = pathlib.Path(__file__).parent / "openwiki-finalize.py"
        return subprocess.run(
            [sys.executable, str(script)] + list(extra) + [str(self.wiki)],
            capture_output=True, text=True, timeout=10,
        )

    def test_snapshot_before_the_wiki_exists_gives_init_a_baseline(self):
        snap = self.run_cli("--snapshot")
        self.assertEqual(snap.returncode, 0, snap.stderr)
        self.assertIn("empty baseline", snap.stdout)
        self.assertFalse(self.wiki.exists(), "snapshot must not create the wiki")
        self.assertTrue((self.tmp / ".openwiki-run.json").exists())

        self.wiki.mkdir()
        (self.wiki / "quickstart.md").write_text("# Quickstart\n\nBody.\n",
                                                 encoding="utf-8")
        fin = self.run_cli()
        self.assertEqual(fin.returncode, 0, fin.stderr)
        self.assertIn("provenance 1", fin.stdout)
        self.assertIn("generated:", (self.wiki / "quickstart.md").read_text(encoding="utf-8"))


class TestMermaidLint(TempWiki):
    def page(self, diagram, lang="mermaid", fence="```"):
        return self.write("a.md",
                          "---\ntype: Reference\n---\n\n# A\n\n"
                          "%s%s\n%s\n%s\n" % (fence, lang, diagram, fence))

    def test_valid_flowchart_is_untouched(self):
        p = self.page("flowchart TD\n  A[Start] --> B{Ready?}\n  B -->|yes| C[Go]")
        before = p.read_bytes()
        self.assertEqual(finalize.pass_mermaid(self.wiki), [])
        self.assertEqual(p.read_bytes(), before)

    def test_bare_node_declaration_and_styling_are_not_edges(self):
        p = self.page("flowchart TD\n  A[Start]\n  B((Circle))\n"
                      "  style A fill:#f9f\n  subgraph one\n  C --> D\n  end")
        self.assertEqual(finalize.pass_mermaid(self.wiki), [])
        self.assertIn("```mermaid", p.read_text(encoding="utf-8"))

    def test_every_mermaid_edge_shape_is_accepted(self):
        for edge in ("-->", "---", "-.->", "==>", "===", "--x", "--o",
                     "<-->", "-.-"):
            p = self.page("flowchart TD\n  A %s B" % edge)
            self.assertEqual(finalize.pass_mermaid(self.wiki), [],
                             "edge %r was degraded" % edge)
            self.assertIn("```mermaid", p.read_text(encoding="utf-8"))

    def test_dangling_edge_is_degraded(self):
        p = self.page("flowchart TD\n  A[Start] -->\n  B[End]")
        self.assertEqual(finalize.pass_mermaid(self.wiki), [str(p)])
        out = p.read_text(encoding="utf-8")
        self.assertIn("```text", out)
        self.assertIn("dangling edge", out)

    def test_labelled_dotted_edge_is_accepted(self):
        p = self.page("flowchart TD\n  A -. retry .-> B")
        self.assertEqual(finalize.pass_mermaid(self.wiki), [])
        self.assertIn("```mermaid", p.read_text(encoding="utf-8"))

    def test_edgeless_statement_still_degrades_after_widening(self):
        p = self.page("flowchart TD\n  A -- B")
        finalize.pass_mermaid(self.wiki)
        self.assertIn("```text", p.read_text(encoding="utf-8"))

    def test_quoted_brackets_are_ignored(self):
        p = self.page('flowchart TD\n  A["label (with parens) [and brackets]"] --> B')
        self.assertEqual(finalize.pass_mermaid(self.wiki), [])
        self.assertIn("```mermaid", p.read_text(encoding="utf-8"))

    def test_unknown_diagram_type_degrades_to_text(self):
        p = self.page("flowchartt TD\n  A --> B")
        finalize.pass_mermaid(self.wiki)
        out = p.read_text(encoding="utf-8")
        self.assertIn("```text\nflowchartt TD", out)
        self.assertNotIn("```mermaid", out)
        self.assertIn("<!-- openwiki: mermaid parse failed: unknown diagram type: flowchartt -->",
                      out)
        self.assertIn("A --> B", out)  # content preserved

    def test_unbalanced_bracket_degrades(self):
        p = self.page("flowchart TD\n  A[Start --> B")
        finalize.pass_mermaid(self.wiki)
        out = p.read_text(encoding="utf-8")
        self.assertIn("```text", out)
        self.assertIn("unbalanced brackets at diagram line 2", out)

    def test_sequence_message_without_an_arrow_degrades(self):
        p = self.page("sequenceDiagram\n  participant A\n  A B: hello")
        finalize.pass_mermaid(self.wiki)
        out = p.read_text(encoding="utf-8")
        self.assertIn("```text", out)
        self.assertIn("sequence message without an arrow at diagram line 3", out)

    def test_sequence_arrows_and_keywords_pass(self):
        p = self.page("sequenceDiagram\n  participant A\n  A->>B: hi\n"
                      "  B-->>A: yo\n  Note over A: don't panic\n  loop retry\n"
                      "  A->B: again\n  end")
        self.assertEqual(finalize.pass_mermaid(self.wiki), [])
        self.assertIn("```mermaid", p.read_text(encoding="utf-8"))

    def test_flowchart_statement_without_an_edge_degrades(self):
        p = self.page("flowchart TD\n  A -- B")
        finalize.pass_mermaid(self.wiki)
        out = p.read_text(encoding="utf-8")
        self.assertIn("```text", out)
        self.assertIn("flowchart statement without an edge at diagram line 2", out)

    def test_empty_fence_degrades(self):
        p = self.page("")
        finalize.pass_mermaid(self.wiki)
        self.assertIn("mermaid parse failed: empty diagram", p.read_text(encoding="utf-8"))

    def test_block_braces_and_er_cardinality_are_not_flagged(self):
        p = self.page("classDiagram\n  class Animal {\n    +int age\n  }")
        q = self.write("b.md", "---\ntype: Reference\n---\n\n# B\n\n"
                               "```mermaid\nerDiagram\n  CUSTOMER ||--o{ ORDER : places\n```\n")
        self.assertEqual(finalize.pass_mermaid(self.wiki), [])
        self.assertIn("```mermaid", p.read_text(encoding="utf-8"))
        self.assertIn("```mermaid", q.read_text(encoding="utf-8"))

    def test_degrade_is_idempotent(self):
        p = self.page("flowchart TD\n  A -- B")
        finalize.pass_mermaid(self.wiki)
        first = p.read_bytes()
        self.assertEqual(first.count(b"mermaid parse failed"), 1)
        self.assertEqual(finalize.pass_mermaid(self.wiki), [])
        self.assertEqual(p.read_bytes(), first)

    def test_text_fence_with_marker_is_left_for_the_worker(self):
        marker = "<!-- openwiki: mermaid parse failed: unknown diagram type: nope -->"
        p = self.write("a.md", "---\ntype: Reference\n---\n\n# A\n\n%s\n```text\nnope\n```\n"
                       % marker)
        before = p.read_bytes()
        self.assertEqual(finalize.pass_mermaid(self.wiki), [])
        self.assertEqual(p.read_bytes(), before)

    def test_tilde_fence_degrades_keeping_tildes(self):
        p = self.page("flowchart TD\n  A -- B", fence="~~~")
        finalize.pass_mermaid(self.wiki)
        out = p.read_text(encoding="utf-8")
        self.assertIn("~~~text", out)
        self.assertNotIn("~~~mermaid", out)
        self.assertIn("mermaid parse failed", out)

    def test_mermaid_looking_fence_inside_a_text_fence_is_content(self):
        p = self.write("a.md", "# A\n\n```text\n```mermaid\nflowchart TD\n  A -- B\n```\n")
        before = p.read_bytes()
        self.assertEqual(finalize.pass_mermaid(self.wiki), [])
        self.assertEqual(p.read_bytes(), before)

    def test_only_the_failing_fence_degrades(self):
        p = self.write("a.md", "# A\n\n```mermaid\nflowchart TD\n  A --> B\n```\n\n"
                               "```mermaid\nflowchart TD\n  A -- B\n```\n")
        finalize.pass_mermaid(self.wiki)
        out = p.read_text(encoding="utf-8")
        self.assertEqual(out.count("```mermaid"), 1)
        self.assertEqual(out.count("```text"), 1)
        self.assertEqual(out.count("mermaid parse failed"), 1)

    def test_crlf_page_keeps_crlf_and_converges(self):
        p = self.write("a.md", "---\r\ntype: Reference\r\n---\r\n\r\n# A\r\n\r\n"
                               "```mermaid\r\nflowchart TD\r\n  A -- B\r\n```\r\n")
        finalize.pass_mermaid(self.wiki)
        with open(p, encoding="utf-8", newline="") as f:
            first = f.read()
        self.assertIn("```text", first)
        self.assertNotIn("\n", first.replace("\r\n", ""))
        finalize.pass_mermaid(self.wiki)
        with open(p, encoding="utf-8", newline="") as f:
            self.assertEqual(f.read(), first)


class TestGatesEndToEnd(TempWiki):
    """Both gates run inside the snapshot window, so a second full run must be
    a true no-op -- the same contract every other pass keeps."""

    def run_cli(self, *extra):
        script = pathlib.Path(__file__).parent / "openwiki-finalize.py"
        return subprocess.run(
            [sys.executable, str(script)] + list(extra) + [str(self.wiki)],
            capture_output=True, text=True, timeout=10,
        )

    def snapshot_bytes(self):
        result = {}
        for p in sorted(self.tmp.rglob("*")):
            if p.is_file() and p.suffix in (".md", ".json") and p.name != ".openwiki-run.json":
                result[str(p.relative_to(self.tmp))] = p.read_bytes()
        return result

    def test_claims_and_mermaid_gates_converge_to_a_no_op(self):
        src = self.tmp / "src"
        src.mkdir()
        (src / "a.py").write_text("one\ntwo\n", encoding="utf-8")
        finalize.claims_submit(self.wiki, "a", {"claims": [{
            "id": "c1", "statement": "A thing.",
            "evidence": ["repo://src/a.py#L10-L20"]}]})
        self.write("a.md", "# A\n\n```mermaid\nflowchart TD\n  A -- B\n```\n")

        first = self.run_cli("--snapshot")
        self.assertEqual(first.returncode, 0, first.stderr)
        fin = self.run_cli()
        self.assertEqual(fin.returncode, 0, fin.stderr)
        self.assertIn("claims 2, mermaid 1", fin.stdout)  # page + ledger, one fence
        after_one = self.snapshot_bytes()
        self.assertIn("openwiki: stale claim c1",
                      after_one["openwiki/a.md"].decode("utf-8"))
        self.assertIn("```text", after_one["openwiki/a.md"].decode("utf-8"))

        snap = self.run_cli("--snapshot")
        self.assertEqual(snap.returncode, 0, snap.stderr)
        second = self.run_cli()
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertIn("indexes 0, links 0, provenance 0", second.stdout)
        self.assertIn("claims 0, mermaid 0", second.stdout)
        self.assertEqual(self.snapshot_bytes(), after_one)
        self.assertTrue((self.tmp / ".openwiki-run.json").exists())

    def test_wiki_without_ledgers_or_mermaid_is_unchanged_by_the_gates(self):
        self.write("a.md", "# A\n\nBody.\n")
        self.assertEqual(self.run_cli("--snapshot").returncode, 0)
        first = self.run_cli()
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertIn("claims 0, mermaid 0", first.stdout)
        after_one = self.snapshot_bytes()
        self.assertEqual(self.run_cli("--snapshot").returncode, 0)
        second = self.run_cli()
        self.assertIn("indexes 0, links 0, provenance 0", second.stdout)
        self.assertEqual(self.snapshot_bytes(), after_one)


class TestReviewFixes(TempWiki):
    """Regression tests for the reproduced review findings."""

    def test_sequence_message_free_text_is_not_bracket_balanced(self):
        p = self.write("a.md", "---\ntype: Reference\n---\n\n```mermaid\n"
                       "sequenceDiagram\n  A->>B: call (with parens [and brackets]\n```")
        self.assertEqual(finalize.pass_mermaid(self.wiki), [])
        self.assertIn("```mermaid", p.read_text(encoding="utf-8"))

    def test_sequence_cross_and_async_arrows_pass(self):
        for arrow in ("-x", "--x", "-)", "--)", "->", "-->", "->>", "-->>"):
            self.write("a.md", "---\ntype: Reference\n---\n\n```mermaid\n"
                           "sequenceDiagram\n  A%sB: msg\n```" % arrow)
            self.assertEqual(finalize.pass_mermaid(self.wiki), [],
                             "arrow %r degraded" % arrow)

    def test_flowchart_edge_labels_are_exempt_from_balance(self):
        for diagram in ("flowchart TD\n  A -->|yes (ok)| B",
                        "flowchart TD\n  A -. retry (1) .-> B"):
            p = self.write("a.md", "---\ntype: Reference\n---\n\n```mermaid\n%s\n```" % diagram)
            self.assertEqual(finalize.pass_mermaid(self.wiki), [])
            self.assertIn("```mermaid", p.read_text(encoding="utf-8"))

    def test_unbalanced_node_bracket_still_degrades(self):
        p = self.write("a.md", "---\ntype: Reference\n---\n\n```mermaid\n"
                       "flowchart TD\n  A[unclosed --> B\n```")
        finalize.pass_mermaid(self.wiki)
        self.assertIn("```text", p.read_text(encoding="utf-8"))

    def test_empty_type_line_is_filled_in_place_once(self):
        original = "---\ntype:\ntitle: T\n---\n\n# A\n"
        p = self.write("a.md", original)
        finalize.pass_frontmatter(self.wiki)
        out = p.read_text(encoding="utf-8")
        self.assertEqual(out.count("type:"), 1)
        self.assertIn("type: %s" % finalize.FALLBACK_TYPE, out)
        self.assertIn("title: T", out)
        before = p.read_bytes()
        finalize.pass_frontmatter(self.wiki)
        self.assertEqual(p.read_bytes(), before)

    def test_empty_type_line_dropped_when_a_real_type_exists(self):
        p = self.write("a.md", "---\ntype: Reference\ntype:\n---\n\n# A\n")
        finalize.pass_frontmatter(self.wiki)
        out = p.read_text(encoding="utf-8")
        self.assertEqual(out.count("type:"), 1)
        self.assertIn("type: Reference", out)

    def test_empty_frontmatter_block_is_recognized(self):
        for newline in ("\n", "\r\n"):
            text = "---%s---%sbody" % (newline, newline)
            fields, body = finalize.split_frontmatter(text)
            self.assertEqual(fields, "")
            self.assertEqual(body, "body")
            p = self.write("a.md", text)
            finalize.pass_frontmatter(self.wiki)
            out = p.read_bytes().decode("utf-8")
            self.assertEqual(out.count("type:"), 1)
            self.assertTrue(out.startswith("---" + newline))

    def test_page_id_is_injective_for_underscores_and_slashes(self):
        a = self.write("a_b.md", "# A\n")
        b = self.write("a/b.md", "# B\n")
        self.assertNotEqual(finalize.page_id_for(a, self.wiki),
                            finalize.page_id_for(b, self.wiki))

    def test_page_id_is_the_documented_wiki_relative_path(self):
        p = self.write("concepts/a_b.md", "# A\n")
        self.assertEqual(finalize.page_id_for(p, self.wiki), "concepts/a_b")

    def test_openwikiignore_applies_below_the_first_level(self):
        (self.tmp / ".openwikiignore").write_text("openwiki/sub/deep/\n",
                                                  encoding="utf-8")
        self.write("sub/deep/a.md", "# A\n")
        self.write("sub/keep.md", "# K\n")
        self.assertNotIn(self.wiki / "sub" / "deep" / "a.md",
                         finalize.markdown_files(self.wiki))
        finalize.pass_indexes(self.wiki)
        self.assertFalse((self.wiki / "sub" / "deep" / "index.md").exists())
        sub_index = (self.wiki / "sub" / "index.md").read_text(encoding="utf-8")
        self.assertNotIn("deep/index.md", sub_index)

    def test_ignored_directory_gets_no_dead_index_link(self):
        (self.tmp / ".openwikiignore").write_text("openwiki/vendor/\n",
                                                  encoding="utf-8")
        self.write("vendor/x.md", "# X\n")
        self.write("a.md", "# A\n")
        finalize.pass_indexes(self.wiki)
        self.assertNotIn("vendor", (self.wiki / "index.md").read_text(encoding="utf-8"))

    def test_indented_generated_key_is_not_promoted(self):
        p = self.write("a.md", "---\ntype: Reference\nmeta:\n  generated: keepme\n---\n\n# A\n")
        finalize.pass_frontmatter(self.wiki)
        out = p.read_text(encoding="utf-8")
        self.assertIn("meta:\n  generated: keepme", out)

    def test_a_fence_closes_only_on_its_own_character_and_length(self):
        text = "# A\n\n````\n```\n# not a heading\n````\n\n# Real\n"
        self.assertEqual(finalize.headings(text), {"a", "real"})

    def test_a_closing_fence_takes_no_info_string(self):
        text = "# A\n\n```python\nx = 1\n```trailing\n# still code\n```\n\n# Real\n"
        self.assertEqual(finalize.headings(text), {"a", "real"})

    def test_generated_by_with_flow_glyphs_is_quoted_and_round_trips(self):
        for actor in ("model{v2}", "team[a]", "ns: model"):
            text = "---\ntype: Reference\n---\n\n# A\n"
            stamped = finalize.set_generated_event(text, actor, "2026-09-07T12:00:00Z")
            self.assertIn('by: "%s"' % actor, stamped)
            self.assertEqual(finalize.read_generated_event(stamped),
                             {"by": actor, "at": "2026-09-07T12:00:00Z"})
            self.assertEqual(finalize.repair_frontmatter(stamped), stamped)
        plain = finalize.set_generated_event(text, "claude-x", None)
        self.assertIn("by: claude-x }", plain)

    def test_percent_encoded_anchor_resolves(self):
        self.write("target.md", "# Install (a b)\n")
        p = self.write("a.md", "# A\n\n[link](target.md#install%20(a%20b))\n")
        finalize.pass_links(self.wiki)
        self.assertNotIn("heading anchor not found", p.read_text(encoding="utf-8"))

    def test_read_state_rejects_non_page_entries(self):
        state = finalize.state_path_for(self.wiki)
        for bad in ([1], [{"bodyHash": "x"}], [{"page": 3}], "nope"):
            state.write_text(json.dumps(bad), encoding="utf-8")
            self.assertIsNone(finalize.read_state(state))
        state.write_text(json.dumps([{"page": "a.md", "bodyHash": "x"}]),
                         encoding="utf-8")
        self.assertIsNotNone(finalize.read_state(state))



class TestReviewClaims(ClaimsWiki):
    def test_raw_claim_id_with_comment_hostile_chars_updates_its_row(self):
        p = self.write("a.md", self.PAGE)
        self.ledger("a", [self.claim("c 1-->x", evidence=["repo://src/gone.py"])])
        self.snapshot()
        self.run_pass()
        self.assertEqual(self.statuses(), ["stale"])
        self.assertIn("openwiki: stale claim c 1->x:", p.read_text(encoding="utf-8"))

    def test_restore_and_add_without_trailing_newline_is_exact(self):
        self.source("src/a.py", "one\ntwo\n")
        marker = "<!-- openwiki: stale claim c1: evidence source changed: src/a.py -->"
        p = self.write("a.md", self.PAGE.rstrip("\n") + "\n" + marker)
        self.ledger("a", [
            self.claim("c1", status="stale"),
            self.claim("c2", evidence=["repo://src/gone.py"]),
        ])
        self.snapshot()
        self.run_pass()
        out = p.read_text(encoding="utf-8")
        self.assertNotIn("stale claim c1", out)
        self.assertIn("stale claim c2", out)
        self.assertFalse(out.endswith("\n"))

    def test_marker_of_a_retracted_claim_is_removed(self):
        p = self.write("a.md", self.PAGE)
        self.source("src/a.py", "one\n")
        self.ledger("a", [self.claim("c1", evidence=["repo://src/a.py"])])
        self.snapshot()
        self.source("src/a.py", "two\n")
        self.run_pass()
        self.assertEqual(self.statuses(), ["stale"])
        self.assertIn("stale claim c1", p.read_text(encoding="utf-8"))
        finalize.claims_submit(self.wiki, "a", {"retractedClaimIds": ["c1"]})
        self.run_pass()
        self.assertEqual(self.rows(), [])
        self.assertNotIn("stale claim c1", p.read_text(encoding="utf-8"))

    def test_explicit_ids_land_before_generated_numbering(self):
        summary = finalize.claims_submit(self.wiki, "a", {"claims": [
            {"statement": "no id", "evidence": []},
            {"id": "c5", "statement": "named", "evidence": []},
        ]})
        self.assertEqual(summary["created"], ["c6"])
        self.assertEqual([r[0] for r in self.rows()], ["c5", "c6"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
