#!/usr/bin/env python3
"""Exercise fleet_remove_worktrees.py end to end in a throwaway repo (no real repo, no GitHub).

usage: fleet_remove_worktrees_selftest.py --work-dir .context/<d>

Run it after changing fleet_remove_worktrees.py or the helpers it shares with the other fleet scripts.
It builds origin.git + repo in a fresh folder under --work-dir with one worktree per check, runs
fleet_scan.py --no-pr, the dry-run and --execute, restores one removed worktree, and compares every
status with the expected one. HOME points into that folder so the transcript check reads a fake
~/.claude/projects. Nothing outside the folder is touched and the folder is left in place.
Exit code 0 when every check passes.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tarfile
import time
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
OLD = time.time() - 3 * 86400
ENV = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
       "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid",
       "GIT_AUTHOR_DATE": "2026-12-01T00:00:00", "GIT_COMMITTER_DATE": "2026-12-01T00:00:00",
       "GIT_CONFIG_NOSYSTEM": "1"}


def sh(*args: str, cwd: Path | None = None, check: bool = True) -> str:
    p = subprocess.run(list(args), cwd=cwd, env=ENV, capture_output=True, text=True)
    if check and p.returncode != 0:
        raise SystemExit(f"FAILED {args}: {p.stdout}{p.stderr}")
    return p.stdout.strip()


def age(path: Path) -> None:
    os.utime(path, (OLD, OLD))


def add_wt(repo: Path, name: str, base: str = "main", session: bool = True) -> Path:
    wt = repo / (".claude/worktrees" if session else ".context/wt") / name
    sh("git", "worktree", "add", "-q", "-b", f"t/{name}", str(wt), base, cwd=repo)
    return wt


def age_reflog(wt: Path) -> None:
    age(wt / sh("git", "rev-parse", "--git-path", "logs/HEAD", cwd=wt))  # relative in a main checkout


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--work-dir", required=True, help="where the throwaway folder is created (put it under .context/)")
    args = ap.parse_args()
    box = Path(args.work_dir).resolve() / f"fleet-remove-worktrees-selftest-{int(time.time())}"
    home = box / "home"
    home.mkdir(parents=True)
    ENV["HOME"] = str(home)
    print(f"sandbox: {box}")
    origin, repo = box / "origin.git", box / "repo"
    sh("git", "init", "-q", "--bare", "-b", "main", str(origin))
    sh("git", "init", "-q", "-b", "main", str(repo))
    (repo / "f.txt").write_text("line\n")
    (repo / ".gitignore").write_text(".context/\nignored.txt\n")
    sh("git", "add", ".", cwd=repo)
    sh("git", "commit", "-q", "-m", "init", cwd=repo)
    sh("git", "remote", "add", "origin", str(origin), cwd=repo)
    sh("git", "push", "-q", "origin", "main", cwd=repo)
    sh("git", "remote", "set-head", "origin", "main", cwd=repo)

    expect_dry: dict[str, str] = {}
    # removable: merged, idle, with an untracked and an ignored file to back up
    wt = add_wt(repo, "merged-clean")
    (wt / "note.txt").write_text("untracked\n"); age(wt / "note.txt")
    (wt / "ignored.txt").write_text("ignored\n")
    age_reflog(wt); expect_dry["merged-clean"] = "would remove"
    # passes the dry-run, then its tip moves before --execute
    moved = add_wt(repo, "moved"); age_reflog(moved); expect_dry["moved"] = "would remove"
    # squash merge: only the merged PR head recorded in the scan proves it
    squash = add_wt(repo, "squash")
    (squash / "f.txt").write_text("line from the branch\n")
    sh("git", "commit", "-q", "-am", "branch change", cwd=squash)
    age_reflog(squash); expect_dry["squash"] = "would remove"
    # unmerged commit
    wt = add_wt(repo, "unmerged")
    (wt / "new.txt").write_text("x\n")
    sh("git", "add", ".", cwd=wt); sh("git", "commit", "-q", "-m", "unmerged", cwd=wt)
    age_reflog(wt); expect_dry["unmerged"] = "skip: not contained in origin/main"
    # tracked edit
    wt = add_wt(repo, "dirty")
    (wt / "f.txt").write_text("edited\n"); age(wt / "f.txt")
    age_reflog(wt); expect_dry["dirty"] = "skip: 1 uncommitted change(s)"
    # recent activity (reflog not aged)
    add_wt(repo, "recent"); expect_dry["recent"] = "skip: git activity"
    # in use as a working directory
    wt = add_wt(repo, "in-use"); age_reflog(wt)
    sleeper = subprocess.Popen(["sleep", "120"], cwd=wt)
    expect_dry["in-use"] = "skip: in use as the working directory"
    # locked
    wt = add_wt(repo, "locked"); age_reflog(wt)
    sh("git", "worktree", "lock", str(wt), cwd=repo); expect_dry["locked"] = "skip: worktree is locked"
    # a recent Claude Code transcript for the path
    wt = add_wt(repo, "transcript"); age_reflog(wt)
    proj = home / ".claude/projects" / re.sub(r"[^A-Za-z0-9]", "-", str(wt))
    proj.mkdir(parents=True); (proj / "s.jsonl").write_text("{}\n")
    expect_dry["transcript"] = "skip: session transcript updated"
    # a temp worktree: never a candidate of --kind session
    tmp = add_wt(repo, "tmp1", session=False); age_reflog(tmp)
    # main moves on so that the squash branch is neither an ancestor nor content-equal
    (repo / "f.txt").write_text("line squashed and edited again\n")
    sh("git", "commit", "-q", "-am", "squash + later edit", cwd=repo)
    sh("git", "push", "-q", "origin", "main", cwd=repo)
    age_reflog(repo)

    failures: list[str] = []

    def check(label: str, got: str, want: str) -> None:
        okay = got.startswith(want)
        print(f"{'ok  ' if okay else 'FAIL'} {label}: {got[:90]}")
        if not okay:
            failures.append(f"{label}: got {got!r}, want prefix {want!r}")

    try:
        scan_path, dry, res = box / "scan.json", box / "dry.json", box / "result.json"
        sh("python3", str(SCRIPTS / "fleet_scan.py"), "--root", str(repo), "--no-pr", "--out", str(scan_path))
        scan = json.loads(scan_path.read_text())
        for b in scan["repos"][0]["local"]:
            if b["name"] == "t/squash":
                check("scan class of squash before the PR head is known", b["class"], "NO_PR_UNMERGED")
                b["merged_pr_heads"] = [b["tip"]]
        scan_path.write_text(json.dumps(scan))
        tool = ["python3", str(SCRIPTS / "fleet_remove_worktrees.py")]
        print(sh(*tool, "--scan", str(scan_path), "--kind", "session", "--min-idle-days", "1", "--out", str(dry)))
        got = {os.path.basename(r["worktree"]): r for r in json.loads(dry.read_text())["results"]}
        check("session dry-run lists exactly the session worktrees", ",".join(sorted(got)), ",".join(sorted(expect_dry)))
        for name, want in expect_dry.items():
            check(f"dry-run {name}", got[name]["status"], want)
        check("dry-run removed nothing", str(all((repo / ".claude/worktrees" / n).is_dir() for n in expect_dry)), "True")

        sh("git", "commit", "-q", "--allow-empty", "-m", "moved after the dry-run", cwd=moved)
        print(sh(*tool, "--execute", "--dry-run-result", str(dry), "--out", str(res)))
        out = {os.path.basename(r["worktree"]): r for r in json.loads(res.read_text())["results"]}
        check("execute acted only on the dry-run's would-remove items", ",".join(sorted(out)), "merged-clean,moved,squash")
        check("execute merged-clean", out["merged-clean"]["status"], "removed")
        check("execute squash", out["squash"]["status"], "removed")
        check("execute moved", out["moved"]["status"], "skip: HEAD or branch changed since the scan")
        branches = sh("git", "for-each-ref", "--format=%(refname:short)", "refs/heads", cwd=repo).split()
        gone = {"merged-clean", "squash"}
        for name in expect_dry:
            exists = (repo / ".claude/worktrees" / name).is_dir()
            check(f"worktree {name} {'gone' if name in gone else 'kept'}", str(exists), str(name not in gone))
            check(f"branch t/{name} {'gone' if name in gone else 'kept'}", str(f"t/{name}" in branches), str(name not in gone))
        check("temp worktree untouched", str(tmp.is_dir() and "t/tmp1" in branches), "True")
        check("main checkout untouched", sh("git", "branch", "--show-current", cwd=repo), "main")
        with tarfile.open(out["merged-clean"]["backup"]) as tf:
            check("backup holds the untracked and ignored files", ",".join(sorted(tf.getnames())), "ignored.txt,note.txt")
        check("squash had nothing to back up", str(out["squash"]["backup"]), "None")
        # restore as the result JSON describes
        r = out["merged-clean"]
        sh("git", "worktree", "add", "-q", r["worktree"], "-b", r["branch"], r["tip"], cwd=repo)
        with tarfile.open(r["backup"]) as tf:
            tf.extractall(r["worktree"])
        check("restore brings the files back", str((Path(r["worktree"]) / "note.txt").read_text().strip()), "untracked")
        # --kind temp sees only the temp worktree
        print(sh(*tool, "--scan", str(scan_path), "--kind", "temp", "--min-idle-days", "1", "--out", str(box / "temp.json")))
        temp = json.loads((box / "temp.json").read_text())["results"]
        check("temp dry-run", ",".join(f"{os.path.basename(x['worktree'])}={x['status']}" for x in temp), "tmp1=would remove")
    finally:
        sleeper.terminate()
    print(f"\n{'ALL PASSED' if not failures else 'FAILURES: ' + str(len(failures))}")
    for f in failures:
        print("  " + f)
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
