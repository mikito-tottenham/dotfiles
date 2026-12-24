"""Shared helpers for deliverable-closeout scripts. Standard library only.

Google Drive is reached only through ``gws-account <profile> drive ...`` (never bare ``gws``),
so the account boundary is explicit on every call.
"""
from __future__ import annotations

import hashlib
import json
import subprocess
import time
from datetime import datetime
from pathlib import Path

T0 = time.time()
FOLDER_MIME = "application/vnd.google-apps.folder"
OFFICE_MIMES = {
    ".pdf": "application/pdf",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}


def log(msg: str) -> None:
    print(f"[{datetime.now():%H:%M:%S} +{time.time() - T0:6.1f}s] {msg}", flush=True)


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def gws(profile: str, args: list[str], cwd: str | None = None, retries: int = 3, timeout: int = 300) -> dict:
    """Run gws-account and parse the JSON object on stdout. Retries are logged; the last error is raised."""
    last = ""
    for attempt in range(1, retries + 1):
        r = subprocess.run(["gws-account", profile, *args], capture_output=True, text=True, timeout=timeout, cwd=cwd)
        start = r.stdout.find("{")
        if r.returncode == 0 and start >= 0:
            return json.loads(r.stdout[start:])
        last = (r.stderr.strip() or r.stdout.strip())[-300:]
        log(f"retry profile={profile} op={' '.join(args[:3])} attempt={attempt}/{retries} rc={r.returncode} err={last!r}")
        if attempt < retries:
            time.sleep(3 * attempt)
    raise RuntimeError(f"gws-account {profile} {' '.join(args[:3])} failed: {last}")


def gws_try(profile: str, args: list[str], timeout: int = 120) -> tuple[dict | None, dict | None]:
    """Run gws-account once without raising: ``(doc, None)`` on success, ``(None, error)`` otherwise.

    For lookups where an API error is an answer rather than a failure (a 404 on ``files get`` means
    "deleted or not visible to this account"). ``error`` is ``{"code", "reason", "text"}``; code and
    reason come from the JSON error body and are None for a timeout or unparseable output. The caller
    decides what to retry and logs it.
    """
    try:
        r = subprocess.run(["gws-account", profile, *args], capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return None, {"code": None, "reason": "timeout", "text": f"timeout after {timeout}s"}
    doc = None
    start = r.stdout.find("{")
    if start >= 0:
        try:
            doc = json.loads(r.stdout[start:])
        except json.JSONDecodeError:
            doc = None
    if r.returncode == 0 and isinstance(doc, dict) and "error" not in doc:
        return doc, None
    err = doc.get("error") if isinstance(doc, dict) else None
    err = err if isinstance(err, dict) else {}
    code = err.get("code")
    return None, {"code": code if isinstance(code, int) else None, "reason": err.get("reason"),
                  "text": (r.stderr.strip() or r.stdout.strip())[-200:]}


def q_escape(s: str) -> str:
    return s.replace("\\", "\\\\").replace("'", "\\'")


def md5(path: str | Path) -> str:
    h = hashlib.md5()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def load_json(path: str | Path) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def write_json(path: str | Path, doc: dict) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
