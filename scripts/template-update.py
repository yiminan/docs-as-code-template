#!/usr/bin/env python3
"""Record and update the docs-as-code template in a project that uses it.

Run from the root of the project, with a full-history clone of the template
checked out at the version you want:

  python3 <clone>/scripts/template-update.py --check
      Is the template already applied here? Changes nothing.
  python3 <clone>/scripts/template-update.py --init [--map PATH=TARGET]...
      Right after applying the template: write .docs-template.json.
  python3 <clone>/scripts/template-update.py [--base REV] [--map PATH=TARGET]...
      Bring the template files up to the clone's HEAD. Without a record,
      --map names template files the apply merged into another path.
  python3 <clone>/scripts/template-update.py --map PATH=TARGET...
      With a record, after an update: record template files brought in by hand.

Update output lines start with: updated, added, conflict, untracked, kept,
new, removed, missing. Exit codes: 0 done; 1 error (nothing changed: a failed
write puts back the files already written, and says which ones it could not);
2 no template files found, the template is not applied here (nothing
changed); 3 stopped, a person has to decide (nothing changed).

Without a record, the applied version is found from the project's files.
Usually several versions fit; the update goes on only when every one of them
gives the same result, and otherwise stops (3) and lists them.
"""
import argparse
import hashlib
import json
import os
import posixpath
import shlex
import subprocess
import sys
import tempfile

RECORD = ".docs-template.json"
SKILL_DIR = ".claude/skills/docs-template-update/"
SCOPE = ["AGENTS.md", "CLAUDE.md", "docs", ".github", SKILL_DIR.rstrip("/")]
# Files that an existing project merges template text into instead of copying.
MERGE_TARGETS = ["AGENTS.md", "CLAUDE.md", "docs/README.md", ".github/pull_request_template.md"]
# Files the apply procedure tells agents to edit (links, map mentions). An edited one can end up byte-identical to an
# older template version, so it proves nothing about the version. A project's own CLAUDE.md is often just "@AGENTS.md".
ADAPTED = MERGE_TARGETS + ["docs/architecture/overview.md", "docs/architecture/service-flow/README.md", "docs/features/_template.md"]
OVERRIDE = "AGENTS.override.md"
# Paths only this template uses. README "적용 절차" also uses them when python3 is missing.
MARKERS = ["docs/features/_template.md", "docs/adr/_template.md"]
MAP_DIR = "docs/architecture/service-flow/"
PAIR_EXT = {".d2": ".svg", ".svg": ".d2"}
NOT_ADOPTED, STOPPED = 2, 3


class Stop(Exception):
    """Nothing was changed. code 2: template not applied here; code 3: a person has to decide; code 1: usage error."""

    def __init__(self, message, code=STOPPED):
        Exception.__init__(self, message)
        self.code = code


def run(args, cwd, data=None):
    r = subprocess.run(args, cwd=cwd, input=data, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if r.returncode != 0:
        raise RuntimeError("{} failed: {}".format(" ".join(args), r.stderr.decode("utf-8", "replace").strip()))
    return r.stdout


def is_binary(data):
    return b"\0" in data[:8000]


class Template:
    def __init__(self, path):
        self.path = path
        self._trees = {}
        self._blobs = {}
        self._state_tags = {}
        self._url = False
        try:
            fmt = run(["git", "rev-parse", "--show-object-format"], path).decode().strip()
        except RuntimeError:
            fmt = "sha1"
        self.hash_name = "sha256" if fmt == "sha256" else "sha1"

    def git(self, *args):
        return run(["git"] + list(args), self.path)

    def commit(self, rev):
        try:
            return self.git("rev-parse", "--verify", "-q", rev + "^{commit}").decode().strip()
        except RuntimeError:
            return None

    def tree(self, commit):
        """Map of template path -> blob id for the apply scope at a commit."""
        if commit not in self._trees:
            out = self.git("ls-tree", "-r", "-z", commit, "--", *SCOPE).decode("utf-8")
            t = {}
            for entry in out.split("\0"):
                if not entry:
                    continue
                meta, path = entry.split("\t", 1)
                mode, kind, blob = meta.split()
                if kind == "blob":
                    t[path] = blob
            self._trees[commit] = t
        return self._trees[commit]

    def blob(self, commit, path):
        return self.tree(commit).get(path)

    def read(self, blob):
        if blob not in self._blobs:
            self._blobs[blob] = self.git("cat-file", "blob", blob)
        return self._blobs[blob]

    def version(self, commit):
        tags = self.git("tag", "--points-at", commit, "--sort=-v:refname", "-l", "v*").decode().split()
        return tags[0] if tags else None

    def states(self, head):
        """Commits that changed the apply scope, oldest first."""
        return self.git("rev-list", "--topo-order", "--reverse", head, "--", *SCOPE).decode().split()

    def state_tags(self, head):
        """Map of scope state commit -> tags whose apply scope is that state."""
        if head not in self._state_tags:
            out = {}
            for tag in self.git("tag", "--merged", head, "--sort=v:refname", "-l", "v*").decode().split():
                s = self.git("rev-list", "-1", tag, "--", *SCOPE).decode().strip()
                if s:
                    out.setdefault(s, []).append(tag)
            self._state_tags[head] = out
        return self._state_tags[head]

    def label(self, commit, head=None):
        """The commit with its tags; with head, also the tags of later commits that left the apply scope as it is."""
        tags = self.git("tag", "--points-at", commit, "--sort=v:refname", "-l", "v*").decode().split()
        if head:
            tags += [t for t in self.state_tags(head).get(commit, []) if t not in tags]
        return "{} ({})".format(", ".join(tags), commit[:7]) if tags else commit[:7]

    def url(self):
        if self._url is False:
            try:
                u = self.git("remote", "get-url", "origin").decode().strip()
            except RuntimeError:
                u = None
            if u and u.startswith("git@github.com:"):
                u = "https://github.com/" + u[len("git@github.com:"):]
            self._url = u[:-4] if u and u.endswith(".git") else u
        return self._url

    def hash_bytes(self, data):
        h = hashlib.new(self.hash_name)
        h.update(b"blob %d\0" % len(data))
        h.update(data)
        return h.hexdigest()


class Target:
    def __init__(self, root, tpl):
        self.root = root
        self.tpl = tpl

    def abs(self, path):
        return os.path.join(self.root, *path.split("/"))

    def exists(self, path):
        return os.path.isfile(self.abs(path))

    def read(self, path):
        with open(self.abs(path), "rb") as f:
            return f.read()

    def write(self, path, data):
        """Write through a temporary file in the same folder, so a failed write leaves the old file whole."""
        p = self.abs(path)
        d = os.path.dirname(p)
        os.makedirs(d, exist_ok=True)
        if os.path.exists(p):
            mode = os.stat(p).st_mode & 0o7777
        else:
            umask = os.umask(0)
            os.umask(umask)
            mode = 0o666 & ~umask
        fd, tmp = tempfile.mkstemp(dir=d, prefix=".template-update-")
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(data)
            os.chmod(tmp, mode)
            os.replace(tmp, p)
        except BaseException:
            if os.path.exists(tmp):
                os.remove(tmp)
            raise

    def hashes(self, path):
        """Blob ids of the file as it is and with CRLF line ends turned into LF (core.autocrlf checkouts)."""
        if not self.exists(path):
            return set()
        data = self.read(path)
        out = {self.tpl.hash_bytes(data)}
        if b"\r\n" in data:
            out.add(self.tpl.hash_bytes(data.replace(b"\r\n", b"\n")))
        return out

    def created_since_head(self, path):
        """True when the project's last commit does not have the file (the apply created it), and in a project without commits."""
        r = subprocess.run(["git", "rev-parse", "-q", "--verify", "HEAD"], cwd=self.root, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if r.returncode != 0:
            return True
        r = subprocess.run(["git", "cat-file", "-e", "HEAD:" + path], cwd=self.root, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        return r.returncode != 0

    def first_added(self, paths):
        """Date (YYYY-MM-DD) of the oldest commit that added one of the paths, or None."""
        try:
            out = run(["git", "log", "--diff-filter=A", "--format=%cs", "--"] + list(paths), self.root).decode().split()
        except RuntimeError:
            return None
        return out[-1] if out else None

    def check_writable(self, path):
        """Refuse a symbolic link and a path that resolves outside the project."""
        p = self.abs(path)
        root = os.path.realpath(self.root)
        if os.path.islink(p) or not os.path.realpath(p).startswith(root + os.sep):
            raise Stop("{}이 심볼릭 링크이거나 저장소 밖을 가리켜 바꾸지 않았습니다. 사람이 확인해야 합니다.".format(path))
        if os.path.exists(p) and not os.access(p, os.W_OK):
            raise Stop("{}에 쓰기 권한이 없어 업데이트하지 않았습니다.".format(path), 1)

    def dirty(self, paths):
        if not paths:
            return []
        out = run(["git", "-c", "core.quotePath=false", "status", "--porcelain", "--"] + sorted(paths), self.root).decode("utf-8")
        return [line[3:] for line in out.splitlines() if line.strip()]


def safe_path(path):
    p = posixpath.normpath(path.replace("\\", "/"))
    if p in (".", "..") or p.startswith("../") or posixpath.isabs(p) or (len(p) > 1 and p[1] == ":"):
        raise Stop("저장소 루트 안의 상대 경로가 아닙니다: " + path, 1)
    return p


def check_one_source(files):
    seen = {}
    for p, targets in files.items():
        for t in targets:
            if t in seen and seen[t] != p:
                raise Stop("대상 파일 {}에 템플릿 파일 {}과 {}을 함께 기록할 수 없습니다. 대상 파일 하나에는 템플릿 파일 하나만 기록합니다.".format(t, seen[t], p))
            seen[t] = p


def known_blobs(tpl, head):
    """Map of template path -> {blob: [state commits]} over the whole history."""
    known = {}
    for c in tpl.states(head):
        for path, blob in tpl.tree(c).items():
            known.setdefault(path, {}).setdefault(blob, []).append(c)
    return known


def infer_files(tpl, target, commit):
    """Template paths the project took at a version: byte-identical files and the merge targets it has."""
    files = {}
    for p, blob in sorted(tpl.tree(commit).items()):
        if blob in target.hashes(p) or (p in MERGE_TARGETS and target.exists(p)):
            files[p] = [p]
    agents = files.get("AGENTS.md")
    if agents and target.exists(OVERRIDE):
        bullets = set(line for line in tpl.read(tpl.blob(commit, "AGENTS.md")).decode("utf-8", "replace").splitlines()
                      if line.startswith("- "))
        override = target.read(OVERRIDE).decode("utf-8", "replace").replace("\r\n", "\n").splitlines()
        if any(line in bullets for line in override):
            agents.append(OVERRIDE)
    return files


def candidates(tpl, target, head, known):
    """Template states the project may have applied, oldest first, and the files that were compared.

    A candidate agrees with every non-ADAPTED project file that is byte-identical to some template version. Those files
    rarely change, so several states usually remain; prepare() goes on only when every candidate gives the same result.
    ADAPTED files never pick a candidate: an apply that left out the map removes the map sentences, and the edited
    files can then be byte-identical to an older version, even all of them at once.
    """
    order = {c: i for i, c in enumerate(tpl.states(head))}
    cands, matched = None, []
    for path in sorted(known):
        if path in ADAPTED:
            continue
        hs = target.hashes(path)
        s = set()
        for blob, commits in known[path].items():
            if blob in hs:
                s.update(commits)
        if not s:
            continue
        matched.append(path)
        cands = s if cands is None else cands & s
    if cands is None:
        marks = [p for p in MARKERS if target.exists(p)]
        if marks:
            raise Stop("템플릿 양식 경로({})에 파일이 있지만 어느 템플릿 버전과도 바이트가 같은 파일이 없어, 템플릿을 적용한 프로젝트인지 정하지 못했습니다. "
                       "사용자가 확인해야 합니다. 적용한 프로젝트라면 사용자가 알려 준 버전으로 업데이트를 --base <태그 또는 커밋>과 함께 실행하고, "
                       "적용하지 않은 프로젝트라면 적용 절차를 따릅니다.".format(", ".join(marks)))
        raise Stop("템플릿의 어느 버전과도 바이트가 같은 파일이 없습니다. 이 프로젝트에는 템플릿이 적용되지 않은 것으로 봅니다.", NOT_ADOPTED)
    if not cands:
        raise Stop("파일마다 서로 다른 템플릿 버전과 같아서 기준 버전을 하나로 정하지 못했습니다(비교한 파일: {}). "
                   "사용자가 적용한 버전을 알려 주면 업데이트를 --base <태그 또는 커밋>과 함께 실행합니다.".format(", ".join(matched)))
    return sorted(cands, key=lambda c: order[c]), matched


def parse_maps(items):
    maps = {}
    for item in items:
        if "=" not in item:
            raise Stop("--map은 <템플릿 경로>=<대상 경로> 형식입니다: " + item, 1)
        p, t = item.split("=", 1)
        p, t = safe_path(p), safe_path(t)
        maps.setdefault(p, [])
        if t not in maps[p]:
            maps[p].append(t)
    return maps


def record_bytes(record):
    out = {"template": record.get("template"), "version": record.get("version"), "commit": record["commit"],
           "files": {p: record["files"][p] for p in sorted(record["files"])}}
    if record.get("behind"):
        out["behind"] = {t: record["behind"][t] for t in sorted(record["behind"])}
    return (json.dumps(out, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def read_record(target):
    try:
        rec = json.loads(target.read(RECORD).decode("utf-8-sig"))
        if not isinstance(rec, dict) or not isinstance(rec.get("commit"), str) or not isinstance(rec.get("files"), dict):
            raise ValueError("commit과 files가 필요합니다")
        files = {}
        for p, t in rec["files"].items():
            ts = [t] if isinstance(t, str) else t
            if not isinstance(ts, list) or not ts or not all(isinstance(x, str) for x in ts):
                raise ValueError("files의 {} 값".format(p))
            files[safe_path(p)] = [safe_path(x) for x in ts]
        behind = rec.get("behind") or {}
        if not isinstance(behind, dict) or not all(isinstance(v, str) for v in behind.values()):
            raise ValueError("behind")
        rec["files"] = files
        rec["behind"] = {safe_path(t): c for t, c in behind.items()}
        check_one_source(files)
        return rec
    except (ValueError, KeyError, TypeError, AttributeError) as e:
        raise Stop("{}을 읽지 못했습니다({}). 사람이 기록을 고쳐야 합니다.".format(RECORD, e))


def resolve(tpl, rev, what, code=STOPPED):
    c = tpl.commit(rev)
    if c is None:
        hint = ""
        if what == "기록된 커밋":
            hint = " clone이 맞는데도 같은 오류가 나면 템플릿 이력에서 사라진 커밋이므로 사용자가 확인해야 합니다."
        raise Stop("{} {}을 템플릿 clone에서 찾지 못했습니다. 같은 저장소를 --depth 없이 clone했는지 확인합니다.{}".format(what, rev, hint), code)
    return c


def check_ancestry(tpl, commits, head):
    for c in set(commits):
        r = subprocess.run(["git", "merge-base", "--is-ancestor", c, head], cwd=tpl.path)
        if r.returncode != 0:
            raise Stop("기준 커밋 {}이 새 버전 {}보다 앞선 커밋이 아닙니다. 새 버전이 기준보다 오래됐거나 다른 저장소입니다.".format(c[:7], head[:7]))


def merge(tpl, current, old_blob, new_blob, label):
    """3-way merge of a template change into project text (LF). Returns merged bytes and conflict count."""
    with tempfile.TemporaryDirectory() as d:
        names = []
        for name, data in (("current", current), ("base", tpl.read(old_blob)), ("new", tpl.read(new_blob))):
            p = os.path.join(d, name)
            with open(p, "wb") as f:
                f.write(data)
            names.append(p)
        cmd = ["git", "merge-file", "-p", "-L", label, "-L", "template (old)", "-L", "template (new)"] + names
        r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if r.returncode == 0:
            return r.stdout, 0
        if not 0 < r.returncode < 128:
            raise RuntimeError("git merge-file failed for {}: {}".format(label, r.stderr.decode("utf-8", "replace").strip()))
        conflicts = r.returncode
        r = subprocess.run(cmd[:3] + ["--ours"] + cmd[3:], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if r.returncode != 0:
            raise RuntimeError("git merge-file --ours failed for {}".format(label))
        return r.stdout, conflicts


def plan(tpl, target, rec, head, recorded):
    """The update from rec to head, without writing anything.

    recorded: rec is the saved record. Otherwise rec was rebuilt from the project's files, and every template file
    the project does not have is reported as new, because nothing says whether the apply left it out on purpose.
    """
    files, behind = rec["files"], dict(rec["behind"])
    lines, writes, new_files = [], {}, {}
    diff_cmd = "git -C {} diff {} {} -- {}"

    def base_of(t):
        return behind.get(t, rec["commit"])

    def pair_ok(p, t):
        """The other file of a .d2/.svg pair is absent or still the template's (old or new) text."""
        ext = os.path.splitext(p)[1]
        sib = p[: -len(ext)] + PAIR_EXT[ext]
        st = t[: -len(ext)] + PAIR_EXT[ext]
        if not target.exists(st):
            return True
        b = base_of(st)
        return bool(target.hashes(st) & set([tpl.blob(b, sib), tpl.blob(head, sib)]))

    for p in sorted(files):
        keep = []
        for t in files[p]:
            b = base_of(t)
            old_blob, new_blob = tpl.blob(b, p), tpl.blob(head, p)
            if b == head or old_blob == new_blob:
                behind.pop(t, None)
                keep.append(t)
                continue
            if new_blob is None:
                lines.append("removed\t{}\t(새 버전 템플릿에 {}이 없습니다. 파일은 그대로 두고 기록에서 뺐습니다)".format(t, p))
                behind.pop(t, None)
                continue
            if not target.exists(t):
                lines.append("missing\t{}\t(기록된 파일이 없습니다. 기록에서 뺐습니다)".format(t))
                behind.pop(t, None)
                continue
            keep.append(t)
            hs = target.hashes(t)
            if new_blob in hs:
                behind.pop(t, None)
                continue
            show = diff_cmd.format(shlex.quote(tpl.path), b[:7], head[:7], shlex.quote(p))
            if old_blob is None:
                behind[t] = b
                lines.append("conflict\t{}\t(기준 {}에 {}이 없어 병합하지 못했습니다. 템플릿 변경: {})".format(t, b[:7], p, show))
                continue
            data = target.read(t)
            crlf = b"\r\n" in data and b"\r\n" not in tpl.read(new_blob)
            ext = os.path.splitext(p)[1]
            if old_blob in hs:
                if ext in PAIR_EXT and not pair_ok(p, t):
                    lines.append("kept\t{}\t(짝인 그림 원본이나 SVG를 프로젝트에서 바꿔 템플릿 그림으로 바꾸지 않았습니다)".format(t))
                    behind.pop(t, None)
                    continue
                new = tpl.read(new_blob)
                writes[t] = new.replace(b"\n", b"\r\n") if crlf else new
                behind.pop(t, None)
                lines.append("updated\t{}".format(t))
                continue
            if ext in PAIR_EXT:
                lines.append("kept\t{}\t(프로젝트가 바꾼 그림 원본이나 SVG라 템플릿 그림으로 바꾸지 않았습니다)".format(t))
                behind.pop(t, None)
                continue
            if is_binary(data) or is_binary(tpl.read(old_blob)) or is_binary(tpl.read(new_blob)):
                behind[t] = b
                lines.append("conflict\t{}\t(프로젝트가 바꾼 바이너리 파일이라 병합하지 않았습니다. 템플릿 변경: {})".format(t, show))
                continue
            merged, conflicts = merge(tpl, data.replace(b"\r\n", b"\n") if crlf else data, old_blob, new_blob, t)
            if crlf:
                merged = merged.replace(b"\n", b"\r\n")
            if merged != data:
                writes[t] = merged
            if conflicts:
                behind[t] = b
                lines.append("conflict\t{}\t(겹친 {}곳은 프로젝트 내용을 그대로 두고 나머지 변경만 반영했습니다. 템플릿 변경: {})".format(t, conflicts, show))
            else:
                behind.pop(t, None)
                if merged != data:
                    lines.append("updated\t{}".format(t))
        if keep:
            new_files[p] = keep

    base_tree, head_tree = tpl.tree(rec["commit"]), tpl.tree(head)
    imported_dirs = set()
    for p, ts in new_files.items():
        for t in ts:
            if posixpath.dirname(t) == posixpath.dirname(p) and target.exists(t):
                imported_dirs.add(posixpath.dirname(p))
    # The update skill comes in by itself when the base had none (first time), or into a skill the project kept at the
    # template path. A project that left it out or moved it gets new files reported instead.
    skill_in = not any(q.startswith(SKILL_DIR) for q in base_tree) or any(
        t == q and target.exists(t) for q, ts in files.items() if q.startswith(SKILL_DIR) for t in ts)
    for p in sorted(head_tree):
        if p in files:
            continue
        if target.exists(p):
            if head_tree[p] not in target.hashes(p) and base_tree.get(p) != head_tree[p]:
                show = diff_cmd.format(shlex.quote(tpl.path), rec["commit"][:7], head[:7], shlex.quote(p))
                lines.append("untracked\t{}\t(템플릿에서 바뀌었거나 새로 생긴 파일인데 기록에 없어 바꾸지 않았습니다. 템플릿 변경: {})".format(p, show))
            continue
        if not recorded:
            show = ""
            if base_tree.get(p) and base_tree[p] != head_tree[p]:
                show = ". 템플릿 변경: " + diff_cmd.format(shlex.quote(tpl.path), rec["commit"][:7], head[:7], shlex.quote(p))
            lines.append("new\t{}\t(대상에 없는 템플릿 파일입니다. 가져오지 않았습니다{})".format(p, show))
            continue
        if p in base_tree:
            if base_tree[p] != head_tree[p]:
                show = diff_cmd.format(shlex.quote(tpl.path), rec["commit"][:7], head[:7], shlex.quote(p))
                lines.append("new\t{}\t(기록에 없고 대상에 없는 템플릿 파일이 바뀌었습니다. 가져오지 않았습니다. 템플릿 변경: {})".format(p, show))
            continue
        d = posixpath.dirname(p)
        # Only documents go in by themselves, and only into a folder below docs/ that the project took from the template.
        # docs/ itself also holds the project's own files, and a new workflow or script changes CI (apply rules, map check).
        # The update skill also goes in by itself (see skill_in): it changes neither CI nor the project's documents, and it
        # is how the project runs the next update.
        if (p.startswith("docs/") and d != "docs" and d in imported_dirs) or (p.startswith(SKILL_DIR) and skill_in):
            writes[p] = tpl.read(head_tree[p])
            new_files[p] = [p]
            lines.append("added\t{}".format(p))
        else:
            lines.append("new\t{}\t(새 버전에 생긴 파일입니다. 가져오지 않았습니다)".format(p))
    for p in sorted(set(base_tree) - set(head_tree) - set(files)):
        show = diff_cmd.format(shlex.quote(tpl.path), rec["commit"][:7], head[:7], shlex.quote(p))
        where = "대상 파일은 그대로 두었습니다" if target.exists(p) else "대상에는 없습니다. 다른 경로에 합쳐 두었으면 그 내용을 확인합니다"
        lines.append("removed\t{}\t(기록에 없는 템플릿 파일이 새 버전에서 지워졌습니다. {}. 템플릿 변경: {})".format(p, where, show))
    return {"lines": lines, "writes": writes, "files": new_files, "behind": behind, "commit": rec["commit"]}


def outcome(tpl, pl):
    """What a plan does: bytes written, the base text each file left behind is compared with next time, the
    report lines (kind and path), and the record's file map."""
    source = dict((t, p) for p, ts in pl["files"].items() for t in ts)
    return {"writes": pl["writes"],
            "behind": dict((t, tpl.blob(c, source.get(t, t))) for t, c in pl["behind"].items()),
            "lines": dict((line.split("\t")[1], (line.split("\t")[0], tpl.blob(pl["commit"], line.split("\t")[1]) if line.startswith("untracked\t") else None))
                          for line in pl["lines"]),
            "files": dict((p, list(t)) for p, t in pl["files"].items())}


def differing_paths(a, b):
    out = set()
    for key in ("writes", "behind", "lines", "files"):
        out |= set(p for p in set(a[key]) | set(b[key]) if a[key].get(p) != b[key].get(p))
    return out


def prepare(tpl, target, head, base_rev, maps=None):
    """The record to update from and the plan. how: None (saved record), "base" (--base) or the candidate commits.

    maps (--map, only without a record): template files the apply merged into a file at another path. They are merged
    from the applied version like the other files; recording them only after the update would skip the changes between.
    """
    if target.exists(RECORD):
        if base_rev:
            raise Stop("{}이 있으면 --base를 쓰지 않습니다. 기록의 commit이 기준입니다.".format(RECORD), 1)
        rec = read_record(target)
        rec["commit"] = resolve(tpl, rec["commit"], "기록된 커밋", 1)
        for t in list(rec["behind"]):
            rec["behind"][t] = resolve(tpl, rec["behind"][t], "기록된 커밋", 1)
        check_ancestry(tpl, [rec["commit"]] + list(rec["behind"].values()), head)
        return rec, plan(tpl, target, rec, head, True), None

    maps = maps or {}
    for p, ts in maps.items():
        for t in ts:
            if not target.exists(t):
                raise Stop("--map의 대상 파일이 없습니다: " + t, 1)

    def rebuilt(base):
        """The record the apply would have written at base, and the merge targets the project does not have."""
        files = infer_files(tpl, target, base)
        files.update(maps)
        check_one_source(files)
        if not files:
            raise Stop("기준 버전 {}에서 이 프로젝트가 가져온 템플릿 파일을 찾지 못했습니다.".format(tpl.label(base, head)))
        absent = [p for p in MERGE_TARGETS if tpl.blob(base, p) and p not in files]
        return {"template": tpl.url(), "version": tpl.version(base), "commit": base, "files": files, "behind": {}}, absent

    def no_target_stop(absent):
        return Stop("적용 기록이 없고, 적용할 때 기존 파일에 합치는 템플릿 파일이 대상에 없습니다: {}. 다른 경로의 파일에 합쳐 두었으면 "
                    "업데이트에 --map <템플릿 경로>=<대상 경로>를 더해 다시 실행합니다. 일부러 지운 파일이면 사용자가 적용한 버전을 알려 주고, "
                    "그 버전을 checkout한 템플릿 clone으로 --init을 실행해 기록을 만든 뒤 업데이트합니다. 그 밖에는 적용이 끝나지 않았을 수 있으니 "
                    "사용자가 확인해야 합니다.".format(", ".join(sorted(absent))))

    if base_rev:
        base = resolve(tpl, base_rev, "--base")
        check_ancestry(tpl, [base], head)
        missing = [p for p in maps if tpl.blob(base, p) is None]
        if missing:
            raise Stop("--map의 템플릿 경로가 기준 버전 {}에 없습니다: {}".format(tpl.label(base, head), ", ".join(missing)), 1)
        rec, absent = rebuilt(base)
        if absent:
            raise no_target_stop(absent)
        return rec, plan(tpl, target, rec, head, False), "base"
    cands, matched = candidates(tpl, target, head, known_blobs(tpl, head))
    # A version without a mapped template file cannot be the one the apply merged it from.
    cands = [c for c in cands if all(tpl.blob(c, p) for p in maps)]
    if not cands:
        raise Stop("--map의 템플릿 경로가 있는 적용 버전 후보가 없습니다. 사용자가 적용한 버전을 알려 주면 업데이트를 --base <태그 또는 커밋>과 함께 실행합니다.")
    built = [rebuilt(c) for c in cands]
    if all(absent for rec, absent in built):
        raise no_target_stop(set(p for rec, absent in built for p in absent))
    plans = [plan(tpl, target, rec, head, False) for rec, absent in built]
    first = outcome(tpl, plans[0])
    differ = set(p for rec, absent in built for p in absent)
    for pl in plans[1:]:
        differ |= differing_paths(first, outcome(tpl, pl))
    if differ:
        when = target.first_added(matched)
        raise Stop("적용 기록이 없고, 파일로 찾은 적용 버전 후보마다 업데이트 결과가 달라 기준을 정하지 못했습니다. "
                   "후보: {}. 결과가 달라지는 파일: {}.{} 사용자가 적용한 버전을 알려 주면 업데이트를 --base <태그 또는 커밋>과 함께 다시 실행합니다.".format(
                       ", ".join("{} {}".format(tpl.label(c, head), tpl.git("show", "-s", "--format=%cs", c).decode().strip()) for c in cands),
                       ", ".join(sorted(differ)),
                       " 대상에서 이 템플릿 파일들이 처음 커밋된 날짜: {}.".format(when) if when else ""))
    return built[0][0], plans[0], cands


def base_text(tpl, rec, head, how):
    label = tpl.label(rec["commit"], head)
    if how is None or how == "base":
        return label
    if len(how) == 1:
        return label + " (기록이 없어 파일로 찾은 기준)"
    return "{} ~ {} (기록이 없어 파일로 찾은 기준 후보 {}개, 어느 것을 기준으로 해도 결과가 같습니다)".format(label, tpl.label(how[-1], head), len(how))


def write_all(target, writes):
    """Write every file, the record last. On a failed write, put back what was written, so a failed run changes nothing."""
    saved, new_dirs = {}, set()
    for t in writes:
        saved[t] = target.read(t) if target.exists(t) else None
        d = os.path.dirname(target.abs(t))
        while d != target.root and not os.path.isdir(d):
            new_dirs.add(d)
            d = os.path.dirname(d)
    done, current = [], None
    try:
        for t in sorted(writes, key=lambda t: (t == RECORD, t)):
            current = t
            target.write(t, writes[t])
            done.append(t)
    except OSError as e:
        left = []
        for t in reversed(done):
            try:
                if saved[t] is None:
                    os.remove(target.abs(t))
                else:
                    target.write(t, saved[t])
            except OSError:
                left.append(t)
        for d in sorted(new_dirs, key=lambda d: -d.count(os.sep)):
            try:
                if os.path.isdir(d):
                    os.rmdir(d)
            except OSError:
                left.append(os.path.relpath(d, target.root) + "/")
        if left:
            raise Stop("{}을 쓰다가 멈췄고({}), 이미 쓴 파일 일부를 되돌리지 못했습니다: {}. 위에 출력한 줄은 반영되지 않았습니다. "
                       "사람이 git restore -- <경로>로 되돌리고 새로 생긴 파일은 지운 뒤 확인해야 합니다.".format(current, e, ", ".join(left)), 1)
        raise Stop("{}을 쓰다가 멈췄습니다({}). 이미 쓴 파일은 되돌렸고 아무것도 바뀌지 않았습니다. 위에 출력한 줄은 반영되지 않았습니다.".format(current, e), 1)


def report(lines):
    """Print the report before writing: if the output fails, nothing is written yet."""
    for line in lines:
        print(line)
    sys.stdout.flush()


def update(tpl, target, args):
    head = tpl.commit("HEAD")
    rec, pl, how = prepare(tpl, target, head, args.base, parse_maps(args.map))
    if how is not None and any(tpl.tree(c) == tpl.tree(head) for c in ([rec["commit"]] if how == "base" else how)):
        # Right after the apply there is nothing to merge, and --init also records the files the apply created and edited.
        # --init records only what the project has, so name the template files it lacks (e.g. one a later version added).
        absent = [line.split("\t")[1] for line in pl["lines"] if line.startswith("new\t")]
        raise Stop("적용 기록이 없고, 템플릿 파일이 이미 clone의 버전과 같아 병합할 변경이 없습니다. 같은 clone으로 --init을 실행해 기록을 만듭니다"
                   "(다른 경로에 합친 파일은 --map을 더합니다).{}".format(" 대상에 없는 템플릿 파일: {}.".format(", ".join(absent)) if absent else ""), 1)
    writes = pl["writes"]
    dirty = target.dirty(list(writes))
    if dirty:
        raise Stop("커밋하지 않은 변경이 있는 파일을 바꿔야 해서 업데이트하지 않았습니다: {}. 사용자가 커밋하거나 따로 보관한 뒤 다시 실행합니다.".format(", ".join(dirty)))
    new_rec = {"template": rec.get("template") or tpl.url(), "version": tpl.version(head), "commit": head,
               "files": pl["files"], "behind": pl["behind"]}
    data = record_bytes(new_rec)
    if not target.exists(RECORD) or target.read(RECORD) != data:
        writes[RECORD] = data
    for t in writes:
        target.check_writable(t)
    report(["기준 {} -> 새 버전 {}".format(base_text(tpl, rec, head, how), tpl.label(head))] + pl["lines"]
           + (["기록\t{}".format(RECORD)] if RECORD in writes else []))
    write_all(target, writes)


def init(tpl, target, args):
    if target.exists(RECORD):
        raise Stop("{}이 이미 있습니다. 적용 기록이 있는 프로젝트는 템플릿 업데이트 절차를 따릅니다.".format(RECORD))
    head = tpl.commit("HEAD")
    head_tree = tpl.tree(head)
    maps = parse_maps(args.map)
    for p in maps:
        if p not in head_tree:
            raise Stop("--map의 템플릿 경로가 템플릿에 없습니다: " + p, 1)
    known = known_blobs(tpl, head)
    stale = [p for p in sorted(head_tree) if p not in maps and p not in ADAPTED
             and head_tree[p] not in target.hashes(p) and any(b in target.hashes(p) for b in known.get(p, {}))]
    if stale:
        raise Stop("clone의 템플릿 버전 {}과 다른 버전의 템플릿 파일이 있습니다: {}. URL의 브랜치, 태그 또는 커밋을 checkout한 clone에서 실행했는지 확인합니다.".format(
            tpl.label(head), ", ".join(stale)))
    files = infer_files(tpl, target, head)
    # A file the apply created and then edited (links, map mentions) is a template file even though its bytes differ.
    # Only the files the apply procedure edits count: another new file can be the project's own, not yet committed.
    # A map folder counts as the template's only when its source is byte-identical to a template version; a project's
    # own map folder stays the project's (README "서비스 흐름 지도 확인" 1, 2).
    d2 = MAP_DIR + "service-flow.d2"
    template_map = any(b in target.hashes(d2) for b in known.get(d2, {}))
    for p in sorted(set(head_tree) - set(files)):
        if p in ADAPTED and target.exists(p) and target.created_since_head(p) and (template_map or not p.startswith(MAP_DIR)):
            files[p] = [p]
    for p, targets in maps.items():
        files[p] = targets
    for ts in files.values():
        for t in ts:
            if not target.exists(t):
                raise Stop("기록할 대상 파일이 없습니다: " + t, 1)
    check_one_source(files)
    if not files:
        raise Stop("이 프로젝트에서 템플릿 파일을 찾지 못했습니다. 적용을 마친 뒤 실행합니다.")
    target.check_writable(RECORD)
    data = record_bytes({"template": tpl.url(), "version": tpl.version(head), "commit": head, "files": files})
    report(["기록한 템플릿 버전\t{}".format(tpl.label(head, head))] + ["기록\t{}\t-> {}".format(p, ", ".join(files[p])) for p in sorted(files)]
           + ["기록\t{}".format(RECORD)])
    write_all(target, {RECORD: data})


def add_maps(tpl, target, args):
    """--map without --init: record files that were brought in by hand after an update."""
    if not target.exists(RECORD):
        raise Stop("{}이 없습니다. 적용 직후에는 --init과 함께 씁니다.".format(RECORD), 1)
    rec = read_record(target)
    head = tpl.commit("HEAD")
    if resolve(tpl, rec["commit"], "기록된 커밋", 1) != head:
        raise Stop("기록된 버전이 clone의 버전과 다릅니다. 업데이트를 먼저 실행합니다.", 1)
    maps = parse_maps(args.map)
    for p, targets in maps.items():
        if tpl.blob(head, p) is None:
            raise Stop("--map의 템플릿 경로가 템플릿에 없습니다: " + p, 1)
        for t in targets:
            if not target.exists(t):
                raise Stop("기록할 대상 파일이 없습니다: " + t, 1)
        rec["files"][p] = targets
    check_one_source(rec["files"])
    target.check_writable(RECORD)
    report(["기록\t{}\t-> {}".format(p, ", ".join(maps[p])) for p in sorted(maps)] + ["기록\t{}".format(RECORD)])
    write_all(target, {RECORD: record_bytes(rec)})


def check(tpl, target, args):
    head = tpl.commit("HEAD")
    rec, pl, how = prepare(tpl, target, head, None)
    if how is None:
        print("적용 기록이 있습니다: {}".format(tpl.label(rec["commit"], head)))
    else:
        print("적용 기록은 없지만 템플릿 {}을 적용한 프로젝트입니다.".format(base_text(tpl, rec, head, how)))


def main(argv=None):
    # The messages are Korean: a console or pipe in another encoding (Windows code pages) must not fail them.
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="템플릿을 이미 적용한 프로젝트인지 확인만 합니다")
    mode.add_argument("--init", action="store_true", help="적용 직후 .docs-template.json을 만듭니다")
    ap.add_argument("--map", action="append", default=[], metavar="PATH=TARGET",
                    help="템플릿 파일의 내용을 고쳐 가져왔거나 다른 경로에 둔 경우 그 대상 경로")
    ap.add_argument("--base", help="기록이 없을 때 적용한 템플릿 버전(태그 또는 커밋)")
    ap.add_argument("--template", default=os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                    help=argparse.SUPPRESS)
    args = ap.parse_args(argv)
    try:
        tpl = Template(os.path.abspath(args.template))
        if run(["git", "rev-parse", "--is-shallow-repository"], tpl.path).decode().strip() == "true":
            raise Stop("템플릿 clone이 얕은 clone입니다. --depth 없이 다시 clone해서 실행합니다.", 1)
        try:
            root = run(["git", "rev-parse", "--show-toplevel"], os.getcwd()).decode().strip()
        except RuntimeError:
            raise Stop("적용 대상 Git 저장소 안에서 실행합니다.", 1)
        if os.path.realpath(root) == os.path.realpath(tpl.path):
            raise Stop("템플릿 clone이 아니라 적용 대상 저장소의 루트에서 실행합니다.", 1)
        target = Target(root, tpl)
        if args.base and (args.check or args.init):
            raise Stop("--base는 업데이트에만 씁니다.", 1)
        if args.check:
            if args.map:
                raise Stop("--check에는 --map을 쓰지 않습니다.", 1)
            check(tpl, target, args)
        elif args.init:
            init(tpl, target, args)
        elif args.map and target.exists(RECORD) and not args.base:
            add_maps(tpl, target, args)
        else:
            update(tpl, target, args)
    except Stop as e:
        print(str(e), file=sys.stderr)
        return e.code
    except RuntimeError as e:
        print("오류: " + str(e), file=sys.stderr)
        return 1
    except OSError as e:
        print("오류: 파일을 읽거나 쓰지 못했습니다: {}".format(e), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
