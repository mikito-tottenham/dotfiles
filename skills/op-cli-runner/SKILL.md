---
name: op-cli-runner
description: "Run 1Password CLI (`op`) through an observable wrapper and register, diff, or restore secret-backed files with `opmaterialize`, plus a read-only auth preflight for `oprun`, `ghrun gh`, `gws-account`, `slack-account`, and MCP connectors. Use on `account is not signed in`, `not_authed`, or before multi-service work. Use when asked to opコマンドを実行, opmaterializeで復元, secret-backed file を登録, VPN設定を1Passwordへ保存, 認証を確認して, 認証が切れた, gh が 401, gws が invalid_grant, Slack が繋がらない, MF の MCP が切れた, or 作業前に接続確認."
---

# OP CLI Runner

Use this skill for the execution mechanics of 1Password CLI commands, for 1Password-backed files restored with `opmaterialize` (`Secrets Manifest`), and for the read-only authentication preflight that precedes multi-service work.

## Core Rule

Run `op` through one direct wrapper path and let failures remain visible. Do not add Terminal, AppleScript, GUI, or shell-session fallback paths inside this skill; they obscure the real failure mode.

If `op whoami`, `op vault list`, or `opmaterialize diff` fails with `account is not signed in`, `promptError`, `authorization prompt dismissed`, `authorization timeout`, or a timeout, stop and report the classified failure from `summary.json`.

With the 1Password desktop app integration, `op whoami` never shows the authorization prompt: it reports `account is not signed in` until another `op` command has been authorized. Do not use `op whoami` alone as the sign-in check in scripts; use a metadata command that triggers the prompt, such as `op vault get <vault>` or `op vault list` (observed 2026-09-25).

## Safety

- Do not print secret values.
- Do not run `op read`, `op item get --reveal`, or commands expected to write secret values to stdout. The wrapper rejects known stdout-secret forms before execution.
- Prefer commands that write secrets directly to files, such as `op document get --out-file ...`, or workflows like `opmaterialize` that avoid printing secret contents.
- Treat `op://...` references as sensitive operational material. The wrapper redacts them from metadata, but avoid passing them through command lines when a file or env-file handoff is available.
- Save logs under `.context/<task>/`, not `/tmp`. The wrapper rejects `--output-dir` outside the command `--cwd` repository's `.context/` directory.

## Wrapper

Use the bundled wrapper instead of raw `op` for non-trivial work. Resolve `<skill-dir>` from the location of this `SKILL.md` (the installed skill directory, for example `~/.claude/skills/op-cli-runner` or `~/.agents/skills/op-cli-runner`):

```bash
python3 <skill-dir>/scripts/run_op_cli.py \
  --output-dir .context/<task>/op \
  --cwd /path/to/repo \
  -- opmaterialize diff
```

The wrapper writes:

- `command.redacted.json`: command arguments with `op://...` references redacted
- `run.log`: timestamped runner log and redacted subprocess output
- `summary.json`: mode, cwd, command metadata, exit code, elapsed time, and failure classification

Relative `--output-dir` values are resolved under `--cwd`, so `--cwd /repo --output-dir .context/task/op` writes to `/repo/.context/task/op`.

## Fake Validation Pattern

When testing this skill without live 1Password, set `--cwd` explicitly and treat `.context/<task>/` as relative to that `--cwd`. Prefer inline fake commands such as `sh -c 'echo account is not signed in >&2; exit 1'`; if a helper script is necessary, put it under `.context/<task>/helpers/`.

Treat a non-zero wrapper exit as a successful test when `summary.json.failure_kind` matches the expected failure. Use non-real dummy `op://...` values only when testing redaction or rejection, and do not save raw unsafe literals in helpers or scan artifacts. Build unsafe-looking test output from fragments when needed. Scan wrapper-generated artifacts such as `summary.json`, `command.redacted.json`, and `run.log`; save only scan exit code, counts, booleans, and redacted or empty output.

For rejection tests, passing a blocked `op` command to the wrapper is allowed because the wrapper rejects it before subprocess execution; report it as "not executed" rather than as a live `op` call. For guard/redaction validation, scan the whole `.context/<task>/` validation area, including externally captured guard stderr/stdout and wrapper artifacts, but never persist raw match lines containing unsafe literals.

## Direct Execution

Use the wrapper for direct execution:

```bash
python3 <skill-dir>/scripts/run_op_cli.py \
  --output-dir .context/<task>/op-whoami \
  -- op whoami --account my.1password.com
```

If the wrapper returns `auth_required`, `prompt_error`, `authorization_dismissed`, `auth_timeout`, or `timeout`, do not retry the same command repeatedly. Preserve the artifacts and fix the underlying 1Password CLI/session/app-integration issue outside this skill.

When the command is `op signin`, the wrapper verifies success with `op whoami --account <account>`. Treat `op signin` exit 0 as insufficient unless `whoami` confirms the session.

## Auth Preflight

Before work that depends on several authenticated routes (1Password, `ghrun gh`, `gws-account`, `slack-account`, MCP connectors), or when triaging an authentication error from any of them, follow `references/preflight.md`. It holds the procedure, the MCP connector identity checks, and the symptom table for gws / Slack / Chatwork / MoneyForward; `op` and `gh` symptoms stay in the global auth rules and in Failure Handling below.

```bash
python3 <skill-dir>/scripts/auth_preflight.py --json-out .context/<task>/auth-preflight.json
```

The script is read-only and, by default, never triggers a 1Password authorization prompt: `op whoami` (and `oprun slack-account <profile> auth status` when `~/.config/op/injected/slack.env` is missing) run only with `--with-op`; `slack-account <profile> auth status` reads the materialized token file without 1Password; `--offline` also skips the network checks (`ghrun gh api user`, `gws-account <profile> auth status`, `slack-account <profile> auth status`). Output carries status, domain, and workspace names only; tokens, `op://` references, and e-mail addresses are redacted. Exit 1 means at least one FAIL. MCP connectors cannot be checked from the script; use the read-only identity calls listed in the reference.

## Secret-Backed Files (`opmaterialize`)

To save, register, diff, or restore file-based secrets (VPN configs, dotenv files, private subagent definitions, and other files declared in the `Secrets Manifest` of the `Dotfiles Secrets` vault), read `references/materialize.md` first. It holds the manifest layout, the `out_path` rule (final deployed path, never a chezmoi source path), the one-file-per-`add` rule, and the restore and `--force` policy.

The tool is `scripts/opmaterialize` in this skill. `~/.local/bin/opmaterialize` (deployed by `chezmoi apply`) runs it from `~/.agents/skills/op-cli-runner`, `~/.claude/skills/op-cli-runner`, or `skills/op-cli-runner` under `chezmoi source-path`, in that order. The Restore Pattern below runs it through the wrapper.

## Restore Pattern

For 1Password-backed dotfiles:

1. Follow `references/materialize.md` for restore policy.
2. Use this skill's wrapper for execution:

   ```bash
   python3 <skill-dir>/scripts/run_op_cli.py \
     --output-dir .context/<task>/op-diff \
     --cwd "$(chezmoi source-path)" \
     --timeout-seconds 900 \
     -- opmaterialize diff
   ```

3. If `diff` exits `1`, that means missing or changed files exist. Run restore:

   ```bash
   python3 <skill-dir>/scripts/run_op_cli.py \
     --output-dir .context/<task>/op-restore \
     --cwd "$(chezmoi source-path)" \
     --timeout-seconds 900 \
     -- opmaterialize restore
   ```

4. If restore reports target conflicts, do not force overwrite silently. Ask for explicit confirmation before `opmaterialize restore --force`.
5. After restore, run `chezmoi apply` and drift checks through the owning dotfile workflow.

## Wrapper Availability

Treat a missing `opmaterialize` wrapper separately from 1Password authentication failures. If `opmaterialize` is not found or exits 127 before contacting 1Password, use the bundled script in this skill:

```bash
OP_ACCOUNT=my.1password.com \
OP_DOTFILES_MATERIALIZE_VAULT="Dotfiles Secrets" \
sh <skill-dir>/scripts/opmaterialize diff
```

Use this only for wrapper availability. Do not use it as an authentication fallback.

## Failure Handling

Classify failures from `summary.json.failure_kind`:

- `auth_required`: CLI is not signed in for the selected account.
- `prompt_error`: 1Password app integration prompt could not be displayed or completed from the current process.
- `authorization_dismissed`: the auth prompt was dismissed or not completed.
- `auth_timeout`: the auth prompt did not complete before 1Password CLI timed out.
- `signin_unverified`: `op signin` exited without error, but `op whoami` did not confirm a usable session.
- `timeout`: command exceeded the wrapper timeout.
- `rejected_secret_stdout`: command was not executed because it is known to print secret values to stdout.
- `command_failed`: command exited non-zero without a known auth signature.
- exit 127 from `opmaterialize`: wrapper missing or not on `PATH`; check wrapper availability before auth troubleshooting.
- output-dir guard failure: wrapper exits `2` before creating `summary.json`; correct `--output-dir` to live under `<cwd>/.context/` and rerun, or capture stderr/exit externally when testing the guard itself.

For recurring `prompt_error`, `auth_timeout`, or silent waits, do not add another fallback inside this skill. Report the failure and update the environment, 1Password app integration, or caller workflow so the direct command can succeed or fail deterministically.

If `op` starts failing immediately with `no active session` or `not currently signed in` right after the 1Password CLI binary was upgraded (for example by `brew upgrade` or `brew bundle`), treat it as a broken app-integration handshake, not an account problem. Recovery is environment-side: fully quit and reopen the 1Password desktop app, confirm Settings → Developer → "Integrate with 1Password CLI" is enabled, then verify with `op whoami --account <account>`. Do not loop `op signin` retries from a non-interactive session for this case.

## Validation

After changing this skill, run:

```bash
python3 <skill-dir>/scripts/run_op_cli.py --help
python3 -m py_compile <skill-dir>/scripts/run_op_cli.py <skill-dir>/scripts/auth_preflight.py
sh <skill-dir>/scripts/opmaterialize --help   # usage only; does not contact 1Password
python3 <skill-dir>/scripts/auth_preflight.py --offline   # exit 0 or 1; no e-mail, token, or op:// values in the output
scripts/skill-quick-validate skills/op-cli-runner   # from the dotfiles repo root
```
