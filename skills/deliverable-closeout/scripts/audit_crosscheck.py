#!/usr/bin/env python3
"""Cross-check local deliverables, Drive listings and the Drive links in repo documents. Local files only.

usage:
  audit_crosscheck.py --config .context/<d>/audit-config.json --dir .context/<d> --out .context/<d>/30-crosscheck.json
                      [--links <20-link-check.json>] [--recheck <21-link-recheck.json>]

Reads from --dir (file names and config format: references/audit.md):
  inv/<repo name>.json      deliverable_inventory.py output, one per repo in the config
  drive-index-*.json        drive_index.py output (any number per profile)
  drive-folders-*.json      drive_folders.py output (same scopes as the listings)
  20-link-check.json        audit_links.py output (--links overrides; --extract-only output is enough
                            for the index checks, but then link status is "not_checked")
  21-link-recheck.json      audit_links_recheck.py output (optional; --recheck overrides)

Writes three sections:
  repos   each local deliverable as drive_and_index / drive_not_indexed / name_only_not_indexed /
          not_in_drive, plus files that look like versions of one document
  drive   per profile, files under the configured deliverable areas that no audited repo links to,
          identical content stored twice, same name twice in one folder, version families
  links   per repo, link counts by status and the links that did not resolve

A repo or profile whose inputs are missing is listed under ``skipped`` with the reason and is not
classified, so a missing listing is never reported as "not in Drive". This script calls nothing
outside the local files.
"""
from __future__ import annotations

import argparse
import os
import re
import sys
import unicodedata
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from audit_links import UNRESOLVED, fail, load_config  # noqa: E402
from gws_common import load_json, log, now_iso, write_json  # noqa: E402

VER_RE = re.compile(
    r"(?i)(?:[_\-\s　]*(?:v\d+(?:[._]\d+)*|ver\d+|rev\d+|最終版?|final|draft|ドラフト|修正版|更新版|訂正前|訂正版|改訂版|"
    r"たたき台|案|\(\d+\)|（\d+）|のコピー|copy))+")
DATE_RE = re.compile(r"(?:20)?[2-9]\d[-_]?(?:0[1-9]|1[0-2])[-_]?(?:[0-2]\d|3[01])")


def nfc(s: str) -> str:
    return unicodedata.normalize("NFC", s)


def stem(name: str) -> str:
    return nfc(os.path.splitext(name)[0]).strip()


def family(name: str) -> str:
    """Name with dates and version words removed; files sharing it are probably versions of one document."""
    s = VER_RE.sub("", DATE_RE.sub("", stem(name)))
    return re.sub(r"[\s_\-　]+", "", s).lower()


def short_mime(mime: str) -> str:
    return mime.split("/")[-1].split(".")[-1]


def load_listings(d: Path) -> tuple[dict[str, list[dict]], dict[str, dict[str, dict]]]:
    """Return (files per profile with _scope and _path, folders per profile) from the listings in d."""
    folders: dict[str, dict[str, dict]] = defaultdict(dict)
    for p in sorted(d.glob("drive-folders-*.json")):
        doc = load_json(p)
        for f in doc.get("folders", []):
            folders[doc["profile"]][f["id"]] = f
    drive: dict[str, dict[str, dict]] = defaultdict(dict)
    for p in sorted(d.glob("drive-index-*.json")):
        doc = load_json(p)
        scope = "shared" if doc.get("drive_id") else "my"
        for f in doc.get("files", []):
            drive[doc["profile"]].setdefault(f["id"], dict(f, _scope=scope))
    out: dict[str, list[dict]] = {}
    for prof, files in drive.items():
        for f in files.values():
            parts, cur, seen = [], (f.get("parents") or [None])[0], set()
            while cur and cur in folders[prof] and cur not in seen:
                seen.add(cur)
                parts.append(folders[prof][cur]["name"])
                cur = (folders[prof][cur].get("parents") or [None])[0]
            f["_path"] = "/".join(reversed(parts))
        out[prof] = list(files.values())
    return out, folders


def check_repo(name: str, items: list[dict], files: list[dict], linked: dict[str, set[str]]) -> dict:
    """Classify one repo's local deliverables against the Drive listing of its profile."""
    by_md5, by_stem = defaultdict(list), defaultdict(list)
    for f in files:
        if f.get("md5Checksum"):
            by_md5[f["md5Checksum"]].append(f)
        by_stem[stem(f["name"])].append(f)
    rows = []
    for it in items:
        base = os.path.basename(it["path"])
        m_md5 = by_md5.get(it["md5"], [])
        m_name = [f for f in by_stem.get(stem(base), []) if f not in m_md5]
        indexed = [f["id"] for f in m_md5 + m_name if name in linked.get(f["id"], ())]
        cls = ("drive_and_index" if indexed else "drive_not_indexed" if m_md5
               else "name_only_not_indexed" if m_name else "not_in_drive")
        rows.append({"path": nfc(it["path"]), "git": it["status"], "mtime": it["mtime"], "size": it["size"],
                     "class": cls, "family": family(base),
                     "drive_md5": [{"id": f["id"], "name": f["name"], "path": f["_path"], "scope": f["_scope"]} for f in m_md5],
                     "drive_name": [{"id": f["id"], "name": f["name"], "path": f["_path"],
                                     "mime": short_mime(f["mimeType"])} for f in m_name],
                     "indexed_ids": indexed})
    counts: dict[str, int] = defaultdict(int)
    fam = defaultdict(list)
    for r in rows:
        counts[r["class"]] += 1
        fam[(os.path.dirname(r["path"]), r["family"], os.path.splitext(r["path"])[1].lower())].append(r["path"])
    return {"counts": dict(sorted(counts.items())), "git_tracked": sum(1 for r in rows if r["git"] == "tracked"),
            "files": rows, "version_families": [sorted(v) for v in fam.values() if len(v) > 1]}


def check_drive(files: list[dict], areas: list[str], linked: dict[str, set[str]]) -> dict:
    """Look at the Drive files under the deliverable areas of one profile."""
    area = [f for f in files if any(a in f["_path"] for a in areas)]

    def slim(f: dict) -> dict:
        return {"id": f["id"], "name": f["name"], "path": f["_path"], "modified": f.get("modifiedTime", "")[:10],
                "mime": short_mime(f["mimeType"]), "linked_from": sorted(linked.get(f["id"], ()))}

    md5s, same_name, fam = defaultdict(list), defaultdict(list), defaultdict(list)
    for f in area:
        if f.get("md5Checksum"):
            md5s[f["md5Checksum"]].append(f)
        same_name[(f["_path"], nfc(f["name"]))].append(f)
        fam[(f["_path"], family(f["name"]), f["mimeType"])].append(f)
    unref = [f for f in area if f["id"] not in linked]
    return {"total_listed": len(files), "deliverable_area": len(area), "area_unreferenced": len(unref),
            "unreferenced": sorted((slim(f) for f in unref), key=lambda x: (x["path"], x["name"])),
            "dup_md5": [[slim(f) for f in v] for v in md5s.values() if len(v) > 1],
            "same_name_same_folder": [[slim(f) for f in v] for v in same_name.values() if len(v) > 1],
            "version_families": [sorted((slim(f) for f in v), key=lambda x: x["name"]) for v in fam.values() if len(v) > 1]}


def check_links(lc: dict, recheck: dict | None) -> dict:
    """Per-repo link counts by status, with the links that did not resolve and where they are written."""
    res = lc.get("results") or {}
    visible = (recheck or {}).get("visible_as") or {}
    per: dict[str, dict] = {}
    for o in lc["occurrences"]:
        key = f"{o['profile']}:{o['id']}"
        r = res.get(key)
        status = r["status"] if r else "not_checked"
        if status in UNRESOLVED and key in visible:
            status = "other_profile"
        d = per.setdefault(o["repo"], {"occurrences": 0, "ids": defaultdict(set), "bad": {}})
        d["occurrences"] += 1
        d["ids"][status].add(o["id"])
        if status not in ("ok", "not_checked"):
            hits = visible.get(key, {})
            meta = (r or {}).get("meta") or next((h["meta"] for h in hits.values()), {})
            b = d["bad"].setdefault(o["id"], {"id": o["id"], "status": status, "name": meta.get("name"),
                                              "visible_as": sorted(hits), "where": []})
            b["where"].append(f"{o['file']}:{o['line']}")
    return {repo: {"occurrences": d["occurrences"], "unique": {k: len(v) for k, v in sorted(d["ids"].items())},
                   "bad": sorted(d["bad"].values(), key=lambda x: (x["status"], x["where"][0]))}
            for repo, d in sorted(per.items())}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", required=True, help="audit config JSON (references/audit.md)")
    ap.add_argument("--dir", required=True, help="audit directory holding inv/, drive-index-*.json, drive-folders-*.json")
    ap.add_argument("--out", required=True)
    ap.add_argument("--links", help="audit_links.py output (default: <dir>/20-link-check.json)")
    ap.add_argument("--recheck", help="audit_links_recheck.py output (default: <dir>/21-link-recheck.json if present)")
    args = ap.parse_args()

    d = Path(args.dir)
    cfg = load_config(args.config)
    links_path = Path(args.links) if args.links else d / "20-link-check.json"
    if not links_path.exists():
        fail(f"input error: {links_path} not found. Run audit_links.py first (--extract-only is enough for the index checks)")
    recheck_path = Path(args.recheck) if args.recheck else d / "21-link-recheck.json"
    if args.recheck and not recheck_path.exists():
        fail(f"input error: {recheck_path} not found")
    lc = load_json(links_path)
    recheck = load_json(recheck_path) if recheck_path.exists() else None
    drive, folders = load_listings(d)
    log(f"start: repos={len(cfg['repos'])} links={links_path.name} recheck={recheck_path.name if recheck else 'none'} "
        f"listings={ {p: len(v) for p, v in sorted(drive.items())} } folders={ {p: len(v) for p, v in sorted(folders.items())} }")

    linked: dict[str, set[str]] = defaultdict(set)  # Drive id -> repos whose documents link to it
    for o in lc["occurrences"]:
        linked[o["id"]].add(o["repo"])

    out: dict = {"task": "deliverable-audit", "phase_or_step": "30-crosscheck", "created_at": now_iso(),
                 "repos": {}, "drive": {}, "links": {}, "skipped": []}

    def skip(kind: str, name: str, reason: str) -> None:
        out["skipped"].append({"kind": kind, "name": name, "reason": reason})
        log(f"skip {kind}={name}: {reason}")

    for i, repo in enumerate(cfg["repos"], 1):
        inv = d / "inv" / f"{repo['name']}.json"
        if not inv.exists():
            skip("repo", repo["name"], f"no inventory ({inv.name}); run deliverable_inventory.py")
        elif repo["profile"] not in drive:
            skip("repo", repo["name"], f"no drive-index listing for profile {repo['profile']}; run drive_index.py")
        else:
            res = check_repo(repo["name"], load_json(inv)["items"], drive[repo["profile"]], linked)
            out["repos"][repo["name"]] = dict(profile=repo["profile"], **res)
            log(f"repo {i}/{len(cfg['repos'])} {repo['name']} files={len(res['files'])} {res['counts']}")

    for prof in sorted({r["profile"] for r in cfg["repos"]}):
        areas = [a for a in cfg["deliverable_areas"].get(prof, []) if a]
        if not areas:
            skip("drive", prof, "no deliverable_areas for this profile in the config")
        elif prof not in drive:
            skip("drive", prof, "no drive-index listing; run drive_index.py")
        elif not folders.get(prof):
            skip("drive", prof, "no drive-folders listing, so folder paths are unknown; run drive_folders.py")
        else:
            out["drive"][prof] = check_drive(drive[prof], areas, linked)

    out["links"] = check_links(lc, recheck)
    write_json(args.out, out)

    print("== local deliverables vs Drive vs index ==")
    for name, r in out["repos"].items():
        print(f"{name:32s} files={len(r['files']):4d} git_tracked={r['git_tracked']:4d} {r['counts']} "
              f"version_families={len(r['version_families'])}")
    print("== Drive deliverable areas ==")
    for prof, r in out["drive"].items():
        print(f"{prof:14s} listed={r['total_listed']:5d} area={r['deliverable_area']:4d} "
              f"unreferenced={r['area_unreferenced']:4d} dup_md5={len(r['dup_md5'])} "
              f"same_name={len(r['same_name_same_folder'])} version_families={len(r['version_families'])}")
    print("== links ==")
    for name, r in out["links"].items():
        print(f"{name:32s} occurrences={r['occurrences']:5d} unique={r['unique']}")
    log(f"done: repos={len(out['repos'])} drive_profiles={len(out['drive'])} link_repos={len(out['links'])} "
        f"skipped={len(out['skipped'])} -> {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
