"""Tests for template-update.py. Run: python3 -m unittest discover -s scripts"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "template-update.py")

V1 = {
    "AGENTS.md": "# 지침\n\n## 시작\n\n- 규칙 a\n- 규칙 b\n- 규칙 c\n\n## 마무리\n\n- 규칙 d\n- 규칙 e\n- 규칙 f\n",
    "CLAUDE.md": "@AGENTS.md\n",
    "docs/README.md": "# 문서\n\n- [x](x.md)\n",
    "docs/x.md": "# X\n\n버전 v1\n\n끝\n",
    "docs/old.md": "old\n",
    "docs/map/m.d2": "a -> b\n",
    "docs/map/m.svg": "<svg>v1</svg>\n",
    ".github/s.sh": "echo v1\n",
}
V15 = {".github/s.sh": "echo v1.5\n"}
V2 = {
    "AGENTS.md": "# 지침\n\n## 시작\n\n- 규칙 a\n- 규칙 b2\n- 규칙 c\n\n## 마무리\n\n- 규칙 d\n- 규칙 e2\n- 규칙 f\n",
    "docs/x.md": "# X\n\n버전 v2\n\n끝\n",
    "docs/old.md": None,
    "docs/new/y.md": "y\n",
    "docs/map/z.md": "z\n",
    "docs/map/m.d2": "a -> c\n",
    "docs/map/m.svg": "<svg>v2</svg>\n",
    ".github/s.sh": "echo v2\n",
}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.env = dict(os.environ, HOME=self.tmp, GIT_CONFIG_NOSYSTEM="1", GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.test",
                        GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.test")
        self.tpl = os.path.join(self.tmp, "tpl")
        self.git_init(self.tpl)
        self.write_files(self.tpl, V1)
        self.commit(self.tpl, "v1")
        self.git(self.tpl, "tag", "-a", "v1", "-m", "v1")
        self.v1 = self.rev(self.tpl, "HEAD")
        self.write_files(self.tpl, V15)
        self.commit(self.tpl, "v1.5")
        self.v15 = self.rev(self.tpl, "HEAD")
        self.write_files(self.tpl, V2)
        self.commit(self.tpl, "v2")
        self.git(self.tpl, "tag", "-a", "v2", "-m", "v2")
        self.v2 = self.rev(self.tpl, "HEAD")
        self.target = os.path.join(self.tmp, "target")

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def git(self, cwd, *args):
        return subprocess.run(["git"] + list(args), cwd=cwd, env=self.env, check=True, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE).stdout.decode()

    def git_init(self, path):
        os.makedirs(path)
        self.git(path, "init", "-q")

    def rev(self, cwd, rev):
        return self.git(cwd, "rev-parse", rev).strip()

    def commit(self, cwd, msg):
        self.git(cwd, "add", "-A")
        self.git(cwd, "commit", "-q", "--allow-empty", "-m", msg)

    def write_files(self, root, files):
        for path, text in files.items():
            p = os.path.join(root, path)
            if text is None:
                os.remove(p)
                continue
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "w", encoding="utf-8") as f:
                f.write(text)

    def read(self, path):
        with open(os.path.join(self.target, path), encoding="utf-8") as f:
            return f.read()

    def exists(self, path):
        return os.path.exists(os.path.join(self.target, path))

    def record(self):
        return json.loads(self.read(".docs-template.json"))

    def checkout(self, rev):
        self.git(self.tpl, "checkout", "-q", rev)

    def adopt(self, files=None, rev="v1"):
        """A project that copied the template at rev, then applied its own edits."""
        self.git_init(self.target)
        tree = dict(V1)
        if rev == "v1.5":
            tree.update(V15)
        self.write_files(self.target, tree)
        if files:
            self.write_files(self.target, files)
        self.commit(self.target, "adopt")

    def tool(self, *args):
        r = subprocess.run([sys.executable, SCRIPT, "--template", self.tpl] + list(args), cwd=self.target, env=self.env,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        return r.returncode, r.stdout.decode(), r.stderr.decode()

    def status(self):
        return self.git(self.target, "status", "--porcelain")


class InitTest(Base):
    def test_init_records_copied_files(self):
        self.adopt()
        self.checkout("v1")
        code, out, err = self.tool("--init")
        self.assertEqual(code, 0, err)
        rec = self.record()
        self.assertEqual(rec["commit"], self.v1)
        self.assertEqual(rec["version"], "v1")
        self.assertEqual(rec["files"], {p: [p] for p in V1})
        self.assertNotIn("behind", rec)

    def test_init_refuses_existing_record(self):
        self.adopt()
        self.checkout("v1")
        self.tool("--init")
        code, out, err = self.tool("--init")
        self.assertEqual(code, 2)

    def test_init_skips_project_owned_file_at_template_path(self):
        self.adopt({"docs/map/m.d2": "own -> map\n", "docs/map/m.svg": "<svg>own</svg>\n"})
        self.checkout("v1")
        self.assertEqual(self.tool("--init")[0], 0)
        files = self.record()["files"]
        self.assertNotIn("docs/map/m.d2", files)
        self.assertNotIn("docs/map/m.svg", files)
        self.assertIn("docs/x.md", files)

    def test_map_option_follows_moved_text(self):
        self.adopt({"docs/x.md": None, "notes/x.md": V1["docs/x.md"] + "추가\n"})
        self.checkout("v1")
        self.assertEqual(self.tool("--init", "--map", "docs/x.md=notes/x.md")[0], 0)
        self.assertEqual(self.record()["files"]["docs/x.md"], ["notes/x.md"])
        self.checkout("v2")
        code, out, err = self.tool()
        self.assertEqual(code, 0, err)
        self.assertEqual(self.read("notes/x.md"), V2["docs/x.md"] + "추가\n")
        self.assertFalse(self.exists("docs/x.md"))


class UpdateTest(Base):
    def init_v1(self, files=None):
        self.adopt(files)
        self.checkout("v1")
        code, out, err = self.tool("--init")
        self.assertEqual(code, 0, err)
        self.commit(self.target, "record")
        self.checkout("v2")

    def test_update_with_record(self):
        self.init_v1({"AGENTS.md": V1["AGENTS.md"] + "- 사용자 규칙\n"})
        code, out, err = self.tool()
        self.assertEqual(code, 0, err)
        self.assertEqual(self.read("AGENTS.md"), V2["AGENTS.md"] + "- 사용자 규칙\n")
        for p in ("docs/x.md", "docs/new/y.md", "docs/map/z.md", "docs/map/m.d2", "docs/map/m.svg", ".github/s.sh"):
            self.assertEqual(self.read(p), V2[p], p)
        self.assertEqual(self.read("docs/old.md"), "old\n")
        self.assertIn("updated\tAGENTS.md", out)
        self.assertIn("added\tdocs/new/y.md", out)
        self.assertIn("added\tdocs/map/z.md", out)
        self.assertIn("removed\tdocs/old.md", out)
        rec = self.record()
        self.assertEqual(rec["commit"], self.v2)
        self.assertEqual(rec["version"], "v2")
        self.assertNotIn("behind", rec)
        self.assertNotIn("docs/old.md", rec["files"])
        self.assertEqual(rec["files"]["docs/new/y.md"], ["docs/new/y.md"])

    def test_second_run_changes_nothing(self):
        self.init_v1()
        self.assertEqual(self.tool()[0], 0)
        self.commit(self.target, "update")
        code, out, err = self.tool()
        self.assertEqual(code, 0, err)
        self.assertEqual(self.status(), "")

    def test_conflict_keeps_project_text_and_stays_behind(self):
        self.init_v1({"AGENTS.md": V1["AGENTS.md"].replace("- 규칙 b\n", "- 규칙 b (팀)\n")})
        code, out, err = self.tool()
        self.assertEqual(code, 0, err)
        text = self.read("AGENTS.md")
        self.assertIn("- 규칙 b (팀)\n", text)
        self.assertNotIn("규칙 b2", text)
        self.assertNotIn("<<<<<<<", text)
        self.assertIn("- 규칙 e2\n", text)
        self.assertIn("conflict\tAGENTS.md", out)
        rec = self.record()
        self.assertEqual(rec["behind"], {"AGENTS.md": self.v1})
        self.assertEqual(rec["commit"], self.v2)
        self.commit(self.target, "update")
        code, out, err = self.tool()
        self.assertEqual(code, 0, err)
        self.assertIn("conflict\tAGENTS.md", out)
        self.assertEqual(self.read("AGENTS.md"), text)
        self.assertEqual(self.record()["behind"], {"AGENTS.md": self.v1})

    def test_resolved_conflict_catches_up(self):
        self.init_v1({"AGENTS.md": V1["AGENTS.md"].replace("- 규칙 b\n", "- 규칙 b (팀)\n")})
        self.tool()
        self.write_files(self.target, {"AGENTS.md": V2["AGENTS.md"]})
        self.commit(self.target, "resolve")
        code, out, err = self.tool()
        self.assertEqual(code, 0, err)
        self.assertNotIn("behind", self.record())

    def test_svg_pair_kept_when_one_side_changed(self):
        self.init_v1()
        self.write_files(self.target, {"docs/map/m.svg": "<svg>re-rendered</svg>\n"})
        self.commit(self.target, "re-render")
        code, out, err = self.tool()
        self.assertEqual(code, 0, err)
        self.assertEqual(self.read("docs/map/m.d2"), V1["docs/map/m.d2"])
        self.assertEqual(self.read("docs/map/m.svg"), "<svg>re-rendered</svg>\n")
        self.assertIn("kept\tdocs/map/m.d2", out)
        self.assertIn("kept\tdocs/map/m.svg", out)
        self.assertNotIn("behind", self.record())

    def test_svg_pair_kept_when_other_side_never_recorded(self):
        self.init_v1({"docs/map/m.svg": "<svg>re-rendered</svg>\n"})
        self.assertNotIn("docs/map/m.svg", self.record()["files"])
        code, out, err = self.tool()
        self.assertEqual(code, 0, err)
        self.assertEqual(self.read("docs/map/m.d2"), V1["docs/map/m.d2"])
        self.assertIn("kept\tdocs/map/m.d2", out)

    def test_missing_target_dropped(self):
        self.init_v1()
        os.remove(os.path.join(self.target, "docs/x.md"))
        code, out, err = self.tool()
        self.assertEqual(code, 0, err)
        self.assertIn("missing\tdocs/x.md", out)
        self.assertNotIn("docs/x.md", self.record()["files"])
        self.assertFalse(self.exists("docs/x.md"))

    def test_override_follows_agents(self):
        body = V1["AGENTS.md"].split("\n", 2)[2]
        self.init_v1({"AGENTS.override.md": "# 우선 지침\n\n- 팀 규칙\n\n" + body})
        self.assertEqual(self.record()["files"]["AGENTS.md"], ["AGENTS.md", "AGENTS.override.md"])
        code, out, err = self.tool()
        self.assertEqual(code, 0, err)
        self.assertEqual(self.read("AGENTS.override.md"), "# 우선 지침\n\n- 팀 규칙\n\n" + V2["AGENTS.md"].split("\n", 2)[2])
        self.assertIn("updated\tAGENTS.override.md", out)

    def test_shallow_clone_rejected(self):
        self.init_v1()
        shallow = os.path.join(self.tmp, "shallow")
        self.git(self.tmp, "clone", "-q", "--depth", "1", "file://" + self.tpl, shallow)
        r = subprocess.run([sys.executable, SCRIPT, "--template", shallow], cwd=self.target, env=self.env,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.assertEqual(r.returncode, 2)

    def test_downgrade_rejected(self):
        self.init_v1()
        self.assertEqual(self.tool()[0], 0)
        self.checkout("v1")
        before = self.read(".docs-template.json")
        self.assertEqual(self.tool()[0], 2)
        self.assertEqual(self.read(".docs-template.json"), before)


class DetectTest(Base):
    def test_detects_tag_without_record(self):
        self.adopt({"AGENTS.md": V1["AGENTS.md"] + "- 사용자 규칙\n"})
        self.checkout("v2")
        code, out, err = self.tool()
        self.assertEqual(code, 0, err)
        self.assertIn("기준 v1 (", out)
        self.assertEqual(self.read("AGENTS.md"), V2["AGENTS.md"] + "- 사용자 규칙\n")
        rec = self.record()
        self.assertEqual(rec["commit"], self.v2)
        self.assertIn("AGENTS.md", rec["files"])

    def test_project_owned_map_untouched(self):
        own = {"docs/map/m.d2": "own -> map\n", "docs/map/m.svg": "<svg>own</svg>\n", "docs/map/README.md": "# 지도\n"}
        self.adopt(own)
        self.checkout("v2")
        code, out, err = self.tool()
        self.assertEqual(code, 0, err)
        for p, text in own.items():
            self.assertEqual(self.read(p), text, p)
        self.assertFalse(self.exists("docs/map/z.md"))
        self.assertIn("skipped\tdocs/map/z.md", out)
        self.assertTrue(self.exists("docs/new/y.md"))

    def test_untagged_state_falls_back_to_commit(self):
        self.adopt(rev="v1.5")
        self.checkout("v2")
        code, out, err = self.tool()
        self.assertEqual(code, 0, err)
        self.assertIn("기준 {} ->".format(self.v15[:7]), out)
        self.assertEqual(self.read(".github/s.sh"), V2[".github/s.sh"])

    def test_nothing_found_changes_nothing(self):
        self.git_init(self.target)
        self.write_files(self.target, {"AGENTS.md": "# 작업 지침\n\n- 우리 규칙\n", "CLAUDE.md": "@AGENTS.md\n",
                                       "docs/README.md": "# 문서\n"})
        self.commit(self.target, "own")
        self.checkout("v2")
        code, out, err = self.tool()
        self.assertEqual(code, 2)
        self.assertEqual(self.status(), "")

    def test_mixed_versions_change_nothing(self):
        self.adopt({"docs/x.md": V2["docs/x.md"]})
        self.checkout("v2")
        code, out, err = self.tool()
        self.assertEqual(code, 2)
        self.assertEqual(self.status(), "")

    def test_base_option(self):
        self.adopt({p: "edited\n" for p in V1 if p not in ("CLAUDE.md",)})
        self.checkout("v2")
        self.assertEqual(self.tool()[0], 2)
        code, out, err = self.tool("--base", "v1")
        self.assertEqual(code, 0, err)
        self.assertIn("기준 v1 (", out)


if __name__ == "__main__":
    unittest.main()
