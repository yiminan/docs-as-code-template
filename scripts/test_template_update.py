"""Tests for template-update.py. Run: python3 -B -m unittest discover -s scripts"""
import contextlib
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "template-update.py")
ROOT_USER = hasattr(os, "geteuid") and os.geteuid() == 0


def load_tool():
    spec = importlib.util.spec_from_file_location("template_update", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    keep, sys.dont_write_bytecode = sys.dont_write_bytecode, True
    try:
        spec.loader.exec_module(mod)
    finally:
        sys.dont_write_bytecode = keep
    return mod


SCOPE = load_tool().SCOPE
SKILL = ".claude/skills/docs-template-update/SKILL.md"
SKILL_REF = ".claude/skills/docs-template-update/reference.md"

V1 = {
    "AGENTS.md": "# 지침\n\n## 시작\n\n- 규칙 a\n- 규칙 b\n- 규칙 c\n\n## 마무리\n\n- 규칙 d\n- 규칙 e\n- 규칙 f\n",
    "CLAUDE.md": "@AGENTS.md\n",
    "docs/README.md": "# 문서\n\n- [x](x.md)\n",
    "docs/x.md": "# X\n\n버전 v1\n\n끝\n",
    "docs/architecture/overview.md": "# 개요\n\n- 구조\n",
    "docs/old.md": "old\n",
    "docs/map/m.d2": "a -> b\n",
    "docs/map/m.svg": "<svg>v1</svg>\n",
    "docs/img.bin": b"\x00\x01img v1",
    ".github/s.sh": "echo v1\n",
}
V15 = {".github/s.sh": "echo v1.5\n"}
V2 = {
    "AGENTS.md": "# 지침\n\n## 시작\n\n- 규칙 a\n- 규칙 b2\n- 규칙 c\n\n## 마무리\n\n- 규칙 d\n- 규칙 e2\n- 규칙 f\n",
    "docs/x.md": "# X\n\n버전 v2\n\n끝\n",
    "docs/old.md": None,
    "docs/guide.md": "guide\n",
    "docs/new/y.md": "y\n",
    "docs/new/w.md": "w\n",
    "docs/map/z.md": "z\n",
    "docs/map/z2.md": "z2\n",
    "docs/map/m.d2": "a -> c\n",
    "docs/map/m.svg": "<svg>v2</svg>\n",
    "docs/img.bin": b"\x00\x01img v2",
    ".github/s.sh": "echo v2\n",
    ".github/s2.sh": "echo new\n",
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
            with open(p, "wb") as f:
                f.write(text if isinstance(text, bytes) else text.encode("utf-8"))

    def read(self, path):
        with open(os.path.join(self.target, path), encoding="utf-8") as f:
            return f.read()

    def read_bytes(self, path):
        with open(os.path.join(self.target, path), "rb") as f:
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

    def tool(self, *args, **kw):
        r = subprocess.run([sys.executable, SCRIPT, "--template", kw.get("template", self.tpl)] + list(args), cwd=self.target,
                           env=kw.get("env", self.env), stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        return r.returncode, r.stdout.decode(), r.stderr.decode()

    def template(self, name, states):
        """A template repository with one commit per state; returns the commits."""
        tpl = os.path.join(self.tmp, name)
        self.git_init(tpl)
        out = []
        for files in states:
            self.write_files(tpl, files)
            self.commit(tpl, "state")
            out.append(self.rev(tpl, "HEAD"))
        return tpl, out

    def status(self):
        return self.git(self.target, "status", "--porcelain")

    def show(self, tpl, rev, path):
        r = subprocess.run(["git", "cat-file", "blob", "{}:{}".format(rev, path)], cwd=tpl, env=self.env, stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE)
        return r.stdout if r.returncode == 0 else None

    def assert_every_change_reported(self, out, base, head, tpl=None, before=None):
        """Invariant B: every template path whose text changed or that was deleted between base and head has an output
        line, or the project file it maps to already has the change. before: the record's files before the update."""
        tpl = tpl or self.tpl
        before = before or {}
        files = self.record()["files"]
        reported = set(line.split("\t")[1] for line in out.splitlines() if line.count("\t") and not line.startswith("기준"))
        changed = self.git(tpl, "diff", "--name-only", "--no-renames", base, head, "--", *SCOPE).split()
        self.assertTrue(changed)
        for p in changed:
            old, new = self.show(tpl, base, p), self.show(tpl, head, p)
            if new is None:
                self.assertTrue(set(before.get(p, [p])) & reported, "{}: deleted in the template and not reported".format(p))
                continue
            for t in files.get(p, [p]):
                if t in reported:
                    continue
                self.assertTrue(self.exists(t), "{}: changed in the template, not in the project and not reported".format(p))
                current = self.read_bytes(t)
                if old is None:
                    self.assertEqual(current, new, "{}: new in the template, differs in {} and not reported".format(p, t))
                    continue
                with tempfile.TemporaryDirectory() as d:
                    names = []
                    for name, data in (("current", current), ("old", old), ("new", new)):
                        names.append(os.path.join(d, name))
                        with open(names[-1], "wb") as f:
                            f.write(data)
                    merged = subprocess.run(["git", "merge-file", "-p"] + names, stdout=subprocess.PIPE).stdout
                self.assertEqual(merged, current, "{}: the change is not in {} and not reported".format(p, t))

    def snapshot(self, root):
        """Every file outside .git with its bytes and mode, and every folder."""
        out = {}
        for d, dirs, names in os.walk(root):
            if ".git" in dirs:
                dirs.remove(".git")
            out[os.path.relpath(d, root) + "/"] = None
            for name in names:
                path = os.path.join(d, name)
                with open(path, "rb") as f:
                    out[os.path.relpath(path, root)] = (f.read(), os.stat(path).st_mode)
        return out

    def run_in_process(self, target, args=(), fail_at=None, closed_output=False):
        """main() in this process, with the fail_at-th file write raising OSError, or with output to a closed pipe.
        Returns code, out, err, written paths."""
        tool = load_tool()
        calls = []
        real = tool.Target.write

        def write(this, path, data):
            calls.append(path)
            if len(calls) == fail_at:
                raise OSError(28, "No space left on device (test)")
            return real(this, path, data)

        out, err = (ClosedPipe() if closed_output else io.StringIO()), io.StringIO()
        cwd = os.getcwd()
        os.chdir(target)
        try:
            with mock.patch.dict(os.environ, self.env), mock.patch.object(tool.Target, "write", write), \
                    contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = tool.main(["--template", self.tpl] + list(args))
        finally:
            os.chdir(cwd)
        return code, out.getvalue(), err.getvalue(), calls

    def assert_failed_writes_change_nothing(self):
        """Invariant A for every write of an update of self.target: the failed run leaves every file as it was, and a
        rerun gives the result and the report of a run that did not fail."""
        pristine = os.path.join(self.tmp, "pristine")
        shutil.copytree(self.target, pristine, symlinks=True)
        ref = os.path.join(self.tmp, "ref")
        shutil.copytree(pristine, ref, symlinks=True)
        code, ref_out, err, calls = self.run_in_process(ref)
        self.assertEqual(code, 0, err)
        self.assertGreater(len(calls), 2)
        self.assertEqual(calls[-1], ".docs-template.json")
        ref_files = self.snapshot(ref)
        for n in range(1, len(calls) + 1):
            t = os.path.join(self.tmp, "fail{}".format(n))
            shutil.copytree(pristine, t, symlinks=True)
            before = self.snapshot(t)
            code, out, err, _ = self.run_in_process(t, fail_at=n)
            self.assertEqual(code, 1, (n, calls[n - 1], out, err))
            self.assertIn(calls[n - 1], err)
            self.assertIn("되돌렸", err)
            self.assertIn("반영되지 않았습니다", err)
            self.assertEqual(out, ref_out)
            self.assertEqual(self.snapshot(t), before, (n, calls[n - 1]))
            code, out, err, _ = self.run_in_process(t)
            self.assertEqual(code, 0, err)
            self.assertEqual(out, ref_out, (n, calls[n - 1]))
            self.assertEqual(self.snapshot(t), ref_files, (n, calls[n - 1]))
        t = os.path.join(self.tmp, "closed-output")
        shutil.copytree(pristine, t, symlinks=True)
        before = self.snapshot(t)
        code, out, err, calls = self.run_in_process(t, closed_output=True)
        self.assertNotEqual(code, 0)
        self.assertEqual(calls, [])
        self.assertEqual(self.snapshot(t), before)


class ClosedPipe(io.StringIO):
    def write(self, text):
        raise BrokenPipeError(32, "Broken pipe (test)")


class ConstantsTest(unittest.TestCase):
    def test_constants_name_template_files(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        r = subprocess.run(["git", "ls-files"], cwd=root, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if r.returncode != 0 or not r.stdout:
            self.skipTest("not a git checkout of the template")
        tracked = set(r.stdout.decode("utf-8").splitlines())
        import importlib.util
        spec = importlib.util.spec_from_file_location("template_update", SCRIPT)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        for p in mod.ADAPTED + mod.MARKERS + [mod.MAP_DIR + "service-flow.d2"]:
            self.assertIn(p, tracked)

    def test_scope_matches_release_notes_and_readme(self):
        """RELEASING.md 5: the scope, the release-note diff and the README apply list change together."""
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(root, "RELEASING.md"), encoding="utf-8") as f:
            releasing = f.read()
        with open(os.path.join(root, "README.md"), encoding="utf-8") as f:
            readme = f.read()
        self.assertIn("git diff --stat <이전 태그> <새 태그> -- " + " ".join(SCOPE) + "\n", releasing)
        apply_list = readme.split("### 적용 절차", 1)[1].split("\n2. ", 1)[0]
        self.assertIn("(" + SKILL + ")", apply_list)

    def test_update_skill_names_a_readme_section_that_exists(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(root, SKILL), encoding="utf-8") as f:
            skill = f.read()
        with open(os.path.join(root, "README.md"), encoding="utf-8") as f:
            readme = f.read()
        head, body = skill.split("\n---\n", 1)
        fields = dict(line.split(": ", 1) for line in head.splitlines()[1:])
        self.assertEqual(fields["name"], SKILL.split("/")[-2])
        self.assertTrue(0 < len(fields["description"]) <= 1024)
        self.assertIn('"템플릿 업데이트" 절차', body)
        self.assertIn("\n## 템플릿 업데이트\n", readme)


class InitTest(Base):
    def test_init_records_copied_files(self):
        self.adopt()
        self.checkout("v1")
        code, out, err = self.tool("--init")
        self.assertEqual(code, 0, err)
        self.assertIn("기록한 템플릿 버전\tv1 (", out)
        rec = self.record()
        self.assertEqual(rec["commit"], self.v1)
        self.assertEqual(rec["version"], "v1")
        self.assertEqual(rec["files"], {p: [p] for p in V1})
        self.assertNotIn("behind", rec)

    def test_init_refuses_existing_record(self):
        self.adopt()
        self.checkout("v1")
        self.tool("--init")
        before = self.read(".docs-template.json")
        code, out, err = self.tool("--init")
        self.assertEqual(code, 3)
        self.assertEqual(self.read(".docs-template.json"), before)

    def test_init_skips_project_owned_file_at_template_path(self):
        self.adopt({"docs/map/m.d2": "own -> map\n", "docs/map/m.svg": "<svg>own</svg>\n"})
        self.checkout("v1")
        self.assertEqual(self.tool("--init")[0], 0)
        files = self.record()["files"]
        self.assertNotIn("docs/map/m.d2", files)
        self.assertNotIn("docs/map/m.svg", files)
        self.assertIn("docs/x.md", files)

    def test_init_from_a_newer_clone_stops(self):
        self.adopt()
        self.checkout("v2")
        code, out, err = self.tool("--init")
        self.assertEqual(code, 3)
        self.assertIn("docs/x.md", err)
        self.assertFalse(self.exists(".docs-template.json"))

    def test_init_records_files_the_apply_created_and_edited(self):
        self.git_init(self.target)
        self.write_files(self.target, {"docs/map/m.d2": "own -> map\n"})
        self.commit(self.target, "project before the apply")
        files = dict(V1)
        files["docs/architecture/overview.md"] = V1["docs/architecture/overview.md"] + "링크를 맞춤\n"
        files["docs/map/m.d2"] = "own -> map\n"
        self.write_files(self.target, files)
        self.checkout("v1")
        code, out, err = self.tool("--init")
        self.assertEqual(code, 0, err)
        rec = self.record()
        self.assertEqual(rec["files"]["docs/architecture/overview.md"], ["docs/architecture/overview.md"])
        self.assertNotIn("docs/map/m.d2", rec["files"])

    def test_init_skips_a_new_file_the_apply_did_not_edit(self):
        # An uncommitted file of the project's own (a kept to-do list) is not a template file.
        self.git_init(self.target)
        self.write_files(self.target, {"README.md": "project\n"})
        self.commit(self.target, "project before the apply")
        files = dict(V1)
        files["docs/x.md"] = "# 우리 할 일\n"
        self.write_files(self.target, files)
        self.checkout("v1")
        code, out, err = self.tool("--init")
        self.assertEqual(code, 0, err)
        self.assertNotIn("docs/x.md", self.record()["files"])

    def test_init_without_commits_records_edited_files(self):
        self.git_init(self.target)
        files = dict(V1)
        files["docs/architecture/overview.md"] = V1["docs/architecture/overview.md"] + "링크를 맞춤\n"
        self.write_files(self.target, files)
        self.checkout("v1")
        code, out, err = self.tool("--init")
        self.assertEqual(code, 0, err)
        self.assertIn("docs/architecture/overview.md", self.record()["files"])

    def test_init_without_commits_skips_the_projects_own_map(self):
        flow = "docs/architecture/service-flow/"
        tpl, (c1,) = self.template("tplmap", [{"AGENTS.md": "# A\n", flow + "README.md": "# 지도\n", flow + "service-flow.d2": "a -> b\n"}])
        for source in ("service-flow.d2", "flow.d2"):
            shutil.rmtree(self.target, ignore_errors=True)
            self.git_init(self.target)
            self.write_files(self.target, {"AGENTS.md": "# A\n", flow + "README.md": "# 우리 지도\n", flow + source: "own -> flow\n"})
            code, out, err = self.tool("--init", template=tpl)
            self.assertEqual(code, 0, err)
            self.assertNotIn(flow + "README.md", self.record()["files"], source)
        shutil.rmtree(self.target)
        self.git_init(self.target)
        self.write_files(self.target, {"AGENTS.md": "# A\n", flow + "README.md": "# 지도\n\n링크를 맞춤\n", flow + "service-flow.d2": "a -> b\n"})
        self.assertEqual(self.tool("--init", template=tpl)[0], 0)
        self.assertIn(flow + "README.md", self.record()["files"])

    def test_map_option_follows_moved_text(self):
        self.adopt({"docs/x.md": None, "notes/x.md": V1["docs/x.md"] + "추가\n"})
        self.checkout("v1")
        self.assertEqual(self.tool("--init", "--map", "docs/x.md=notes/x.md")[0], 0)
        self.assertEqual(self.record()["files"]["docs/x.md"], ["notes/x.md"])
        self.commit(self.target, "record")
        self.checkout("v2")
        code, out, err = self.tool()
        self.assertEqual(code, 0, err)
        self.assertEqual(self.read("notes/x.md"), V2["docs/x.md"] + "추가\n")
        self.assertFalse(self.exists("docs/x.md"))

    def test_map_outside_the_repository_is_refused(self):
        self.adopt()
        self.write_files(self.tmp, {"outside.md": V1["docs/x.md"]})
        self.checkout("v1")
        code, out, err = self.tool("--init", "--map", "docs/x.md=../outside.md")
        self.assertEqual(code, 1)
        self.assertFalse(self.exists(".docs-template.json"))

    def test_two_template_files_into_one_target_is_refused(self):
        self.adopt({"notes.md": "n\n"})
        self.checkout("v1")
        code, out, err = self.tool("--init", "--map", ".github/s.sh=notes.md", "--map", "docs/README.md=notes.md")
        self.assertEqual(code, 3)
        self.assertFalse(self.exists(".docs-template.json"))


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
        for p in ("docs/x.md", "docs/map/z.md", "docs/map/z2.md", "docs/map/m.d2", "docs/map/m.svg", ".github/s.sh"):
            self.assertEqual(self.read(p), V2[p], p)
        self.assertEqual(self.read_bytes("docs/img.bin"), V2["docs/img.bin"])
        self.assertEqual(self.read("docs/old.md"), "old\n")
        self.assertFalse(self.exists("docs/new/y.md"))
        self.assertFalse(self.exists("docs/new/w.md"))
        self.assertFalse(self.exists(".github/s2.sh"))
        self.assertFalse(self.exists("docs/guide.md"))
        for line in ("new\t.github/s2.sh", "updated\tAGENTS.md", "added\tdocs/map/z.md", "added\tdocs/map/z2.md", "new\tdocs/new/w.md", "new\tdocs/new/y.md",
                     "new\tdocs/guide.md", "removed\tdocs/old.md"):
            self.assertIn(line, out)
        rec = self.record()
        self.assertEqual(rec["commit"], self.v2)
        self.assertEqual(rec["version"], "v2")
        self.assertNotIn("behind", rec)
        self.assertNotIn("docs/old.md", rec["files"])
        self.assertEqual(rec["files"]["docs/map/z2.md"], ["docs/map/z2.md"])
        self.assertNotIn("docs/new/y.md", rec["files"])
        self.assert_every_change_reported(out, self.v1, self.v2)

    def test_failed_write_at_any_file_changes_nothing(self):
        self.init_v1({"AGENTS.md": V1["AGENTS.md"] + "- 사용자 규칙\n"})
        self.assert_failed_writes_change_nothing()

    def test_unrecorded_template_file_that_changed_is_reported(self):
        # The apply merged docs/x.md into docs/notes.md and did not record it.
        self.init_v1({"docs/x.md": None, "docs/notes.md": "우리 노트\n\n" + V1["docs/x.md"]})
        code, out, err = self.tool()
        self.assertEqual(code, 0, err)
        line = [l for l in out.splitlines() if l.startswith("new\tdocs/x.md\t")]
        self.assertEqual(len(line), 1, out)
        self.assertIn("git -C", line[0])
        self.assertFalse(self.exists("docs/x.md"))
        self.assertEqual(self.read("docs/notes.md"), "우리 노트\n\n" + V1["docs/x.md"])
        self.assert_every_change_reported(out, self.v1, self.v2)

    def test_unrecorded_template_file_that_was_deleted_is_reported(self):
        # The apply merged docs/old.md into docs/legacy.md and did not record it; v2 deletes docs/old.md.
        self.init_v1({"docs/old.md": None, "docs/legacy.md": "우리 기록\n\n" + V1["docs/old.md"]})
        code, out, err = self.tool()
        self.assertEqual(code, 0, err)
        line = [l for l in out.splitlines() if l.startswith("removed\tdocs/old.md\t")]
        self.assertEqual(len(line), 1, out)
        self.assertIn("git -C", line[0])
        self.assertEqual(self.read("docs/legacy.md"), "우리 기록\n\n" + V1["docs/old.md"])
        self.assert_every_change_reported(out, self.v1, self.v2)

    def test_update_skill_comes_in_by_itself(self):
        tpl, (c1, c2) = self.template("tplskill", [{"AGENTS.md": "# A\n", "docs/x.md": "x\n"},
                                                   {"docs/x.md": "x2\n", SKILL: "---\nname: s\n---\n"}])
        self.git_init(self.target)
        self.write_files(self.target, {"AGENTS.md": "# A\n", "docs/x.md": "x\n"})
        self.git(tpl, "checkout", "-q", c1)
        self.assertEqual(self.tool("--init", template=tpl)[0], 0)
        self.commit(self.target, "adopt")
        self.git(tpl, "checkout", "-q", c2)
        code, out, err = self.tool(template=tpl)
        self.assertEqual(code, 0, err)
        self.assertIn("added\t" + SKILL + "\n", out)
        self.assertEqual(self.read(SKILL), "---\nname: s\n---\n")
        self.assertEqual(self.record()["files"][SKILL], [SKILL])
        self.assert_every_change_reported(out, c1, c2, tpl=tpl)

    def test_failed_write_leaves_no_new_skill_folder(self):
        tpl, (c1, c2) = self.template("tplskillfail", [{"AGENTS.md": "# A\n", "docs/x.md": "x\n"},
                                                       {"docs/x.md": "x2\n", SKILL: "s\n"}])
        self.git_init(self.target)
        self.write_files(self.target, {"AGENTS.md": "# A\n", "docs/x.md": "x\n"})
        self.git(tpl, "checkout", "-q", c1)
        self.assertEqual(self.tool("--init", template=tpl)[0], 0)
        self.commit(self.target, "adopt")
        self.git(tpl, "checkout", "-q", c2)
        self.tpl = tpl
        self.assert_failed_writes_change_nothing()

    def skill_project(self, name, keep):
        """Template with the skill from its first state; the project took the skill (keep=True), left it out (None)
        or moved it to tools/skill.md (a path). Returns the template and the second state, which adds a skill file."""
        tpl, (c1, c2) = self.template(name, [{"AGENTS.md": "# A\n", SKILL: "s\n"}, {SKILL_REF: "ref\n"}])
        self.git_init(self.target)
        files = {"AGENTS.md": "# A\n"}
        if keep is True:
            files[SKILL] = "s\n"
        elif keep:
            files[keep] = "s\n"
        self.write_files(self.target, files)
        self.git(tpl, "checkout", "-q", c1)
        args = ["--init"] + (["--map", SKILL + "=" + keep] if keep and keep is not True else [])
        self.assertEqual(self.tool(*args, template=tpl)[0], 0)
        self.commit(self.target, "adopt")
        self.git(tpl, "checkout", "-q", c2)
        return tpl

    def test_new_skill_file_comes_into_a_kept_skill(self):
        tpl = self.skill_project("tplkeep", True)
        code, out, err = self.tool(template=tpl)
        self.assertEqual(code, 0, err)
        self.assertIn("added\t" + SKILL_REF + "\n", out)
        self.assertEqual(self.read(SKILL_REF), "ref\n")

    def test_new_skill_file_stays_out_of_a_skill_left_out_or_moved(self):
        for name, keep in (("tplout", None), ("tplmoved", "tools/skill.md")):
            tpl = self.skill_project(name, keep)
            code, out, err = self.tool(template=tpl)
            self.assertEqual(code, 0, err)
            self.assertIn("new\t" + SKILL_REF + "\t", out)
            self.assertNotIn("added\t", out)
            self.assertFalse(self.exists(SKILL_REF), name)
            shutil.rmtree(self.target)

    def test_update_skill_the_project_removed_stays_out(self):
        tpl, (c1, c2) = self.template("tplskill2", [{"AGENTS.md": "# A\n", SKILL: "v1\n"}, {SKILL: "v2\n"}])
        self.git_init(self.target)
        self.write_files(self.target, {"AGENTS.md": "# A\n"})
        self.git(tpl, "checkout", "-q", c1)
        self.assertEqual(self.tool("--init", template=tpl)[0], 0)
        self.commit(self.target, "adopt without the skill")
        self.assertNotIn(SKILL, self.record()["files"])
        self.git(tpl, "checkout", "-q", c2)
        code, out, err = self.tool(template=tpl)
        self.assertEqual(code, 0, err)
        self.assertIn("new\t" + SKILL + "\t", out)
        self.assertNotIn("added\t", out)
        self.assertFalse(self.exists(SKILL))

    def test_folder_the_project_deleted_gets_no_new_file(self):
        tpl, (c1, c2) = self.template("tpldir", [{"AGENTS.md": "# A\n", "docs/x.md": "x\n", "docs/g/a.md": "a\n"},
                                                 {"docs/g/b.md": "b\n", "docs/x.md": "x2\n"}])
        self.git_init(self.target)
        self.write_files(self.target, {"AGENTS.md": "# A\n", "docs/x.md": "x\n", "docs/g/a.md": "a\n"})
        self.git(tpl, "checkout", "-q", c1)
        code, out, err = self.tool("--init", template=tpl)
        self.assertEqual(code, 0, err)
        self.write_files(self.target, {"docs/g/a.md": None})
        os.rmdir(os.path.join(self.target, "docs/g"))
        self.commit(self.target, "adopt, then drop docs/g")
        self.git(tpl, "checkout", "-q", c2)
        code, out, err = self.tool(template=tpl)
        self.assertEqual(code, 0, err)
        self.assertIn("new\tdocs/g/b.md", out)
        self.assertNotIn("added\t", out)
        self.assertFalse(os.path.exists(os.path.join(self.target, "docs/g")))
        self.assertEqual(self.read("docs/x.md"), "x2\n")

    def test_output_in_another_encoding_still_works(self):
        self.init_v1()
        code, out, err = self.tool(env=dict(self.env, PYTHONIOENCODING="ascii", PYTHONUTF8="0"))
        self.assertEqual(code, 0, err)
        self.assertIn("기준 v1", out)
        self.assertIn("updated\tAGENTS.md", out)
        self.assertEqual(self.record()["commit"], self.v2)

    @unittest.skipIf(ROOT_USER, "root can write a read-only file")
    def test_read_only_file_is_not_replaced(self):
        self.init_v1()
        path = os.path.join(self.target, "AGENTS.md")
        os.chmod(path, 0o444)
        try:
            code, out, err = self.tool()
            self.assertEqual(code, 1)
            self.assertIn("AGENTS.md", err)
            self.assertIn("쓰기 권한", err)
            self.assertEqual(self.read("AGENTS.md"), V1["AGENTS.md"])
            self.assertEqual(self.status(), "")
        finally:
            os.chmod(path, 0o644)

    def test_second_run_changes_nothing(self):
        self.init_v1()
        self.assertEqual(self.tool()[0], 0)
        self.commit(self.target, "update")
        code, out, err = self.tool()
        self.assertEqual(code, 0, err)
        self.assertEqual(self.status(), "")
        self.assertNotIn("기록\t", out)

    def test_files_brought_in_by_hand_are_recorded(self):
        self.init_v1()
        self.tool()
        code, out, err = self.tool("--map", "docs/new/y.md=docs/new/y.md")
        self.assertEqual(code, 1)
        self.write_files(self.target, {"docs/new/y.md": V2["docs/new/y.md"]})
        code, out, err = self.tool("--map", "docs/new/y.md=docs/new/y.md")
        self.assertEqual(code, 0, err)
        self.assertEqual(self.record()["files"]["docs/new/y.md"], ["docs/new/y.md"])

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
        self.assertEqual(self.record()["behind"], {"AGENTS.md": self.v1})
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
        self.commit(self.target, "drop x")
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

    def test_binary_changed_before_the_record_is_untracked(self):
        self.init_v1({"docs/img.bin": b"\x00\x01own image"})
        code, out, err = self.tool()
        self.assertEqual(code, 0, err)
        self.assertEqual(self.read_bytes("docs/img.bin"), b"\x00\x01own image")
        self.assertNotIn("docs/img.bin", self.record()["files"])
        self.assertIn("untracked\tdocs/img.bin", out)

    def test_recorded_binary_changed_by_project_is_a_conflict(self):
        self.init_v1()
        self.write_files(self.target, {"docs/img.bin": b"\x00\x01own image"})
        self.commit(self.target, "own image")
        code, out, err = self.tool()
        self.assertEqual(code, 0, err)
        self.assertEqual(self.read_bytes("docs/img.bin"), b"\x00\x01own image")
        self.assertIn("conflict\tdocs/img.bin", out)
        self.assertIn("바이너리", out)
        self.assertEqual(self.record()["behind"], {"docs/img.bin": self.v1})

    def test_new_template_file_the_project_already_has(self):
        self.init_v1()
        self.write_files(self.target, {"docs/new/y.md": V2["docs/new/y.md"], ".github/s2.sh": "echo own\n"})
        self.commit(self.target, "own files")
        code, out, err = self.tool()
        self.assertEqual(code, 0, err)
        self.assertNotIn("docs/new/y.md", out)
        self.assertIn("untracked\t.github/s2.sh", out)
        self.assertNotIn("new\t.github/s2.sh", out)
        self.assertEqual(self.read(".github/s2.sh"), "echo own\n")

    def test_recorded_commit_missing_from_the_clone(self):
        self.init_v1()
        rec = self.record()
        rec["commit"] = "0" * 40
        self.write_files(self.target, {".docs-template.json": json.dumps(rec)})
        self.commit(self.target, "broken record")
        self.assertEqual(self.tool()[0], 1)
        self.assertEqual(self.tool("--check")[0], 1)
        self.assertEqual(self.status(), "")

    @unittest.skipIf(ROOT_USER, "root can write into a read-only folder")
    def test_failed_write_keeps_the_old_record(self):
        self.init_v1()
        before = self.read(".docs-template.json")
        folder = os.path.join(self.target, "docs/map")
        os.chmod(folder, 0o555)
        try:
            code, out, err = self.tool()
        finally:
            os.chmod(folder, 0o755)
        self.assertEqual(code, 1)
        self.assertIn("docs/map/", err)
        self.assertIn("되돌렸", err)
        self.assertEqual(self.status(), "")
        self.assertEqual(self.read(".docs-template.json"), before)
        self.assertEqual(self.read("AGENTS.md"), V1["AGENTS.md"])
        self.assertEqual(sorted(os.listdir(folder)), ["m.d2", "m.svg"])
        code, out, err = self.tool()
        self.assertEqual(code, 0, err)
        self.assertEqual(self.read("docs/map/m.d2"), V2["docs/map/m.d2"])
        self.assertEqual(self.record()["commit"], self.v2)

    @unittest.skipIf(ROOT_USER, "root can read any file")
    def test_unreadable_file_is_a_clean_error(self):
        self.init_v1()
        path = os.path.join(self.target, "docs/x.md")
        os.chmod(path, 0)
        try:
            code, out, err = self.tool("--check")
        finally:
            os.chmod(path, 0o644)
        self.assertEqual(code, 1)
        self.assertNotIn("Traceback", err)

    def test_symlink_is_not_written_through(self):
        self.init_v1()
        outside = os.path.join(self.tmp, "outside.md")
        self.write_files(self.tmp, {"outside.md": V1["docs/x.md"]})
        os.remove(os.path.join(self.target, "docs/x.md"))
        os.symlink(outside, os.path.join(self.target, "docs/x.md"))
        self.commit(self.target, "link")
        code, out, err = self.tool()
        self.assertEqual(code, 3)
        with open(outside, encoding="utf-8") as f:
            self.assertEqual(f.read(), V1["docs/x.md"])
        self.assertEqual(self.record()["commit"], self.v1)

    def test_crlf_checkout(self):
        crlf = {p: t.replace("\n", "\r\n") for p, t in V1.items() if isinstance(t, str)}
        crlf["AGENTS.md"] = (V1["AGENTS.md"] + "- 사용자 규칙\n").replace("\n", "\r\n")
        self.init_v1(crlf)
        self.assertIn("docs/x.md", self.record()["files"])
        code, out, err = self.tool()
        self.assertEqual(code, 0, err)
        self.assertEqual(self.read_bytes("AGENTS.md"), (V2["AGENTS.md"] + "- 사용자 규칙\n").replace("\n", "\r\n").encode("utf-8"))
        self.assertEqual(self.read_bytes("docs/x.md"), V2["docs/x.md"].replace("\n", "\r\n").encode("utf-8"))

    def test_uncommitted_change_in_a_file_to_update_stops(self):
        self.init_v1()
        self.write_files(self.target, {"docs/x.md": V1["docs/x.md"] + "작업 중\n"})
        code, out, err = self.tool()
        self.assertEqual(code, 3)
        self.assertIn("docs/x.md", err)
        self.assertEqual(self.status().split(), ["M", "docs/x.md"])
        self.assertEqual(self.record()["commit"], self.v1)

    def test_uncommitted_change_elsewhere_is_fine(self):
        self.init_v1()
        self.write_files(self.target, {"docs/README.md": V1["docs/README.md"] + "작업 중\n"})
        code, out, err = self.tool()
        self.assertEqual(code, 0, err)
        self.assertEqual(self.read("docs/README.md"), V1["docs/README.md"] + "작업 중\n")

    def test_shallow_clone_rejected(self):
        self.init_v1()
        shallow = os.path.join(self.tmp, "shallow")
        self.git(self.tmp, "clone", "-q", "--depth", "1", "file://" + self.tpl, shallow)
        code, out, err = self.tool(template=shallow)
        self.assertEqual(code, 1)
        self.assertIn("얕은 clone", err)

    def test_downgrade_rejected(self):
        self.init_v1()
        self.assertEqual(self.tool()[0], 0)
        self.commit(self.target, "update")
        self.checkout("v1")
        before = self.read(".docs-template.json")
        self.assertEqual(self.tool("--check")[0], 3)
        self.assertEqual(self.tool()[0], 3)
        self.assertEqual(self.read(".docs-template.json"), before)
        self.assertEqual(self.status(), "")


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
        self.assert_every_change_reported(out, self.v1, self.v2)

    def test_deleted_template_file_the_project_edited_is_reported(self):
        self.adopt({"docs/old.md": "old\n- 프로젝트 줄\n"})
        self.checkout("v2")
        code, out, err = self.tool()
        self.assertEqual(code, 0, err)
        line = [l for l in out.splitlines() if l.startswith("removed\tdocs/old.md\t")]
        self.assertEqual(len(line), 1, out)
        self.assertIn("그대로 두었습니다", line[0])
        self.assertEqual(self.read("docs/old.md"), "old\n- 프로젝트 줄\n")
        self.assert_every_change_reported(out, self.v1, self.v2)

    def test_failed_write_at_any_file_without_record_changes_nothing(self):
        self.adopt({"AGENTS.md": V1["AGENTS.md"] + "- 사용자 규칙\n"})
        self.checkout("v2")
        self.assert_failed_writes_change_nothing()

    def test_edited_template_file_is_reported_not_merged(self):
        self.adopt({"docs/x.md": V1["docs/x.md"] + "프로젝트 내용\n"})
        self.checkout("v2")
        code, out, err = self.tool()
        self.assertEqual(code, 0, err)
        self.assertIn("untracked\tdocs/x.md", out)
        self.assertEqual(self.read("docs/x.md"), V1["docs/x.md"] + "프로젝트 내용\n")

    def test_project_owned_map_untouched(self):
        own = {"docs/map/m.d2": "own -> map\n", "docs/map/m.svg": "<svg>own</svg>\n", "docs/map/README.md": "# 지도\n"}
        self.adopt(own)
        self.checkout("v2")
        code, out, err = self.tool()
        self.assertEqual(code, 0, err)
        for p, text in own.items():
            self.assertEqual(self.read(p), text, p)
        self.assertFalse(self.exists("docs/map/z.md"))
        self.assertIn("new\tdocs/map/z.md", out)
        self.assertIn("untracked\tdocs/map/m.d2", out)

    def test_untagged_state_falls_back_to_commit(self):
        self.adopt(rev="v1.5")
        self.checkout("v2")
        code, out, err = self.tool()
        self.assertEqual(code, 0, err)
        self.assertIn("기준 {} (기록이 없어 파일로 찾은 기준) ->".format(self.v15[:7]), out)
        self.assertEqual(self.read(".github/s.sh"), V2[".github/s.sh"])

    def test_candidates_that_disagree_stop(self):
        # t2 (untagged) changes a copied file and AGENTS.md; t3 changes only AGENTS.md. A project adopted at t2 and
        # edited AGENTS.md, so its copied files match both t2 and t3, and the two give different results.
        agents = "# A\n\n- a\n- b\n- c\n- d\n- e\n"
        t2 = agents.replace("- a\n", "- a1\n")
        t3 = t2.replace("- e\n", "- e1\n")
        tpl, (c1, c2, c3) = self.template("tpl2", [{"AGENTS.md": agents, "docs/x.md": "x1\n"}, {"AGENTS.md": t2, "docs/x.md": "x2\n"},
                                                    {"AGENTS.md": t3}])
        self.git_init(self.target)
        self.write_files(self.target, {"AGENTS.md": t2.replace("# A\n\n", "# A\n\n- user\n"), "docs/x.md": "x2\n"})
        self.commit(self.target, "adopt t2")
        self.assertEqual(self.tool("--check", template=tpl)[0], 3)
        code, out, err = self.tool(template=tpl)
        self.assertEqual(code, 3)
        self.assertIn(c2[:7], err)
        self.assertIn(c3[:7], err)
        self.assertIn("AGENTS.md", err)
        self.assertEqual(self.status(), "")
        code, out, err = self.tool("--base", c2, template=tpl)
        self.assertEqual(code, 0, err)
        self.assertEqual(self.read("AGENTS.md"), t3.replace("# A\n\n", "# A\n\n- user\n"))

    def test_file_edited_back_to_an_older_version_is_not_trusted(self):
        # Applied at t2 without the map: the overview lost its map line and now equals t1. Picking t1 would put the
        # line back, so the update stops instead of writing it.
        ov1 = "# 개요\n\n- 구조\n"
        ov2 = ov1 + "- [지도](map.svg)\n"
        a1 = "# A\n\n- a\n- b\n- c\n"
        a2 = a1 + "- 지도 규칙\n"
        a3 = a2.replace("- a\n", "- a3\n")
        ov = "docs/architecture/overview.md"
        tpl, (c1, c2, c3) = self.template("tpl3", [{"AGENTS.md": a1, ov: ov1, "docs/x.md": "x\n"}, {"AGENTS.md": a2, ov: ov2},
                                                    {"AGENTS.md": a3}])
        self.git_init(self.target)
        self.write_files(self.target, {"AGENTS.md": "- user\n" + a2.replace("- 지도 규칙\n", ""), ov: ov1, "docs/x.md": "x\n"})
        self.commit(self.target, "adopt t2 without the map")
        code, out, err = self.tool(template=tpl)
        self.assertEqual(code, 3)
        self.assertIn(ov, err)
        self.assertEqual(self.status(), "")
        code, out, err = self.tool("--base", c2, template=tpl)
        self.assertEqual(code, 0, err)
        self.assertEqual(self.read(ov), ov1)
        self.assertEqual(self.read("AGENTS.md"), "- user\n" + a3.replace("- 지도 규칙\n", ""))

    def test_adapted_files_never_pick_a_version(self):
        # Applied at t2 without the map: every ADAPTED file lost its map line and is now byte-identical to t1.
        # The files cannot tell t1 from t2, so the update stops instead of putting the map lines back.
        a1 = "# A\n\n- a\n- b\n- c\n"
        ov1 = "# 개요\n\n- 구조\n"
        ov = "docs/architecture/overview.md"
        a2, ov2 = a1 + "- 지도 규칙\n", ov1 + "- [지도](map.svg)\n"
        a3 = a2.replace("- a\n", "- a3\n")
        tpl, (c1, c2, c3) = self.template("tpl4", [{"AGENTS.md": a1, ov: ov1, "docs/x.md": "x\n"}, {"AGENTS.md": a2, ov: ov2},
                                                    {"AGENTS.md": a3, "docs/x.md": "x3\n"}])
        self.git_init(self.target)
        self.write_files(self.target, {"AGENTS.md": a1, ov: ov1, "docs/x.md": "x\n"})
        self.commit(self.target, "adopt t2 without the map")
        self.assertEqual(self.tool("--check", template=tpl)[0], 3)
        code, out, err = self.tool(template=tpl)
        self.assertEqual(code, 3)
        self.assertIn("AGENTS.md", err)
        self.assertEqual(self.status(), "")
        code, out, err = self.tool("--base", c2, template=tpl)
        self.assertEqual(code, 0, err)
        self.assertNotIn("지도", self.read("AGENTS.md"))
        self.assertNotIn("지도", self.read(ov))

    def test_candidates_leaving_different_base_text_stop(self):
        # Both candidates give the same bytes and a conflict, but the conflict would be compared with a different
        # base next time: t1 would put the removed map line back once the project takes the template text.
        a1 = "# A\n\n- a\n- b\n- c\n- d\n"
        a2 = a1.replace("- c\n", "- c\n- map\n")
        a3 = a2.replace("- b\n", "- b3\n")
        tpl, (c1, c2, c3) = self.template("tpl6", [{"AGENTS.md": a1, "docs/x.md": "x\n"}, {"AGENTS.md": a2},
                                                    {"AGENTS.md": a3, "docs/x.md": "x3\n"}])
        self.git_init(self.target)
        self.write_files(self.target, {"AGENTS.md": a1.replace("- c\n", "- c (team)\n"), "docs/x.md": "x\n"})
        self.commit(self.target, "adopt t2, drop the map line, edit c")
        code, out, err = self.tool(template=tpl)
        self.assertEqual(code, 3)
        self.assertIn("AGENTS.md", err)
        self.assertEqual(self.status(), "")

    def test_candidates_reporting_different_lines_stop(self):
        # t3 reverts docs/p.md to its t1 text. From t1 nothing changed; from t2 the template changed it.
        tpl, (c1, c2, c3) = self.template("tpl7", [{"AGENTS.md": "# A\n", "docs/x.md": "x\n", "docs/p.md": "p1\n"}, {"docs/p.md": "p2\n"},
                                                    {"docs/p.md": "p1\n", "docs/x.md": "x3\n"}])
        self.git_init(self.target)
        self.write_files(self.target, {"AGENTS.md": "# A\n", "docs/x.md": "x\n", "docs/p.md": "p2\n- 프로젝트 내용\n"})
        self.commit(self.target, "adopt t2, edit p")
        code, out, err = self.tool(template=tpl)
        self.assertEqual(code, 3)
        self.assertIn("docs/p.md", err)
        code, out, err = self.tool("--base", c2, template=tpl)
        self.assertEqual(code, 0, err)
        self.assertIn("untracked\tdocs/p.md", out)

    def test_edited_template_forms_are_not_called_unapplied(self):
        self.git_init(self.target)
        self.write_files(self.target, {"AGENTS.md": "# 작업 지침\n", "docs/adr/_template.md": "# ADR 양식(수정함)\n"})
        self.commit(self.target, "applied long ago, everything edited")
        self.checkout("v2")
        code, out, err = self.tool("--check")
        self.assertEqual(code, 3)
        self.assertIn("docs/adr/_template.md", err)
        self.assertEqual(self.tool()[0], 3)

    def test_candidates_that_agree_go_on(self):
        a1 = "# A\n\n- a\n- b\n- c\n"
        a3 = a1.replace("- a\n", "- a3\n")
        tpl, (c1, c2, c3) = self.template("tpl5", [{"AGENTS.md": a1, "docs/x.md": "x\n", "docs/e.md": "e1\n"}, {"docs/e.md": "e2\n"},
                                                    {"AGENTS.md": a3, "docs/x.md": "x3\n"}])
        self.git_init(self.target)
        self.write_files(self.target, {"AGENTS.md": "- user\n" + a1, "docs/x.md": "x\n"})
        self.commit(self.target, "adopt without e.md")
        code, out, err = self.tool(template=tpl)
        self.assertEqual(code, 0, err)
        self.assertIn("후보 2개", out)
        self.assertIn("new\tdocs/e.md", out)
        self.assertEqual(self.read("AGENTS.md"), "- user\n" + a3)
        self.assertEqual(self.read("docs/x.md"), "x3\n")
        self.assert_every_change_reported(out, c1, c3, tpl)
        self.assert_every_change_reported(out, c2, c3, tpl)

    def test_unfinished_apply_lists_the_missing_files(self):
        self.adopt({".github/s.sh": None})
        self.checkout("v2")
        code, out, err = self.tool()
        self.assertEqual(code, 0, err)
        self.assertIn("new\t.github/s.sh", out)
        self.assertIn("new\tdocs/map/z.md", out)
        self.assertNotIn("added\t", out)

    def test_missing_merge_target_without_record_stops(self):
        self.adopt({"CLAUDE.md": None})
        self.checkout("v2")
        code, out, err = self.tool()
        self.assertEqual(code, 3)
        self.assertIn("CLAUDE.md", err)
        self.assertIn("--map", err)
        self.assertIn("--init", err)
        self.assertEqual(self.status(), "")

    def test_merge_target_missing_in_some_candidates_stops_with_them(self):
        tpl, (c1, c2, c3) = self.template("tplmt", [{"AGENTS.md": "# A\n", "docs/x.md": "x\n"}, {"docs/README.md": "# 문서\n"},
                                                    {"docs/x.md": "x3\n"}])
        self.git_init(self.target)
        self.write_files(self.target, {"AGENTS.md": "# A\n", "docs/x.md": "x\n"})
        self.commit(self.target, "adopt t1, or t2 without the table of contents")
        code, out, err = self.tool(template=tpl)
        self.assertEqual(code, 3)
        self.assertIn("결과가 달라지는 파일: docs/README.md.", err)
        self.assertIn(c1[:7], err)
        self.assertIn(c2[:7], err)
        self.assertEqual(self.status(), "")
        code, out, err = self.tool("--base", c1, template=tpl)
        self.assertEqual(code, 0, err)
        self.assertIn("new\tdocs/README.md", out)
        self.assertEqual(self.read("docs/x.md"), "x3\n")

    def test_map_leaves_out_candidates_without_the_mapped_file(self):
        g1, g2 = "# 안내\n\n- a\n- b\n", "# 안내\n\n- a\n- b2\n"
        tpl, (c1, c2, c3) = self.template("tplmap", [{"AGENTS.md": "# A\n", "CLAUDE.md": "@AGENTS.md\n", "docs/x.md": "x\n"},
                                                     {"docs/guide.md": g1}, {"docs/guide.md": g2, "docs/x.md": "x3\n"}])
        self.git_init(self.target)
        self.write_files(self.target, {"AGENTS.md": "# A\n", "CLAUDE.md": "@AGENTS.md\n", "docs/x.md": "x\n", "docs/ours.md": "우리 안내\n\n" + g1})
        self.commit(self.target, "adopt t2, guide merged into docs/ours.md")
        code, out, err = self.tool("--map", "docs/guide.md=docs/ours.md", template=tpl)
        self.assertEqual(code, 0, err)
        self.assertIn("기준 " + c2[:7], out)
        self.assertEqual(self.read("docs/ours.md"), "우리 안내\n\n" + g2)
        self.assertEqual(self.read("docs/x.md"), "x3\n")
        self.assertEqual(self.record()["files"]["docs/guide.md"], ["docs/ours.md"])
        self.assertFalse(self.exists("docs/guide.md"))
        self.assert_every_change_reported(out, c2, c3, tpl)

    def test_update_right_after_the_apply_asks_for_init(self):
        # Applied v2, with the table of contents merged into docs/index.md, and ran --map without --init.
        self.git_init(self.target)
        tree = dict(V1)
        tree.update(V15)
        tree.update(V2)
        tree = dict((p, t) for p, t in tree.items() if t is not None and p != "docs/README.md")
        tree["docs/index.md"] = "우리 목차\n\n" + V1["docs/README.md"]
        self.write_files(self.target, tree)
        self.checkout("v2")
        code, out, err = self.tool("--map", "docs/README.md=docs/index.md")
        self.assertEqual(code, 1)
        self.assertIn("--init", err)
        self.assertFalse(self.exists(".docs-template.json"))
        code, out, err = self.tool("--base", "v2", "--map", "docs/README.md=docs/index.md")
        self.assertEqual(code, 1)
        self.assertIn("--init", err)
        code, out, err = self.tool("--init", "--map", "docs/README.md=docs/index.md")
        self.assertEqual(code, 0, err)
        self.assertEqual(self.record()["files"]["docs/README.md"], ["docs/index.md"])

    def test_skill_without_record_stays_new(self):
        tpl, (c1, c2) = self.template("tplnorec", [{"AGENTS.md": "# A\n", "docs/x.md": "x\n"}, {"docs/x.md": "x2\n", SKILL: "s\n"}])
        self.git_init(self.target)
        self.write_files(self.target, {"AGENTS.md": "# A\n", "docs/x.md": "x\n"})
        self.commit(self.target, "adopt c1")
        self.git(tpl, "checkout", "-q", c2)
        code, out, err = self.tool(template=tpl)
        self.assertEqual(code, 0, err)
        self.assertIn("updated\tdocs/x.md", out)
        self.assertIn("new\t" + SKILL + "\t", out)
        self.assertFalse(self.exists(SKILL))
        self.assertNotIn(SKILL, self.record()["files"])

    def test_nothing_to_merge_names_template_files_the_project_lacks(self):
        # Applied before the skill existed, no record: the head differs only by the skill, so the update asks for --init,
        # which records only what the project has. The stop message names the skill so it is not lost.
        tpl, (c1, c2) = self.template("tplinit", [{"AGENTS.md": "# A\n", "docs/x.md": "x\n"}, {SKILL: "skill\n"}])
        self.git_init(self.target)
        self.write_files(self.target, {"AGENTS.md": "# A\n", "docs/x.md": "x\n"})
        self.commit(self.target, "adopt c1")
        self.git(tpl, "checkout", "-q", c2)
        before = self.snapshot(self.target)
        code, out, err = self.tool(template=tpl)
        self.assertEqual(code, 1, out + err)
        self.assertIn("--init", err)
        self.assertIn("대상에 없는 템플릿 파일: " + SKILL + ".", err)
        self.assertEqual(self.snapshot(self.target), before)

    def test_nothing_to_merge_without_record_is_still_applied(self):
        self.git_init(self.target)
        tree = dict(V1)
        tree.update(V15)
        tree.update(V2)
        self.write_files(self.target, dict((p, t) for p, t in tree.items() if t is not None))
        self.commit(self.target, "adopt v2")
        self.checkout("v2")
        code, out, err = self.tool("--check")
        self.assertEqual(code, 0, err)
        self.assertIn("v2", out)
        code, out, err = self.tool()
        self.assertEqual(code, 1)
        self.assertIn("--init", err)
        self.assertEqual(self.status(), "")

    def test_map_without_record_merges_from_the_applied_version(self):
        # The apply merged the template's table of contents into docs/index.md.
        toc1 = "# 문서\n\n- a\n- b\n"
        toc2 = toc1 + "- c\n"
        tpl, (c1, c2) = self.template("tplidx", [{"AGENTS.md": "# A\n", "CLAUDE.md": "@AGENTS.md\n", "docs/README.md": toc1, "docs/x.md": "x\n"},
                                                 {"docs/README.md": toc2, "docs/x.md": "x2\n"}])
        self.git_init(self.target)
        self.write_files(self.target, {"AGENTS.md": "# A\n", "CLAUDE.md": "@AGENTS.md\n", "docs/index.md": "우리 목차\n\n" + toc1, "docs/x.md": "x\n"})
        self.commit(self.target, "adopt t1, table of contents in docs/index.md")
        code, out, err = self.tool(template=tpl)
        self.assertEqual(code, 3)
        self.assertIn("docs/README.md", err)
        code, out, err = self.tool("--map", "docs/README.md=docs/index.md", template=tpl)
        self.assertEqual(code, 0, err)
        self.assertEqual(self.read("docs/index.md"), "우리 목차\n\n" + toc2)
        self.assertEqual(self.record()["files"]["docs/README.md"], ["docs/index.md"])
        self.assertFalse(self.exists("docs/README.md"))

    @unittest.skipIf(ROOT_USER, "root can write into a read-only folder")
    def test_failed_write_without_record_then_rerun(self):
        self.adopt()
        self.checkout("v2")
        folder = os.path.join(self.target, "docs/map")
        os.chmod(folder, 0o555)
        try:
            code, out, err = self.tool()
        finally:
            os.chmod(folder, 0o755)
        self.assertEqual(code, 1)
        self.assertIn("되돌렸", err)
        self.assertFalse(self.exists(".docs-template.json"))
        self.assertEqual(self.status(), "")
        code, out, err = self.tool()
        self.assertEqual(code, 0, err)
        self.assertEqual(self.record()["commit"], self.v2)
        self.assertEqual(self.read("docs/map/m.d2"), V2["docs/map/m.d2"])
        self.assertEqual(self.read("AGENTS.md"), V2["AGENTS.md"])

    def test_candidates_comparing_untracked_files_with_different_text_stop(self):
        tpl, (c1, c2, c3) = self.template("tpl8", [{"AGENTS.md": "# A\n", "docs/x.md": "x\n", "docs/p.md": "p1\n"}, {"docs/p.md": "p2\n"},
                                                    {"docs/p.md": "p3\n", "docs/x.md": "x3\n"}])
        self.git_init(self.target)
        self.write_files(self.target, {"AGENTS.md": "# A\n", "docs/x.md": "x\n", "docs/p.md": "p2\n- 프로젝트 내용\n"})
        self.commit(self.target, "adopt t2, edit p")
        code, out, err = self.tool(template=tpl)
        self.assertEqual(code, 3)
        self.assertIn("docs/p.md", err)

    def test_nothing_found_changes_nothing(self):
        self.git_init(self.target)
        self.write_files(self.target, {"AGENTS.md": "# 작업 지침\n\n- 우리 규칙\n", "CLAUDE.md": "@AGENTS.md\n",
                                       "docs/README.md": "# 문서\n"})
        self.commit(self.target, "own")
        self.checkout("v2")
        self.assertEqual(self.tool("--check")[0], 2)
        code, out, err = self.tool()
        self.assertEqual(code, 2)
        self.assertEqual(self.status(), "")

    def test_mixed_versions_change_nothing(self):
        self.adopt({"docs/x.md": V2["docs/x.md"]})
        self.checkout("v2")
        self.assertEqual(self.tool("--check")[0], 3)
        code, out, err = self.tool()
        self.assertEqual(code, 3)
        self.assertEqual(self.status(), "")

    def test_base_option(self):
        self.adopt({p: "edited\n" for p in V1 if p not in ("CLAUDE.md",)})
        self.checkout("v2")
        self.assertEqual(self.tool()[0], 2)
        code, out, err = self.tool("--base", "v1")
        self.assertEqual(code, 0, err)
        self.assertIn("기준 v1 (", out)
        self.assertIn("conflict\tAGENTS.md", out)

    def test_check_reports_without_changing(self):
        self.adopt()
        self.checkout("v2")
        code, out, err = self.tool("--check")
        self.assertEqual(code, 0, err)
        self.assertIn("v1", out)
        self.assertEqual(self.status(), "")


if __name__ == "__main__":
    unittest.main()
