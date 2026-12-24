#!/usr/bin/env python3
"""Extract Google Drive links from repository documents and check that each one still resolves. Read-only.

usage:
  audit_links.py --config .context/<d>/audit-config.json --out .context/<d>/20-link-check.json
                 [--only-repo NAME ...] [--ext md,mdx,html,...] [--workers 8] [--extract-only]

The config (format: references/audit.md) maps each repository to the gws-account profile of the
organization that owns it; nothing about repositories or accounts is built into this script.

Steps:
1. For every repo, scan git-tracked and untracked-but-not-ignored text files for drive.google.com /
   docs.google.com URLs and take the file or folder id from each.
2. Unless --extract-only, fetch every unique (profile, id) once with
   ``gws-account <profile> drive files get``.

Status per id: ``ok``, ``trashed``, ``not_found_or_no_access`` (Drive answers 404 both for a deleted
file and for one this account cannot see, so this is never recorded as "deleted"), ``forbidden``,
``error`` (still failing after 3 attempts). Exit code 1 when any id ends as ``error``, 2 when the
config or a profile is unusable (nothing was checked).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gws_common import gws, gws_try, load_json, log, now_iso, write_json  # noqa: E402

DEFAULT_EXT = "md,mdx,html,txt,csv,tsv,json,yaml,yml"
URL_RE = re.compile(r"https?://(?:drive|docs)\.google\.com/[A-Za-z0-9\-._~:/?#@!$&*+,;=%]+")
ID_RES = [
    re.compile(r"/(?:file|document|spreadsheets|presentation|forms|drawings)/(?:u/\d+/)?d/([A-Za-z0-9_-]{15,})"),
    re.compile(r"/folders/([A-Za-z0-9_-]{15,})"),
    re.compile(r"[?&]id=([A-Za-z0-9_-]{15,})"),
    re.compile(r"/d/([A-Za-z0-9_-]{15,})"),
]
GET_FIELDS = "id,name,mimeType,trashed,modifiedTime,md5Checksum,size,parents,driveId,webViewLink"
UNRESOLVED = ("not_found_or_no_access", "forbidden", "error")


def fail(msg: str) -> None:
    """Stop before anything was checked: log the reason and exit 2."""
    log(f"failed: {msg}")
    sys.exit(2)


def file_id(url: str) -> str | None:
    for rx in ID_RES:
        m = rx.search(url)
        if m:
            return m.group(1)
    return None


def load_config(path: str) -> dict:
    """Read the audit config and normalize it. Exits 2 with the reason when it is unusable."""
    cfg = load_json(path)
    repos, seen = [], set()
    for r in cfg.get("repos") or []:
        missing = [k for k in ("name", "root", "profile") if not r.get(k)]
        if missing:
            fail(f"config error: repo entry {r.get('name', '?')!r} lacks {missing} ({path})")
        if r["name"] in seen:
            fail(f"config error: duplicate repo name {r['name']!r} ({path})")
        seen.add(r["name"])
        repos.append({"name": r["name"], "root": os.path.expanduser(r["root"]), "profile": r["profile"]})
    if not repos:
        fail(f"config error: no repos in {path}")
    areas = cfg.get("deliverable_areas") or {}
    if not isinstance(areas, dict) or any(not isinstance(v, list) for v in areas.values()):
        fail(f"config error: deliverable_areas must map a profile to a list of strings ({path})")
    return {"repos": repos, "deliverable_areas": areas}


def preflight(profiles: list[str]) -> None:
    """One cheap call per profile so broken auth stops the run before hundreds of lookups fail."""
    for p in profiles:
        try:
            gws(p, ["drive", "about", "get", "--params", json.dumps({"fields": "kind"})], timeout=60)
        except (RuntimeError, subprocess.TimeoutExpired) as e:
            fail(f"preflight profile={p}: {e}. Nothing was checked; fix the profile's auth "
                 "(gws-cli-runner references/account-profiles.md) and rerun")
        log(f"preflight profile={p} ok")


def drive_lookup(profile: str, fid: str) -> dict:
    """files.get for one id. 404 and 403 are answers (no retry); rate limits, 5xx and timeouts retry 3 times."""
    params = json.dumps({"fileId": fid, "fields": GET_FIELDS, "supportsAllDrives": True})
    err: dict = {}
    for attempt in range(1, 4):
        doc, err = gws_try(profile, ["drive", "files", "get", "--params", params])
        if doc is not None and "id" in doc:
            return {"status": "trashed" if doc.get("trashed") else "ok", "meta": doc}
        err = err or {"code": None, "reason": "no id in response", "text": ""}
        if err["code"] == 404:
            return {"status": "not_found_or_no_access", "error": err["text"]}
        if err["code"] == 403 and "ratelimit" not in str(err["reason"]).lower():
            return {"status": "forbidden", "error": err["text"]}
        if attempt < 3:
            log(f"retry profile={profile} id={fid[:6]}.. attempt={attempt}/3 code={err['code']} "
                f"reason={err['reason']} next_wait={3 * attempt}s")
            time.sleep(3 * attempt)
    log(f"gave up profile={profile} id={fid[:6]}.. after 3 attempts code={err.get('code')} reason={err.get('reason')}")
    return {"status": "error", "error": err.get("text", "")}


def lookup_all(keys: list[tuple[str, str]], workers: int) -> dict[tuple[str, str], dict]:
    """Fetch every (profile, id) with progress logs. Never raises for a single lookup."""
    results: dict[tuple[str, str], dict] = {}
    t0 = time.time()
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(drive_lookup, p, i): (p, i) for p, i in keys}
        for done, fut in enumerate(as_completed(futs), 1):
            try:
                results[futs[fut]] = fut.result()
            except Exception as e:  # noqa: BLE001 - one broken lookup must not hide the others
                results[futs[fut]] = {"status": "error", "error": repr(e)[:200]}
            if done % 50 == 0 or done == len(keys):
                log(f"progress {done}/{len(keys)} {count_status(results.values())} elapsed={time.time() - t0:.0f}s")
    return results


def count_status(results) -> dict[str, int]:
    c: dict[str, int] = {}
    for r in results:
        c[r["status"]] = c.get(r["status"], 0) + 1
    return dict(sorted(c.items()))


def extract(repo: dict, exts: set[str]) -> tuple[list[dict], list[dict], int]:
    """Return (occurrences, urls without an id, files scanned) for one repo."""
    r = subprocess.run(["git", "-C", repo["root"], "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
                       capture_output=True, text=True)
    if r.returncode != 0:
        fail(f"config error: repo {repo['name']!r}: git ls-files failed in {repo['root']}: {r.stderr.strip()[-200:]}")
    occ, no_id, scanned = [], [], 0
    for rel in sorted({p for p in r.stdout.split("\0") if p}):
        full = os.path.join(repo["root"], rel)
        if os.path.splitext(rel)[1].lower() not in exts or not os.path.isfile(full):
            continue
        scanned += 1
        with open(full, encoding="utf-8", errors="replace") as f:
            for n, line in enumerate(f, 1):
                for m in URL_RE.finditer(line):
                    url = m.group(0).rstrip(".,;:")
                    fid = file_id(url)
                    row = {"repo": repo["name"], "file": rel, "line": n, "url": url}
                    if fid:
                        occ.append(dict(row, profile=repo["profile"], id=fid))
                    else:
                        no_id.append(row)
    return occ, no_id, scanned


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", required=True, help="audit config JSON (references/audit.md)")
    ap.add_argument("--out", required=True)
    ap.add_argument("--only-repo", action="append", default=[], help="limit to this repo name (repeatable)")
    ap.add_argument("--ext", default=DEFAULT_EXT, help=f"file extensions to scan (default: {DEFAULT_EXT})")
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--extract-only", action="store_true", help="list the links without calling Drive")
    args = ap.parse_args()

    cfg = load_config(args.config)
    unknown = sorted(set(args.only_repo) - {r["name"] for r in cfg["repos"]})
    if unknown:
        fail(f"config error: --only-repo {unknown} not in {args.config}")
    repos = [r for r in cfg["repos"] if not args.only_repo or r["name"] in args.only_repo]
    exts = {"." + e.strip().lower().lstrip(".") for e in args.ext.split(",") if e.strip()}
    log(f"start: repos={len(repos)} ext={sorted(exts)} extract_only={args.extract_only}")

    occ, no_id, per_repo = [], [], {}
    for i, repo in enumerate(repos, 1):
        o, n, scanned = extract(repo, exts)
        occ += o
        no_id += n
        per_repo[repo["name"]] = {"profile": repo["profile"], "files_scanned": scanned, "occurrences": len(o),
                                  "unique_ids": len({x["id"] for x in o}), "no_id": len(n)}
        log(f"extract {i}/{len(repos)} repo={repo['name']} profile={repo['profile']} files={scanned} "
            f"links={len(o)} unique_ids={per_repo[repo['name']]['unique_ids']} no_id={len(n)}")

    keys = sorted({(o["profile"], o["id"]) for o in occ})
    results: dict[tuple[str, str], dict] = {}
    if args.extract_only:
        log(f"extract only: occurrences={len(occ)} unique(profile,id)={len(keys)}; Drive was not called")
    elif keys:
        preflight(sorted({p for p, _ in keys}))
        log(f"lookup start: unique(profile,id)={len(keys)} workers={args.workers}")
        results = lookup_all(keys, args.workers)

    counts = count_status(results.values())
    write_json(args.out, {
        "task": "deliverable-audit", "phase_or_step": "20-link-check", "created_at": now_iso(),
        "config": os.path.abspath(args.config), "extract_only": args.extract_only,
        "profiles": sorted({r["profile"] for r in cfg["repos"]}), "repos": per_repo, "counts": counts,
        "occurrences": occ, "results": {f"{p}:{i}": v for (p, i), v in results.items()}, "no_id": no_id})
    log(f"done: occurrences={len(occ)} unique={len(keys)} no_id={len(no_id)} {counts} -> {args.out}")
    if counts.get("error"):
        log(f"failed: {counts['error']} ids could not be checked (see results[].error); rerun before reading the result")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
