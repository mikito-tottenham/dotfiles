#!/usr/bin/env python3
"""Convert an editable PPTX into Google Slides on Drive through gws-account.

usage:
  gslides_convert.py --profile <p> --pptx deck.pptx --name "<title>" --folder-id <id> [--results out.json]
  gslides_convert.py --profile <p> --pptx deck.pptx --file-id <presentationId> [--results out.json]

- --folder-id: create a new Google Slides file in that folder. If a Google Slides file with the same
  name already exists there, nothing is created (exit 3); pass its id with --file-id to replace it.
- --file-id: replace the content of that existing Google Slides file (same link). Use this only for a
  file the user asked to update; earlier content stays in the file's revision history.
- --dry-run: read-only lookup; reports what would happen.
Sharing settings are never changed (the file inherits the folder's permissions). The PPTX must hold
text as text (run doc-grill's check_sharpness.py on it first), and the result must be checked with
doc-grill's check_gslides.py and by eye in the editor view.
exit code: 0 = done / 2 = usage or API error / 3 = same name exists
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gws_common import OFFICE_MIMES, gws, log, now_iso, q_escape, write_json  # noqa: E402

SLIDES_MIME = "application/vnd.google-apps.presentation"
FIELDS = "id,name,mimeType,webViewLink,modifiedTime,parents"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--profile", required=True)
    ap.add_argument("--pptx", required=True)
    ap.add_argument("--name")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--folder-id")
    g.add_argument("--file-id")
    ap.add_argument("--results")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    src = Path(a.pptx).resolve()
    if src.suffix.lower() != ".pptx" or not src.is_file():
        print(f"not a .pptx file: {src}", file=sys.stderr)
        return 2
    if a.folder_id and not a.name:
        print("--name is required with --folder-id", file=sys.stderr)
        return 2
    upload = ["--upload", src.name, "--upload-content-type", OFFICE_MIMES[".pptx"]]
    log(f"start profile={a.profile} pptx={src.name} mode={'update' if a.file_id else 'create'} dry_run={a.dry_run}")

    try:
        if a.file_id:
            cur = gws(a.profile, ["drive", "files", "get", "--params",
                                  json.dumps({"fileId": a.file_id, "supportsAllDrives": True, "fields": FIELDS})])
            if cur.get("mimeType") != SLIDES_MIME:
                print(f"not a Google Slides file: {cur.get('name')} ({cur.get('mimeType')})", file=sys.stderr)
                return 2
            log(f"target name={cur.get('name')!r} modified={cur.get('modifiedTime')}")
            if a.dry_run:
                log("dry-run: would replace the content of this file")
                return 0
            body = {"name": a.name} if a.name else {}
            res = gws(a.profile, ["drive", "files", "update", "--params",
                                  json.dumps({"fileId": a.file_id, "supportsAllDrives": True, "fields": FIELDS}),
                                  "--json", json.dumps(body), *upload], cwd=str(src.parent), retries=1)
            status = "updated"
        else:
            q = (f"'{a.folder_id}' in parents and name='{q_escape(a.name)}' "
                 f"and mimeType='{SLIDES_MIME}' and trashed=false")
            found = gws(a.profile, ["drive", "files", "list", "--params", json.dumps({
                "q": q, "supportsAllDrives": True, "includeItemsFromAllDrives": True,
                "fields": "files(id,name,webViewLink,modifiedTime)", "pageSize": 10})]).get("files", [])
            if found:
                log(f"same name exists: id={found[0]['id']} modified={found[0].get('modifiedTime')} "
                    f"link={found[0].get('webViewLink')}")
                log("nothing created; pass --file-id to replace it, or choose another --name")
                return 3
            if a.dry_run:
                log(f"dry-run: would create {a.name!r} in folder {a.folder_id}")
                return 0
            res = gws(a.profile, ["drive", "files", "create", "--params",
                                  json.dumps({"supportsAllDrives": True, "fields": FIELDS}),
                                  "--json", json.dumps({"name": a.name, "mimeType": SLIDES_MIME,
                                                        "parents": [a.folder_id]}), *upload],
                      cwd=str(src.parent), retries=1)
            status = "created"
    except Exception as e:  # noqa: BLE001
        log(f"failed: {e}")
        return 2

    if res.get("mimeType") != SLIDES_MIME:
        log(f"failed: result is not Google Slides (mimeType={res.get('mimeType')}, id={res.get('id')})")
        return 2
    log(f"{status} id={res['id']} name={res.get('name')!r} modified={res.get('modifiedTime')}")
    print(res.get("webViewLink"))
    if a.results:
        write_json(a.results, {"status": status, "profile": a.profile, "src": str(src), "at": now_iso(), **res})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
