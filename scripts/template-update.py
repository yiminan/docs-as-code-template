#!/usr/bin/env python3
"""Record and update the docs-as-code template in a project that uses it.

Run from the root of the project, with a full-history clone of the template:

  python3 <template clone>/scripts/template-update.py --init [--map PATH=TARGET]...
      Right after applying the template: write .docs-template.json.
  python3 <template clone>/scripts/template-update.py [--base REV]
      Bring the template files up to the clone's HEAD.

Output lines start with one of: updated, conflict, kept, added, skipped,
removed, missing. Exit code 0 means done (conflicts are reported, not
fatal), 2 means nothing was changed (see the message), 1 is an error.
"""
import argparse
import hashlib
import json
import os
import subprocess
import sys
import tempfile

RECORD = ".docs-template.json"
SCOPE = ["AGENTS.md", "CLAUDE.md", "docs", ".github"]
# Files that an existing project merges template text into instead of copying.
MERGE_TARGETS = ["AGENTS.md", "CLAUDE.md", "docs/README.md", ".github/pull_request_template.md"]
OVERRIDE = "AGENTS.override.md"
PAIR_EXT = {".d2": ".svg", ".svg": ".d2"}


class Stop(Exception):
    """Nothing was changed; exit with code 2 and this message."""


def run(args, cwd, data=None):
    r = subprocess.run(args, cwd=cwd, input=data, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if r.returncode != 0:
        raise RuntimeError("{} failed: {}".format(" ".join(args), r.stderr.decode("utf-8", "replace").strip()))
    return r.stdout


class Template:
    def __init__(self, path):
        self.path = path
        self._trees = {}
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
        return self.git("cat-file", "blob", blob)

    def version(self, commit):
        tags = self.git("tag", "--points-at", commit, "--sort=-v:refname", "-l", "v*").decode().split()
        return tags[0] if tags else None

    def states(self, head):
        """Commits that changed the apply scope, oldest first."""
        return self.git("rev-list", "--topo-order", "--reverse", head, "--", *SCOPE).decode().split()

    def tag_states(self, head):
        """Map of scope state commit -> the oldest tagged commit with that state."""
        out = {}
        for tag in self.git("tag", "--merged", head, "--sort=v:refname", "-l", "v*").decode().split():
            s = self.git("rev-list", "-1", tag, "--", *SCOPE).decode().strip()
            if s and s not in out:
                out[s] = self.commit(tag)
        return out

    def url(self):
        try:
            u = self.git("remote", "get-url", "origin").decode().strip()
        except RuntimeError:
            return None
        if u.startswith("git@github.com:"):
            u = "https://github.com/" + u[len("git@github.com:"):]
        return u[:-4] if u.endswith(".git") else u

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
        return os.path.join(self.root, path)

    def exists(self, path):
        return os.path.isfile(self.abs(path))

    def read(self, path):
        with open(self.abs(path), "rb") as f:
            return f.read()

    def write(self, path, data):
        p = self.abs(path)
        d = os.path.dirname(p)
        if d:
            os.makedirs(d, exist_ok=True)
        with open(p, "wb") as f:
            f.write(data)

    def hash(self, path):
        return self.tpl.hash_bytes(self.read(path)) if self.exists(path) else None


def known_blobs(tpl, head):
    """Map of template path -> {blob: [state commits]} over the whole history."""
    known = {}
    for c in tpl.states(head):
        for path, blob in tpl.tree(c).items():
            known.setdefault(path, {}).setdefault(blob, []).append(c)
    return known


def infer_files(tpl, target, paths, known, maps):
    """Which template paths the project took, and where their text lives."""
    files = {}
    for p in sorted(paths):
        h = target.hash(p)
        if h is not None and h in known.get(p, {}):
            files[p] = [p]
        elif p in MERGE_TARGETS and h is not None:
            files[p] = [p]
    agents = files.get("AGENTS.md")
    if agents and target.exists(OVERRIDE) and OVERRIDE not in agents:
        bullets = set()
        for blobs in known.get("AGENTS.md", {}):
            for line in tpl.read(blobs).decode("utf-8", "replace").splitlines():
                if line.startswith("- "):
                    bullets.add(line)
        override = target.read(OVERRIDE).decode("utf-8", "replace").splitlines()
        if any(line in bullets for line in override):
            agents.append(OVERRIDE)
    for p, targets in maps.items():
        files[p] = targets
    return files


def detect_base(tpl, target, head, known):
    """Oldest template state consistent with every copied file that is byte-identical to one.

    Merge targets are left out: a project's own CLAUDE.md can be "@AGENTS.md" just like the template's.
    """
    states = tpl.states(head)
    order = {c: i for i, c in enumerate(states)}
    cands = None
    matched = []
    for path in sorted(known):
        if path in MERGE_TARGETS:
            continue
        h = target.hash(path)
        if h is None or h not in known[path]:
            continue
        matched.append(path)
        s = set(known[path][h])
        cands = s if cands is None else cands & s
    if cands is None:
        raise Stop("템플릿의 어느 버전과도 바이트가 같은 파일이 없어 기준 버전을 찾지 못했습니다. "
                   "적용한 버전을 알면 --base <태그 또는 커밋>으로 지정합니다.")
    if not cands:
        raise Stop("파일마다 서로 다른 템플릿 버전과 같아서 기준 버전을 하나로 정하지 못했습니다 "
                   "(비교한 파일: {}). 적용한 버전을 알면 --base <태그 또는 커밋>으로 지정합니다.".format(", ".join(matched)))
    tags = tpl.tag_states(head)
    tagged = cands & set(tags)
    if tagged:
        return tags[min(tagged, key=lambda c: order[c])]
    return min(cands, key=lambda c: order[c])


def parse_maps(tpl, head, items):
    maps = {}
    for item in items:
        if "=" not in item:
            raise Stop("--map은 <템플릿 경로>=<대상 경로> 형식입니다: " + item)
        p, t = item.split("=", 1)
        if tpl.blob(head, p) is None:
            raise Stop("--map의 템플릿 경로가 템플릿에 없습니다: " + p)
        maps.setdefault(p, [])
        if t not in maps[p]:
            maps[p].append(t)
    return maps


def write_record(target, record):
    out = {"template": record.get("template"), "version": record.get("version"), "commit": record["commit"],
           "files": {p: record["files"][p] for p in sorted(record["files"])}}
    if record.get("behind"):
        out["behind"] = {t: record["behind"][t] for t in sorted(record["behind"])}
    target.write(RECORD, (json.dumps(out, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))


def read_record(target):
    try:
        rec = json.loads(target.read(RECORD).decode("utf-8"))
        files = {}
        for p, t in rec["files"].items():
            files[p] = [t] if isinstance(t, str) else list(t)
        rec["files"] = files
        rec["behind"] = dict(rec.get("behind") or {})
        if not isinstance(rec["commit"], str):
            raise ValueError("commit")
        return rec
    except (ValueError, KeyError, TypeError, AttributeError) as e:
        raise Stop("{}을 읽지 못했습니다({}). 파일을 고치거나 지운 뒤 다시 실행합니다.".format(RECORD, e))


def short(c):
    return c[:7]


def label(tpl, c):
    v = tpl.version(c)
    return "{} ({})".format(v, short(c)) if v else short(c)


def merge(tpl, target, path, old_blob, new_blob):
    """3-way merge of the template change into a project file. Returns the merged bytes and conflict count."""
    with tempfile.TemporaryDirectory() as d:
        base, other = os.path.join(d, "base"), os.path.join(d, "new")
        with open(base, "wb") as f:
            f.write(tpl.read(old_blob))
        with open(other, "wb") as f:
            f.write(tpl.read(new_blob))
        cmd = ["git", "merge-file", "-p", "-L", path, "-L", "template (old)", "-L", "template (new)",
               target.abs(path), base, other]
        r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if r.returncode == 0:
            return r.stdout, 0
        if not 0 < r.returncode < 128:
            raise RuntimeError("git merge-file failed for {}: {}".format(path, r.stderr.decode("utf-8", "replace").strip()))
        conflicts = r.returncode
        r = subprocess.run(cmd[:3] + ["--ours"] + cmd[3:], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if r.returncode != 0:
            raise RuntimeError("git merge-file --ours failed for {}".format(path))
        return r.stdout, conflicts


def update(tpl, target, args):
    head = tpl.commit("HEAD")
    known = known_blobs(tpl, head)
    if target.exists(RECORD):
        if args.base:
            raise Stop("{}이 있으면 --base를 쓰지 않습니다. 기록의 commit이 기준입니다.".format(RECORD))
        rec = read_record(target)
        base = tpl.commit(rec["commit"])
        if base is None:
            raise Stop("기록된 커밋 {}을 템플릿 clone에서 찾지 못했습니다. --depth 없이 같은 저장소를 clone했는지 확인합니다.".format(rec["commit"]))
        rec["commit"] = base
    else:
        if args.base:
            base = tpl.commit(args.base)
            if base is None:
                raise Stop("--base {}를 템플릿 clone에서 찾지 못했습니다.".format(args.base))
        else:
            base = detect_base(tpl, target, head, known)
        files = infer_files(tpl, target, tpl.tree(base), known, {})
        if not files:
            raise Stop("기준 버전 {}에서 이 프로젝트가 가져온 템플릿 파일을 찾지 못했습니다.".format(label(tpl, base)))
        rec = {"template": tpl.url(), "version": tpl.version(base), "commit": base, "files": files, "behind": {}}
    for t in list(rec["behind"]):
        c = tpl.commit(rec["behind"][t])
        if c is None:
            raise Stop("기록된 커밋 {}을 템플릿 clone에서 찾지 못했습니다.".format(rec["behind"][t]))
        rec["behind"][t] = c
    for c in set([rec["commit"]] + list(rec["behind"].values())):
        r = subprocess.run(["git", "merge-base", "--is-ancestor", c, head], cwd=tpl.path)
        if r.returncode != 0:
            raise Stop("기준 커밋 {}이 새 버전 {}의 이전 커밋이 아닙니다. 더 새 버전의 URL로 다시 실행합니다.".format(short(c), short(head)))

    print("기준 {} -> 새 버전 {}".format(label(tpl, rec["commit"]), label(tpl, head)))
    files, behind = rec["files"], rec["behind"]
    new_files = {}
    pending_hash = {}

    def base_of(t):
        return behind.get(t, rec["commit"])

    def target_ok_for_pair(p, t):
        """The other file of a .d2/.svg pair is absent or still the template's (old or new) text."""
        ext = os.path.splitext(p)[1]
        sib = p[: -len(ext)] + PAIR_EXT[ext]
        st = os.path.splitext(t)[0] + PAIR_EXT[ext]
        if not target.exists(st):
            return True
        b = base_of(st) if st in files.get(sib, []) else base_of(t)
        h = pending_hash.get(st, target.hash(st))
        return h in (tpl.blob(b, sib), tpl.blob(head, sib))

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
                print("removed\t{}\t(새 버전 템플릿에 {}이 없습니다. 파일은 그대로 두고 기록에서 뺐습니다)".format(t, p))
                behind.pop(t, None)
                continue
            if not target.exists(t):
                print("missing\t{}\t(기록된 파일이 없습니다. 기록에서 뺐습니다)".format(t))
                behind.pop(t, None)
                continue
            keep.append(t)
            h = target.hash(t)
            if h == new_blob:
                behind.pop(t, None)
                continue
            if old_blob is None:
                print("conflict\t{}\t(기준 {}에 {}이 없어 병합하지 못했습니다)".format(t, short(b), p))
                continue
            ext = os.path.splitext(p)[1]
            if ext in PAIR_EXT:
                if h == old_blob and target_ok_for_pair(p, t):
                    target.write(t, tpl.read(new_blob))
                    pending_hash[t] = new_blob
                    print("updated\t{}".format(t))
                else:
                    print("kept\t{}\t(그림 원본이나 SVG를 프로젝트에서 바꿔 템플릿 그림으로 바꾸지 않았습니다)".format(t))
                behind.pop(t, None)
                continue
            merged, conflicts = merge(tpl, target, t, old_blob, new_blob)
            changed = merged != target.read(t)
            if changed:
                target.write(t, merged)
            if conflicts:
                behind[t] = b
                print("conflict\t{}\t(겹친 {}곳은 프로젝트 내용을 유지했습니다. 템플릿 변경: git -C {} diff {} {} -- {})".format(
                    t, conflicts, tpl.path, short(b), short(head), p))
            else:
                behind.pop(t, None)
                if changed:
                    print("updated\t{}".format(t))
        if keep:
            new_files[p] = keep

    base_tree = tpl.tree(rec["commit"])
    mapped_dirs = set(os.path.dirname(p) for p in new_files)
    mapped_tops = set(p.split("/", 1)[0] if "/" in p else "" for p in new_files)
    for p in sorted(tpl.tree(head)):
        if p in files or p in base_tree:
            continue
        d = os.path.dirname(p)
        top = p.split("/", 1)[0] if "/" in p else ""
        if target.exists(p):
            print("skipped\t{}\t(프로젝트에 같은 경로의 파일이 있어 가져오지 않았습니다)".format(p))
        elif (d and not os.path.isdir(target.abs(d)) and top in mapped_tops) or d in mapped_dirs:
            target.write(p, tpl.read(tpl.blob(head, p)))
            new_files[p] = [p]
            print("added\t{}".format(p))
        else:
            print("skipped\t{}\t(같은 폴더의 템플릿 파일을 가져오지 않은 프로젝트라 가져오지 않았습니다)".format(p))

    rec["files"], rec["behind"] = new_files, behind
    rec["commit"], rec["version"] = head, tpl.version(head)
    if not rec.get("template"):
        rec["template"] = tpl.url()
    write_record(target, rec)
    print("기록\t{}".format(RECORD))


def init(tpl, target, args):
    if target.exists(RECORD):
        raise Stop("{}이 이미 있습니다. 템플릿 업데이트 절차로 실행합니다.".format(RECORD))
    head = tpl.commit("HEAD")
    known = known_blobs(tpl, head)
    maps = parse_maps(tpl, head, args.map)
    files = infer_files(tpl, target, tpl.tree(head), known, maps)
    if not files:
        raise Stop("이 프로젝트에서 템플릿 파일을 찾지 못했습니다. 적용을 마친 뒤 실행합니다.")
    write_record(target, {"template": tpl.url(), "version": tpl.version(head), "commit": head, "files": files})
    for p in sorted(files):
        print("기록\t{}\t-> {}".format(p, ", ".join(files[p])))
    print("기록\t{}".format(RECORD))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--init", action="store_true", help="적용 직후 .docs-template.json을 만듭니다")
    ap.add_argument("--map", action="append", default=[], metavar="PATH=TARGET",
                    help="--init: 템플릿 파일의 내용을 다른 경로에 합쳤을 때 그 경로")
    ap.add_argument("--base", help="기록이 없을 때 적용한 템플릿 버전(태그 또는 커밋)")
    ap.add_argument("--template", default=os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                    help=argparse.SUPPRESS)
    args = ap.parse_args(argv)
    try:
        tpl = Template(os.path.abspath(args.template))
        if run(["git", "rev-parse", "--is-shallow-repository"], tpl.path).decode().strip() == "true":
            raise Stop("템플릿 clone이 얕은 clone입니다. --depth 없이 다시 clone합니다.")
        try:
            root = run(["git", "rev-parse", "--show-toplevel"], os.getcwd()).decode().strip()
        except RuntimeError:
            raise Stop("적용 대상 Git 저장소의 루트에서 실행합니다.")
        if os.path.realpath(root) == os.path.realpath(tpl.path):
            raise Stop("템플릿 clone이 아니라 적용 대상 저장소에서 실행합니다.")
        target = Target(root, tpl)
        if args.init:
            init(tpl, target, args)
        else:
            if args.map:
                raise Stop("--map은 --init과 함께 씁니다.")
            update(tpl, target, args)
    except Stop as e:
        print(str(e), file=sys.stderr)
        return 2
    except RuntimeError as e:
        print("오류: " + str(e), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
