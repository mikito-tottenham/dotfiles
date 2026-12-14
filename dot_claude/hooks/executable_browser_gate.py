#!/usr/bin/env python3
"""PreToolUse hook: ブラウザで外部サイトを開く前に、ブラウザ以外の経路を 1 回だけ検討させる。

agents-common「ブラウザ操作」の「ブラウザを開く前に API / CLI / MCP コネクタ / HTTP 取得を先に試す」
ルール（dotfiles ADR-0086）の補助 enforcement。判定は URL のホスト名と、セッションごとの
「案内済み」記録だけで行い、意味理解は持たない。

動作:
- 対象ツール（Claude in Chrome / アプリ内ブラウザの navigate・browser_batch・preview_start）の
  入力から URL を集め、ホスト名をサービス群（google-workspace / slack / github / ... / other）に分ける。
- そのセッションでまだ案内していない群があれば、その呼び出しを 1 回だけ拒否し、代わりの経路を返す。
  同じ呼び出しをもう一度実行すれば通る（ブラウザでしかできない操作を止めないため）。
- localhost / 127.0.0.1 / file: などローカルの URL と、URL を持たない呼び出しは対象外。
- session_id が取れない、状態ファイルを書けない場合は拒否せず、案内だけを出す。

状態: ~/.cache/claude-browser-gate/<session_id>.json（machine-local。7 日より古いものは消す）。
"""

from __future__ import annotations

import json
import os
import re
import sys
import time
from pathlib import Path

STATE_DIR = Path(os.environ.get("CLAUDE_BROWSER_GATE_DIR") or Path.home() / ".cache" / "claude-browser-gate")
MAX_AGE_SEC = 7 * 86400
LOCAL_HOST = re.compile(r"^(localhost|127\.0\.0\.1|0\.0\.0\.0|\[::1\]|.*\.localhost|.*\.test)(:\d+)?$")

# (群名, ホスト名の正規表現, 代わりの経路)
GROUPS: list[tuple[str, re.Pattern[str], str]] = [
    ("claude-artifact", re.compile(r"(^|\.)claude\.ai$"),
     "Artifact の中身は artifact 用のツール（read_artifact など）で読む。画面操作は claude.ai の設定変更など UI にしか無いものだけ"),
    ("google-workspace", re.compile(r"^(mail|calendar|drive|docs|sheets|slides|chat|groups|admin)\.google\.com$"),
     "Gmail / カレンダー / Drive / Docs / Sheets / Slides / 管理は `gws-account <profile> ...`（個人 Gmail の読み取りは profile `bail`）。"
     "Drive のファイル本体も gws で取得できる。プロファイルは gws-cli-runner skill の references/account-profiles.md"),
    ("slack", re.compile(r"(^|\.)slack\.com$"),
     "Slack は MCP コネクタ、または `slack-account <workspace> ...`"),
    ("github", re.compile(r"(^|\.)github\.com$"),
     "GitHub は `ghrun gh ...`（`ghrun gh api` を含む）"),
    ("freee", re.compile(r"(^|\.)freee\.co\.jp$"),
     "freee は freee の MCP コネクタ（API）。API に無い帳票・PDF だけ画面で取る"),
    ("moneyforward", re.compile(r"(^|\.)moneyforward\.com$"),
     "マネーフォワード クラウド会計は MCP コネクタ（API）"),
    ("cloudflare", re.compile(r"(^|\.)cloudflare\.com$"),
     "Cloudflare は `wrangler` と API。API トークンの権限が足りない操作だけ画面で行う"),
    ("gcp", re.compile(r"^console\.cloud\.google\.com$"),
     "Google Cloud は `gcloud`。OAuth 同意画面など CLI に無い設定だけ画面で行う"),
]
OTHER_HINT = (
    "ログイン不要の公開ページ（ヘルプ、官公庁、掲載ページ、記事）は `curl` や WebFetch で本文を取る。"
    "同じ形のページを 10 件以上読むならスクリプトにする"
)


def collect_urls(tool_input: dict) -> list[str]:
    urls: list[str] = []
    items = [tool_input]
    actions = tool_input.get("actions")
    if isinstance(actions, list):
        items += [a.get("input") for a in actions if isinstance(a, dict) and isinstance(a.get("input"), dict)]
    for item in items:
        url = item.get("url")
        if isinstance(url, str) and url.strip():
            urls.append(url.strip())
    return urls


def classify(url: str) -> tuple[str, str] | None:
    """URL を (群名, 案内文) にする。対象外（ローカル・履歴移動など）は None。"""
    if url in ("back", "forward"):
        return None
    lowered = url.lower()
    if lowered.startswith(("file:", "about:", "chrome:", "brave:", "data:", "blob:", "javascript:")):
        return None
    match = re.match(r"^(?:[a-z][a-z0-9+.-]*://)?([^/?#]+)", lowered)
    if not match:
        return None
    host = match.group(1).rsplit("@", 1)[-1]
    if LOCAL_HOST.match(host):
        return None
    host = host.split(":", 1)[0]
    for name, pattern, hint in GROUPS:
        if pattern.search(host):
            return name, hint
    return "other", OTHER_HINT


def load_seen(path: Path) -> set[str]:
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return set()
    return set(data) if isinstance(data, list) else set()


def prune(now: float) -> None:
    try:
        for entry in STATE_DIR.glob("*.json"):
            if now - entry.stat().st_mtime > MAX_AGE_SEC:
                entry.unlink()
    except OSError:
        pass


def emit(payload: dict) -> None:
    print(json.dumps(payload, ensure_ascii=False))


def main() -> int:
    raw = sys.stdin.read().strip()
    try:
        payload = json.loads(raw) if raw else {}
    except json.JSONDecodeError:
        return 0
    if not isinstance(payload, dict) or not isinstance(payload.get("tool_input"), dict):
        return 0
    hits: dict[str, str] = {}
    for url in collect_urls(payload["tool_input"]):
        found = classify(url)
        if found:
            hits.setdefault(found[0], found[1])
    if not hits:
        return 0

    session = payload.get("session_id")
    state_path = None
    seen: set[str] = set()
    if isinstance(session, str) and re.fullmatch(r"[A-Za-z0-9_.-]{1,128}", session):
        state_path = STATE_DIR / f"{session}.json"
        seen = load_seen(state_path)
    new = {name: hint for name, hint in hits.items() if name not in seen}
    if not new:
        return 0

    saved = False
    if state_path is not None:
        try:
            STATE_DIR.mkdir(parents=True, exist_ok=True)
            state_path.write_text(json.dumps(sorted(seen | set(new))))
            saved = True
            prune(time.time())
        except OSError as exc:
            print(f"[browser-gate] 状態ファイルを書けません: {exc}", file=sys.stderr)

    lines = "".join(f"\n- {name}: {hint}" for name, hint in new.items())
    message = (
        "[browser-gate] ブラウザを開く前に、ブラウザを使わない経路を先に検討してください"
        "（agents-common「ブラウザ操作」/ dotfiles ADR-0086）。" + lines +
        "\nブラウザでしかできない場合（UI にしか無い設定、ログイン済みの画面にしか無い情報、"
        "ユーザーがブラウザを指定した）は、理由を 1 行書いてから同じ呼び出しをもう一度実行すれば通ります"
        "（この案内は 1 セッションにつきサービス群ごとに 1 回だけ）。"
        "CLI / API で取れなかった理由が権限やスコープの不足なら、経路を足す提案を報告に含めてください。"
    )
    print(message, file=sys.stderr)
    if saved:
        emit({"hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": message,
        }})
    else:
        emit({"systemMessage": message,
              "hookSpecificOutput": {"hookEventName": "PreToolUse", "additionalContext": message}})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
