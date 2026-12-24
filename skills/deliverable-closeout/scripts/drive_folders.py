#!/usr/bin/env python3
"""List folders (id, name, parents) so a file's folder path can be rebuilt from a Drive listing. Read-only.

usage:
  drive_folders.py --profile <gws-profile> --out .context/<d>/drive-folders-<profile>-<label>.json
                   [--drive-id <shared-drive-id>]

Scope: folders in My Drive owned by the profile's account, or every folder of the shared drive given
with --drive-id. Pair each output with the drive_index.py listing of the same scope;
audit_crosscheck.py joins them by profile.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gws_common import FOLDER_MIME, gws, log, now_iso, write_json  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--profile", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--drive-id")
    ap.add_argument("--page-size", type=int, default=1000)
    args = ap.parse_args()

    conds = [f"mimeType='{FOLDER_MIME}'", "trashed=false"]
    base = {"includeItemsFromAllDrives": True, "supportsAllDrives": True, "pageSize": args.page_size,
            "fields": "nextPageToken,files(id,name,parents,webViewLink)"}
    if args.drive_id:
        base.update(corpora="drive", driveId=args.drive_id)
    else:
        conds.append("'me' in owners")
        base.update(corpora="user")
    base["q"] = " and ".join(conds)

    scope = "shared-drive" if args.drive_id else "mydrive"
    log(f"start profile={args.profile} scope={scope}")
    folders, token, page = [], None, 0
    while True:
        params = dict(base, **({"pageToken": token} if token else {}))
        d = gws(args.profile, ["drive", "files", "list", "--params", json.dumps(params)])
        folders += d.get("files", [])
        page += 1
        log(f"progress page={page} total={len(folders)}")
        token = d.get("nextPageToken")
        if not token:
            break

    write_json(args.out, {"task": "deliverable-audit", "phase_or_step": "drive-folders", "created_at": now_iso(),
                          "profile": args.profile, "scope": scope, "drive_id": args.drive_id, "folders": folders})
    log(f"done folders={len(folders)} -> {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
