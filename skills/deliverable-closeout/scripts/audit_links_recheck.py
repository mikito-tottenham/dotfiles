#!/usr/bin/env python3
"""Second pass for links the repo's own profile could not reach: try the other profiles. Read-only.

usage:
  audit_links_recheck.py --in .context/<d>/20-link-check.json --out .context/<d>/21-link-recheck.json
                         [--profiles p1,p2,...] [--workers 8]

Purpose: tell "deleted or never shared" apart from "lives in another organization's Drive". Every id
that audit_links.py recorded as not_found_or_no_access / forbidden / error is fetched again with each
other profile (default: the profiles in the audit config; --profiles overrides). A hit is recorded
under ``visible_as`` with the profile that could read it. An id that no profile can read stays
unresolved; that still does not prove deletion (another member's private file looks the same).

Exit code 1 when a lookup ends as ``error``, 2 when the input or a profile is unusable.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from audit_links import UNRESOLVED, count_status, fail, lookup_all, preflight  # noqa: E402
from gws_common import load_json, log, now_iso, write_json  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--in", dest="inp", required=True, help="output of audit_links.py")
    ap.add_argument("--out", required=True)
    ap.add_argument("--profiles", help="comma-separated profiles to try (default: profiles in the link check)")
    ap.add_argument("--workers", type=int, default=8)
    args = ap.parse_args()

    lc = load_json(args.inp)
    if lc.get("extract_only") or "results" not in lc:
        fail(f"input error: {args.inp} has no lookup results (run audit_links.py without --extract-only)")
    profiles = [p.strip() for p in args.profiles.split(",") if p.strip()] if args.profiles else lc.get("profiles", [])
    unresolved = sorted(k for k, r in lc["results"].items() if r["status"] in UNRESOLVED)
    keys = sorted({(p, k.split(":", 1)[1]) for k in unresolved for p in profiles if p != k.split(":", 1)[0]})
    log(f"start: unresolved_ids={len(unresolved)} profiles={profiles} lookups={len(keys)} workers={args.workers}")

    results = {}
    if keys:
        preflight(sorted({p for p, _ in keys}))
        results = lookup_all(keys, args.workers)
    elif unresolved:
        log("no other profile to try; pass --profiles or add the other organizations' repos to the config")

    visible: dict[str, dict] = {}
    for k in unresolved:
        own, fid = k.split(":", 1)
        hits = {p: r for (p, i), r in results.items() if i == fid and p != own and r["status"] in ("ok", "trashed")}
        if hits:
            visible[k] = hits
    still = [k for k in unresolved if k not in visible]
    counts = count_status(results.values())
    write_json(args.out, {"task": "deliverable-audit", "phase_or_step": "21-link-recheck", "created_at": now_iso(),
                          "source": str(Path(args.inp).resolve()), "profiles": profiles, "counts": counts,
                          "visible_as": visible, "still_unresolved": still})
    log(f"done: resolved_in_other_profile={len(visible)} still_unresolved={len(still)} lookups={counts} -> {args.out}")
    if counts.get("error"):
        log(f"failed: {counts['error']} lookups could not be completed; rerun before reading the result")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
