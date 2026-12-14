#!/usr/bin/env python3
"""Round-trip tests for `wiki install` / `wiki uninstall` (scripts/install.cjs).

Every case runs with HOME pointed at a throwaway directory, so the real host
settings are never touched. What is asserted is the contract the README states:
per-host skill symlinks, one host artifact, and an uninstall that leaves the
host's own configuration byte-identical to what it found (no empty shells).
"""
import json
import os
import pathlib
import shutil
import subprocess
import tempfile
import unittest

REPO = pathlib.Path(__file__).resolve().parent.parent
BIN = REPO / "scripts" / "bin.cjs"
SKILL_DIRS = REPO / ".agents" / "skills"
SKILLS = ("openwiki",)


class InstallCase(unittest.TestCase):
    HOST = ""
    SKILL_DIR = ()

    def setUp(self):
        self.home = pathlib.Path(tempfile.mkdtemp(prefix="owhome-"))
        self.addCleanup(shutil.rmtree, self.home, True)

    def wiki(self, *args):
        env = dict(os.environ, HOME=str(self.home))
        r = subprocess.run(["node", str(BIN), *args], capture_output=True,
                           text=True, timeout=90, env=env)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return r

    def at(self, *parts):
        return self.home.joinpath(*parts)

    def skill_dir(self):
        return self.at(*self.SKILL_DIR)

    def links(self):
        d = self.skill_dir()
        return {n: (d / n).is_symlink() and os.path.realpath(d / n) ==
                os.path.realpath(SKILL_DIRS / n) for n in SKILLS}

    def run_raw(self, *args):
        return subprocess.run(["node", str(BIN), *args], capture_output=True,
                              text=True, timeout=90,
                              env=dict(os.environ, HOME=str(self.home)))

    def install(self):
        return self.wiki("install", self.HOST)

    def uninstall(self):
        self.wiki("uninstall", self.HOST)

    def assert_links(self, present):
        self.assertEqual(self.links(), {n: present for n in SKILLS})

    def settings(self):
        return json.loads(self.at(".claude", "settings.json").read_text(encoding="utf-8"))


class Claude(InstallCase):
    HOST = "claude"
    SKILL_DIR = (".claude", "skills")

    def hooks(self):
        return self.settings().get("hooks", {}).get("SessionStart", [])

    def test_round_trip_leaves_no_residue(self):
        self.install()
        self.assert_links(True)
        self.assertEqual(len(self.hooks()), 1)
        entries = self.hooks()[0].get("hooks", [])
        self.assertEqual([h.get("type") for h in entries], ["command"])

        self.uninstall()
        self.assert_links(False)
        self.assertNotIn("hooks", self.settings(), "uninstall left an empty shell")
        self.assertEqual(self.settings(), {})

    def test_install_twice_keeps_one_hook(self):
        self.install()
        self.install()
        self.assertEqual(len(self.hooks()), 1)

    def test_foreign_hooks_and_keys_survive(self):
        path = self.at(".claude", "settings.json")
        path.parent.mkdir(parents=True, exist_ok=True)
        theirs = {"hooks": [{"type": "command", "command": "echo theirs"}]}
        path.write_text(json.dumps({"model": "opus", "hooks": {"SessionStart": [theirs]}}),
                        encoding="utf-8")
        self.install()
        self.assertEqual(len(self.hooks()), 2)
        self.uninstall()
        after = self.settings()
        self.assertEqual(after["model"], "opus")
        self.assertEqual(after["hooks"]["SessionStart"], [theirs])

    def test_invalid_json_is_never_rewritten(self):
        path = self.at(".claude", "settings.json")
        path.parent.mkdir(parents=True, exist_ok=True)
        original = '{\n  // a comment JSON.parse rejects\n  "model": "opus"\n}\n'
        path.write_text(original, encoding="utf-8")
        r = self.run_raw("install", self.HOST)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("not valid JSON", r.stderr)
        self.assertEqual(path.read_text(encoding="utf-8"), original)

    def test_uninstall_removes_our_hook_from_a_shared_entry(self):
        self.install()
        path = self.at(".claude", "settings.json")
        settings = self.settings()
        ours = settings["hooks"]["SessionStart"][0]
        settings["hooks"]["SessionStart"] = [
            {"hooks": [{"type": "command", "command": "echo theirs"}] + ours["hooks"]},
        ]
        path.write_text(json.dumps(settings), encoding="utf-8")
        self.uninstall()
        self.assertEqual(self.settings()["hooks"]["SessionStart"],
                         [{"hooks": [{"type": "command", "command": "echo theirs"}]}])


class Pi(InstallCase):
    HOST = "pi"
    SKILL_DIR = (".pi", "agent", "skills")

    def ext(self):
        return self.at(".pi", "agent", "extensions", "openwiki-wiki-context.ts")

    def test_round_trip(self):
        self.install()
        self.assert_links(True)
        self.assertTrue(self.ext().is_file())
        self.assertTrue(self.ext().read_text(encoding="utf-8").startswith(
            "// agent-is-openwiki"))

        self.uninstall()
        self.assert_links(False)
        self.assertFalse(self.ext().exists())

    def test_foreign_extension_is_never_overwritten(self):
        path = self.ext()
        path.parent.mkdir(parents=True, exist_ok=True)
        theirs = "// someone else's extension\n"
        path.write_text(theirs, encoding="utf-8")
        r = self.run_raw("install", self.HOST)
        self.assertNotEqual(r.returncode, 0, "install must refuse a foreign file")
        self.assertIn("not this package's extension", r.stderr + r.stdout)
        self.assertEqual(path.read_text(encoding="utf-8"), theirs)


class Codex(InstallCase):
    HOST = "codex"
    SKILL_DIR = (".codex", "skills")

    def hooks(self):
        return self.at(".codex", "hooks", "openwiki-wiki.json")

    def test_round_trip(self):
        self.install()
        self.assert_links(True)
        self.assertTrue(self.hooks().is_file())
        self.uninstall()
        self.assert_links(False)
        self.assertFalse(self.hooks().exists())

    def test_uninstall_leaves_no_empty_session_start(self):
        self.install()
        path = self.hooks()
        doc = json.loads(path.read_text(encoding="utf-8"))
        doc["other"] = 1
        path.write_text(json.dumps(doc), encoding="utf-8")
        self.uninstall()
        self.assertEqual(json.loads(path.read_text(encoding="utf-8")), {"other": 1})


class Opencode(InstallCase):
    HOST = "opencode"
    SKILL_DIR = (".config", "opencode", "skills")

    def plugin(self):
        return self.at(".config", "opencode", "plugins", "openwiki-wiki-context.ts")

    def test_round_trip(self):
        self.install()
        self.assert_links(True)
        self.assertTrue(self.plugin().is_file())
        self.uninstall()
        self.assert_links(False)
        self.assertFalse(self.plugin().exists())


class Other(InstallCase):
    HOST = "other"
    SKILL_DIR = (".agents", "skills")

    def test_round_trip_installs_links_only(self):
        self.install()
        self.assert_links(True)
        self.assertEqual(sorted(p.name for p in self.home.iterdir()), [".agents"])
        self.uninstall()
        self.assert_links(False)


class DanglingLink(InstallCase):
    HOST = "other"
    SKILL_DIR = (".agents", "skills")

    def test_a_foreign_dangling_link_is_refused(self):
        d = self.skill_dir()
        d.mkdir(parents=True)
        (d / "openwiki").symlink_to(self.at("nowhere"))
        r = self.run_raw("install", self.HOST)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("not this package's symlink", r.stdout + r.stderr)

    def test_our_own_dangling_link_is_replaced(self):
        # 包挪了位置：链接文本仍指向本包源码，就该被替换成新路径。
        d = self.skill_dir()
        d.mkdir(parents=True)
        (d / "openwiki").symlink_to(SKILL_DIRS / "openwiki")
        self.install()
        self.assert_links(True)


if __name__ == "__main__":
    unittest.main(verbosity=2)
