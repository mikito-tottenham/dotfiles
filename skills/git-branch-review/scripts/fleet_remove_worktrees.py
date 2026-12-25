#!/usr/bin/env python3
"""Remove idle, merged linked worktrees and their local branches (dry-run by default).

Use this only for a scope the user stated in chat (which kind, idle for how many days). The other
fleet_* scripts never touch worktrees; this one exists so that an approved removal runs the same
checks every time instead of through a one-off script.

usage:
  # 1. dry-run: verify every worktree of the kind and write the list the user approves
  fleet_remove_worktrees.py --scan .context/<d>/01-scan.json --kind session --min-idle-days 7 \
      --out .context/<d>/06-worktrees-dryrun.json [--repo <slug-or-path-substring> ...]
  # 2. only after the user approved that list: act on what the dry-run marked "would remove"
  fleet_remove_worktrees.py --execute --dry-run-result .context/<d>/06-worktrees-dryrun.json \
      --out .context/<d>/06-worktrees-result.json

kinds:
  session  Claude Desktop session worktrees under .claude/worktrees/. A session whose worktree is
           gone cannot resume as is, so use the app's own cleanup first where it exists.
  temp     other linked worktrees an agent made, for example .context/wt/<branch>.
Worktrees under ~/.codex/worktrees/ and main checkouts are never candidates.

Every worktree is re-verified immediately before removal and skipped when any check fails:
- it is still a registered, unlocked linked worktree of that kind and its directory exists
- HEAD, the checked-out branch and the branch tip are unchanged since the scan
- the tip is contained in origin/<default>: ancestor, merge leaves the tree unchanged, or the tip
  equals the head of a merged PR recorded at scan time (squash merge)
- no git activity (commit, checkout, reset, uncommitted edit) for --min-idle-days
- no Claude Code transcript recorded for that path was updated for --min-idle-days
- no running process has its working directory inside it (one ``lsof`` call)
- no uncommitted change to a tracked file
- the files git does not manage (untracked and ignored) fit in --max-backup-mb
Those unmanaged files are saved to <backup-dir>/<repo>__<kind>__<folder>.tar.gz before
``git worktree remove`` and ``git branch -D``. The result JSON keeps the full SHA and the archive path:
restore with ``git -C <repo> worktree add <worktree> -b <branch> <tip>`` and extract the archive there.
Remote branches are never touched; rerun fleet_scan.py / fleet_plan.py / fleet_verify_remote.py for those.
"""
from __future__ import annotations

import argparse
import glob
import os
import re
import subprocess
import sys
import tarfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fleet_common import (RECENT_HOURS, SESSION_WORKTREE_MARK, checked_out_branches, content_in_default,  # noqa: E402
                          default_branch, git, is_ancestor, last_activity, load_json, log, now_iso, out,
                          worktrees, write_json)

CODEX_WORKTREE_MARK = "/.codex/worktrees/"
WOULD_REMOVE = "would remove"
MIN_IDLE_DAYS_FLOOR = RECENT_HOURS / 24  # activity this recent means "in use" everywhere in the fleet scripts


def kind_of(path: str) -> str:
    if SESSION_WORKTREE_MARK in path:
        return "session"
    if CODEX_WORKTREE_MARK in path:
        return "codex"
    return "temp"


def candidates(scan: dict, kind: str, repo_filters: list[str]) -> list[dict]:
    """Every worktree of the kind in the scan, with the tip and merged-PR heads recorded at scan time."""
    items = []
    for r in scan["repos"]:
        if r.get("error"):
            continue
        slug = r.get("slug") or r["alias"]
        if repo_filters and not any(x in slug or x in r["path"] for x in repo_filters):
            continue
        local = {b["name"]: b for b in r.get("local", [])}
        for w in r.get("worktrees", []):
            if kind_of(w["path"]) != kind:
                continue
            b = local.get(w.get("branch") or "")
            items.append({"repo": r["path"], "slug": slug, "kind": kind, "worktree": w["path"],
                          "branch": w.get("branch"), "tip": b["tip"] if b else None,
                          "class": b["class"] if b else None,
                          "merged_pr_heads": b.get("merged_pr_heads", []) if b else []})
    return items


def unmanaged(wt: str) -> tuple[list[str], list[str], list[str]]:
    """(tracked changes, untracked, ignored) paths relative to the worktree."""
    p = git(wt, "status", "--porcelain", "--ignored", "-z")
    tracked, untracked, ignored = [], [], []
    skip = False
    for entry in p.stdout.split("\0"):
        if skip:  # source path of a rename / copy entry
            skip = False
            continue
        if len(entry) <= 3:
            continue
        code, rel = entry[:2], entry[3:]
        if code == "??":
            untracked.append(rel)
        elif code == "!!":
            ignored.append(rel)
        else:
            skip = "R" in code or "C" in code
            tracked.append(rel)
    return tracked, untracked, ignored


def size_of(root: str, rels: list[str]) -> int:
    """Bytes on disk; symlinks count as links and are not followed."""
    total = 0
    for rel in rels:
        full = os.path.join(root, rel)
        if os.path.islink(full) or os.path.isfile(full):
            total += os.lstat(full).st_size
            continue
        for dp, _dn, fn in os.walk(full):
            for f in fn:
                try:
                    total += os.lstat(os.path.join(dp, f)).st_size
                except OSError:
                    pass
    return total


def cwd_users(paths: list[str]) -> dict[str, list[str]]:
    """Processes whose working directory is inside one of the paths. Fails closed when lsof cannot answer."""
    try:
        p = subprocess.run(["lsof", "-d", "cwd", "-Fpcn"], capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise SystemExit(f"lsof is needed to see which worktrees are in use, and it did not run: {e}")
    if not p.stdout.strip():
        raise SystemExit(f"lsof returned nothing, so in-use worktrees cannot be told apart: {p.stderr.strip()[:200]}")
    real = {w: os.path.realpath(w) for w in paths}
    users: dict[str, list[str]] = {}
    pid = cmd = ""
    for line in p.stdout.splitlines():
        if line.startswith("p"):
            pid = line[1:]
        elif line.startswith("c"):
            cmd = line[1:]
        elif line.startswith("n"):
            for w, rw in real.items():
                if any(line[1:] == x or line[1:].startswith(x + "/") for x in {w, rw}):
                    users.setdefault(w, []).append(f"{cmd}({pid})")
    return users


def transcript_activity(wt: str) -> float | None:
    """Newest mtime of the Claude Code transcripts recorded for exactly this path, or None when there are none."""
    proj = os.path.expanduser("~/.claude/projects/" + re.sub(r"[^A-Za-z0-9]", "-", wt))
    times = [os.stat(f).st_mtime for f in glob.glob(os.path.join(glob.escape(proj), "*.jsonl"))]
    return max(times) if times else None


def verify(it: dict, min_idle_days: float, max_backup_bytes: int, users: dict[str, list[str]]) -> tuple[str | None, dict]:
    """(skip reason or None, facts for the record)."""
    repo, wt, br, tip, kind = it["repo"], it["worktree"], it["branch"], it["tip"], it["kind"]
    facts: dict = {}
    if kind_of(wt) != kind:
        return f"skip: path is not a {kind} worktree", facts
    if not br or not tip:
        return "skip: no branch checked out (detached HEAD)", facts
    if not os.path.isdir(wt):
        return "skip: worktree directory is gone", facts
    entry = next((w for w in worktrees(repo)[1:] if w.get("worktree") == wt), None)
    if entry is None:
        return "skip: not a registered linked worktree of the repo", facts
    if entry.get("locked"):
        return "skip: worktree is locked", facts
    if out(wt, "rev-parse", "HEAD") != tip or out(wt, "branch", "--show-current") != br:
        return "skip: HEAD or branch changed since the scan", facts
    if out(repo, "rev-parse", "-q", "--verify", f"refs/heads/{br}") != tip:
        return "skip: branch tip changed since the scan", facts
    dref = f"origin/{default_branch(repo)}"
    if not (is_ancestor(repo, tip, dref) or tip in it.get("merged_pr_heads", []) or content_in_default(repo, tip, dref)):
        return f"skip: not contained in {dref} and not a merged PR head", facts
    now = time.time()
    la = last_activity(wt)
    if la is None:
        return "skip: no git activity time", facts
    facts["git_idle_days"] = round((now - la) / 86400, 1)
    if now - la < min_idle_days * 86400:
        return f"skip: git activity {facts['git_idle_days']} days ago", facts
    ta = transcript_activity(wt)
    facts["chat_idle_days"] = round((now - ta) / 86400, 1) if ta else None
    if ta and now - ta < min_idle_days * 86400:
        return f"skip: session transcript updated {facts['chat_idle_days']} days ago", facts
    if users.get(wt):
        return "skip: in use as the working directory of " + ", ".join(users[wt][:3]), facts
    tracked, untracked, ignored = unmanaged(wt)
    if tracked:
        return f"skip: {len(tracked)} uncommitted change(s) to tracked files", facts
    extra = untracked + ignored
    facts["unmanaged"] = extra
    facts["backup_bytes"] = size_of(wt, extra)
    if facts["backup_bytes"] > max_backup_bytes:
        return (f"skip: unmanaged files are {facts['backup_bytes'] / 1e6:.0f} MB, over --max-backup-mb "
                f"{extra[:4]}"), facts
    return None, facts


def backup(it: dict, extra: list[str], backup_dir: Path) -> tuple[str, int]:
    """Archive the unmanaged files and return (archive path, entry count)."""
    stem = f"{it['slug'].replace('/', '__')}__{it['kind']}__{os.path.basename(it['worktree'])}"
    dest, n = backup_dir / f"{stem}.tar.gz", 1
    while dest.exists():  # two checkouts of one repo can hold a worktree folder of the same name
        n += 1
        dest = backup_dir / f"{stem}-{n}.tar.gz"
    backup_dir.mkdir(parents=True, exist_ok=True)
    with tarfile.open(dest, "w:gz") as tf:
        for rel in extra:
            tf.add(os.path.join(it["worktree"], rel), arcname=rel.rstrip("/"))
    with tarfile.open(dest) as tf:
        return str(dest), len(tf.getnames())


def remove(it: dict, extra: list[str], backup_dir: Path, res: dict) -> str:
    repo, wt, br = it["repo"], it["worktree"], it["branch"]
    if extra:
        res["backup"], res["backup_entries"] = backup(it, extra, backup_dir)
        if not res["backup_entries"]:
            return "skip: backup archive is empty"
    p = git(repo, "worktree", "remove", *(["--force"] if extra else []), wt)
    if p.returncode != 0:
        return "skip: git worktree remove failed: " + p.stderr.strip()[:200]
    if br in checked_out_branches(repo):
        return "worktree removed, branch kept (checked out elsewhere)"
    p = git(repo, "branch", "-D", br)
    return "removed" if p.returncode == 0 else "worktree removed, branch delete failed: " + p.stderr.strip()[:200]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--scan", help="fleet_scan.py output (dry-run)")
    ap.add_argument("--kind", choices=["session", "temp"], help="which worktrees to consider (dry-run)")
    ap.add_argument("--min-idle-days", type=float,
                    help=f"idle for at least this many days, the scope the user stated; at least {MIN_IDLE_DAYS_FLOOR:g} (dry-run)")
    ap.add_argument("--max-backup-mb", type=int, default=300, help="skip a worktree whose unmanaged files exceed this (dry-run)")
    ap.add_argument("--repo", action="append", default=[], help="limit to repos whose slug or path contains this (repeatable, dry-run)")
    ap.add_argument("--execute", action="store_true", help="remove what --dry-run-result marked 'would remove'")
    ap.add_argument("--dry-run-result", help="the dry-run JSON the user approved (with --execute)")
    ap.add_argument("--backup-dir", help="where the archives go (default: wt-backup/ next to --out)")
    ap.add_argument("--out", required=True, help="result JSON (full SHAs and archive paths are recorded here)")
    args = ap.parse_args()

    if args.execute:
        if not args.dry_run_result or args.scan or args.kind or args.min_idle_days is not None or args.repo:
            ap.error("--execute takes --dry-run-result and --out only; the scope comes from the dry-run")
        doc = load_json(args.dry_run_result)
        if doc.get("mode") != "DRY-RUN":
            ap.error("--dry-run-result is not a dry-run result of this script")
        params = doc["params"]
        items = [r for r in doc["results"] if r["status"] == WOULD_REMOVE]
        log(f"dry-run result {args.dry_run_result} was written at {doc['created_at']}")
    else:
        if not args.scan or not args.kind or args.min_idle_days is None or args.dry_run_result:
            ap.error("a dry-run needs --scan, --kind and --min-idle-days")
        if args.min_idle_days < MIN_IDLE_DAYS_FLOOR:
            ap.error(f"--min-idle-days must be at least {MIN_IDLE_DAYS_FLOOR:g}: worktrees active in the last {RECENT_HOURS}h are in use")
        params = {"kind": args.kind, "min_idle_days": args.min_idle_days, "max_backup_mb": args.max_backup_mb,
                  "scan": args.scan, "repo": args.repo}
        items = candidates(load_json(args.scan), args.kind, args.repo)
    backup_dir = Path(args.backup_dir) if args.backup_dir else Path(args.out).parent / "wt-backup"
    mode = "EXECUTE" if args.execute else "DRY-RUN"
    log(f"start {mode}: {len(items)} {params['kind']} worktrees, idle >= {params['min_idle_days']:g}d, "
        f"backup limit {params['max_backup_mb']} MB")
    users = cwd_users([it["worktree"] for it in items]) if items else {}
    results = []
    for i, it in enumerate(items, 1):
        base = {k: it[k] for k in ("repo", "slug", "kind", "worktree", "branch", "tip", "class", "merged_pr_heads")}
        reason, facts = verify(base, params["min_idle_days"], params["max_backup_mb"] * 1024 * 1024, users)
        extra = facts.pop("unmanaged", [])
        res = {**base, **facts, "unmanaged": extra[:20], "unmanaged_count": len(extra), "backup": None}
        if reason:
            res["status"] = reason
        elif not args.execute:
            res["status"] = WOULD_REMOVE
        else:
            res["status"] = remove(base, extra, backup_dir, res)
        note = ""
        if not reason:
            chat = res.get("chat_idle_days")
            note = (f" (git {res['git_idle_days']}d, chat {'none' if chat is None else f'{chat}d'}, "
                    f"unmanaged {len(extra)} / {res.get('backup_bytes', 0) / 1e6:.1f} MB"
                    + (f", backup {res['backup']}" if res["backup"] else "") + ")")
        log(f"({i}/{len(items)}) {it['slug']} {it['branch'] or '-'} [{(it['tip'] or '-')[:8]}] "
            f"{os.path.basename(it['worktree'])} -> {res['status']}{note}")
        results.append(res)

    counts: dict[str, int] = {}
    for r in results:
        key = r["status"].split(":")[0]
        counts[key] = counts.get(key, 0) + 1
    write_json(args.out, {"task": "branch-fleet", "phase_or_step": "06-worktrees", "created_at": now_iso(),
                          "mode": mode, "params": params, "summary": counts,
                          "note": "restore: git -C <repo> worktree add <worktree> -b <branch> <tip>, then extract <backup> in that folder",
                          "results": results})
    log(f"done {mode}: {counts} -> {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
