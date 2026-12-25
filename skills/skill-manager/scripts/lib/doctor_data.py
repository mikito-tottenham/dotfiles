#!/usr/bin/env python3
from __future__ import annotations

import argparse
import fnmatch
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from common import (
    build_skill_identity,
    build_skill_source_key,
    build_system_skills,
    compute_codex_status,
    declared_skill_files,
    detect_source_collisions,
    load_codex_cached_plugins,
    load_codex_enabled_plugins,
    load_codex_marketplaces,
    load_json,
    load_manifest_links,
    load_optional_json,
    parse_frontmatter,
    valid_skill_collection,
    valid_skill_target,
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--git-root", default="")
    return parser.parse_args()


ARGS = parse_args()
GIT_ROOT = Path(ARGS.git_root).resolve() if ARGS.git_root else None
CLAUDE_HOME = Path(os.environ.get("SKILL_MANAGER_CLAUDE_HOME", "~/.claude")).expanduser()
CODEX_HOME = Path(os.environ.get("SKILL_MANAGER_CODEX_HOME", "~/.codex")).expanduser()
AGENTS_HOME = Path(os.environ.get("SKILL_MANAGER_AGENTS_HOME", "~/.agents")).expanduser()
SKILL_CREATOR_HOME = Path(
    os.environ.get("SKILL_MANAGER_SKILL_CREATOR_HOME", "~/.codex/skills/.system/skill-creator")
).expanduser()

RESULT: dict[str, Any] = {
    "summary": {"pass": 0, "warn": 0, "fail": 0},
    "checks": {},
    "errors": [],
    "project_root": str(GIT_ROOT) if GIT_ROOT else None,
}


def add_error(code: str, path: str | Path, reason: str) -> None:
    RESULT["errors"].append({"code": code, "path": str(path), "reason": str(reason)})


SYSTEM_SKILLS = build_system_skills(CODEX_HOME)
GLOBAL_LINKS = load_manifest_links(CODEX_HOME / "skills" / ".skill-manager-sync.json", add_error)
PROJECT_LINKS = (
    load_manifest_links(GIT_ROOT / ".agents" / "skills" / ".skill-manager-sync.json", add_error)
    if GIT_ROOT
    else {}
)
CODEX_MARKETPLACES = load_codex_marketplaces(CODEX_HOME, add_error)
CODEX_ENABLED_PLUGINS = load_codex_enabled_plugins(CODEX_HOME, add_error)
CODEX_CACHED_PLUGINS = load_codex_cached_plugins(CODEX_HOME, add_error)


def codex_status(name: str, scope: str) -> str:
    return compute_codex_status(
        name=name,
        scope=scope,
        git_root=GIT_ROOT,
        codex_home=CODEX_HOME,
        agents_home=AGENTS_HOME,
        global_links=GLOBAL_LINKS,
        project_links=PROJECT_LINKS,
        system_skills=SYSTEM_SKILLS,
    )


def add_check(category: str, status: str, code: str, path: str | Path, reason: str, subject: str, scope: str) -> None:
    RESULT["checks"].setdefault(category, []).append(
        {
            "status": status,
            "code": code,
            "path": str(path),
            "reason": reason,
            "subject": subject,
            "scope": scope,
        }
    )
    RESULT["summary"][status] += 1


def add_pass_if_empty(category: str, reason: str, scope: str, subject: str) -> None:
    if not RESULT["checks"].get(category):
        add_check(category, "pass", "NO_ISSUES", "", reason, subject, scope)


def load_plugin_inventory() -> tuple[dict[str, Any], dict[str, Any]]:
    installed_data = load_json(CLAUDE_HOME / "plugins" / "installed_plugins.json", add_error)
    marketplaces_data = load_json(CLAUDE_HOME / "plugins" / "known_marketplaces.json", add_error)
    installed_plugins = installed_data.get("plugins", {}) if isinstance(installed_data, dict) else {}
    marketplaces = marketplaces_data if isinstance(marketplaces_data, dict) else {}
    return installed_plugins, marketplaces


def check_marketplace_plugins() -> None:
    installed_plugins, marketplaces = load_plugin_inventory()
    for plugin_key, entries in installed_plugins.items():
        entry = entries[0] if isinstance(entries, list) and entries else {}
        plugin_name, _, marketplace_name = plugin_key.partition("@")
        subject = plugin_key
        install_path = Path(entry.get("installPath", "")) if entry.get("installPath") else None
        marketplace_info = marketplaces.get(marketplace_name)
        if marketplace_info is None:
            add_check("marketplace_plugins", "fail", "MARKETPLACE_UNKNOWN", plugin_key, "marketplace metadata missing", subject, "global")
            continue
        manifest_path = Path(marketplace_info.get("installLocation", "")) / ".claude-plugin" / "marketplace.json"
        manifest = load_json(manifest_path, add_error)
        plugin_def = None
        if isinstance(manifest, dict):
            plugin_def = next((item for item in manifest.get("plugins", []) if item.get("name") == plugin_name), None)
        if not install_path or not install_path.exists():
            add_check("marketplace_plugins", "fail", "PLUGIN_INSTALL_PATH_MISSING", install_path or "", "installPath missing", subject, "global")
            continue
        if not manifest_path.exists():
            add_check("marketplace_plugins", "fail", "PLUGIN_MANIFEST_MISSING", manifest_path, "marketplace manifest missing", subject, "global")
            continue
        if plugin_def is None:
            add_check("marketplace_plugins", "fail", "PLUGIN_NOT_IN_MANIFEST", manifest_path, "installed plugin missing from manifest", subject, "global")
            continue
        skills = plugin_def.get("skills")
        if skills is None:
            # `skills` is optional: Claude Code scans the plugin's default `skills/` directory, and a plugin may ship no skill at all.
            add_check("marketplace_plugins", "pass", "PLUGIN_OK", install_path, "plugin installPath and manifest are healthy (no skills listed in the marketplace entry; the default skills/ directory applies)", subject, "global")
            continue
        missing_skill = False
        for skill_ref in skills:
            skill_dir = install_path / str(skill_ref).lstrip("./")
            skill_md = skill_dir / "SKILL.md"
            if not skill_md.exists():
                missing_skill = True
                add_check(
                    "marketplace_plugins",
                    "fail",
                    "PLUGIN_SKILL_MISSING",
                    skill_md,
                    "plugin skill SKILL.md missing",
                    f"{subject}:{skill_dir.name}",
                    "global",
                )
        if not missing_skill:
            add_check("marketplace_plugins", "pass", "PLUGIN_OK", install_path, "plugin installPath and manifest are healthy", subject, "global")


def check_codex_plugins() -> None:
    plugin_keys = set(CODEX_ENABLED_PLUGINS) | set(CODEX_CACHED_PLUGINS)
    for marketplace in CODEX_MARKETPLACES.values():
        plugin_keys.update(f"{name}@{marketplace['name']}" for name in marketplace.get("plugins", {}))

    for plugin_key in sorted(plugin_keys):
        plugin_name, _, marketplace_name = plugin_key.partition("@")
        enabled_entry = CODEX_ENABLED_PLUGINS.get(plugin_key, {})
        cached_entry = CODEX_CACHED_PLUGINS.get(plugin_key, {})
        marketplace_entry = CODEX_MARKETPLACES.get(marketplace_name, {})
        marketplace_plugin = marketplace_entry.get("plugins", {}).get(plugin_name)
        enabled = bool(enabled_entry.get("enabled"))
        cached = bool(cached_entry)

        if enabled and marketplace_entry == {} and not cached:
            add_check("codex_plugins", "fail", "CODEX_PLUGIN_UNKNOWN", plugin_key, "enabled plugin is not present in marketplace metadata or cache", plugin_key, "global")
            continue
        if enabled and not cached:
            add_check("codex_plugins", "fail", "CODEX_PLUGIN_CACHE_MISSING", plugin_key, "enabled plugin has no local cache entry", plugin_key, "global")
            continue
        if not cached:
            add_check("codex_plugins", "pass", "CODEX_PLUGIN_AVAILABLE", marketplace_entry.get("manifest_path", ""), "plugin is available via configured marketplace", plugin_key, "global")
            continue

        plugin_path = Path(cached_entry.get("cache_path", ""))
        manifest = cached_entry.get("plugin_manifest")
        if not isinstance(manifest, dict):
            add_check("codex_plugins", "fail", "CODEX_PLUGIN_MANIFEST_INVALID", cached_entry.get("plugin_json_path", ""), "plugin.json missing or invalid", plugin_key, "global")
            continue

        declared_paths = [("skills", path_str) for path_str in cached_entry.get("skills_paths", [])]
        declared_paths += [
            ("apps", cached_entry.get("apps_path")),
            ("mcp_servers", cached_entry.get("mcp_servers_path")),
        ]
        missing_declared = False
        for label, path_str in declared_paths:
            if not path_str:
                continue
            path = Path(path_str)
            if not path.exists():
                add_check("codex_plugins", "fail", f"CODEX_PLUGIN_{label.upper()}_MISSING", path, f"declared {label} path is missing", plugin_key, "global")
                missing_declared = True

        if missing_declared:
            continue

        if enabled:
            add_check("codex_plugins", "pass", "CODEX_PLUGIN_ENABLED", plugin_path, "enabled Codex plugin cache is healthy", plugin_key, "global")
        elif marketplace_plugin is not None:
            add_check("codex_plugins", "pass", "CODEX_PLUGIN_CACHE_OK", plugin_path, "cached Codex plugin matches configured marketplace", plugin_key, "global")
        elif cached_entry.get("remote_install_marker"):
            # Installed by Codex from its remote catalog: tracked by the marker file, not by config.toml or a local marketplace.
            add_check("codex_plugins", "pass", "CODEX_PLUGIN_REMOTE_INSTALLED", plugin_path, "cached Codex plugin carries Codex's remote install marker", plugin_key, "global")
        else:
            add_check("codex_plugins", "warn", "CODEX_PLUGIN_CACHE_UNTRACKED", plugin_path, "cached Codex plugin is not present in configured marketplace metadata", plugin_key, "global")


def check_registry_health() -> None:
    registry_path = CLAUDE_HOME / "skill-sources.json"
    registry = load_optional_json(registry_path, add_error)
    if registry is None:
        if registry_path.exists():
            add_check("registry", "fail", "REGISTRY_JSON_INVALID", registry_path, "skill-sources.json could not be parsed", "skill-sources.json", "global")
            return
        add_check("registry", "pass", "REGISTRY_ABSENT", registry_path, "skill-sources.json not present", "skill-sources.json", "global")
        return
    if not isinstance(registry, dict):
        add_check("registry", "fail", "REGISTRY_INVALID", registry_path, "registry must be a JSON object", "skill-sources.json", "global")
        return
    if registry.get("schema_version") != 2:
        add_check("registry", "fail", "REGISTRY_SCHEMA_INVALID", registry_path, "schema_version must be 2", "skill-sources.json", "global")
    sources = registry.get("sources", [])
    if not isinstance(sources, list):
        add_check("registry", "fail", "REGISTRY_SOURCES_INVALID", registry_path, "sources must be a list", "skill-sources.json", "global")
        sources = []
    for source in sources:
        if not isinstance(source, dict):
            add_check("registry", "fail", "REGISTRY_SOURCE_INVALID", registry_path, "source entry must be an object", "skill-sources.json", "global")
            continue
        name = source.get("name", "unknown")
        local_path = Path(str(source.get("local_path_resolved") or source.get("local_path") or "")).expanduser()
        if not local_path.exists():
            add_check("registry", "fail", "SOURCE_CLONE_MISSING", local_path, "source clone missing", name, "global")
        else:
            add_check("registry", "pass", "SOURCE_CLONE_OK", local_path, "source clone reachable", name, "global")
    installed_entries = registry.get("installed", [])
    if not isinstance(installed_entries, list):
        add_check("registry", "fail", "REGISTRY_INSTALLED_INVALID", registry_path, "installed must be a list", "skill-sources.json", "global")
        installed_entries = []
    for installed in installed_entries:
        if not isinstance(installed, dict):
            add_check("registry", "fail", "REGISTRY_INSTALLED_ENTRY_INVALID", registry_path, "installed entry must be an object", "skill-sources.json", "global")
            continue
        name = installed.get("name", "unknown")
        installed_as = Path(str(installed.get("installed_as", ""))).expanduser()
        if not installed_as.exists():
            add_check("registry", "fail", "INSTALLED_AS_MISSING", installed_as, "installed_as path missing", name, "global")
        resources_path = Path(str(installed.get("resources_path", ""))).expanduser()
        if installed.get("has_resources") and not resources_path.exists():
            add_check("registry", "fail", "RESOURCES_PATH_MISSING", resources_path, "resources_path missing", name, "global")
    add_pass_if_empty("registry", "registry is healthy", "global", "skill-sources.json")


def resolve_source_path() -> tuple[Path | None, str]:
    """Return the publisher source root for first-party skills and how it was resolved."""
    override = os.environ.get("SKILL_MANAGER_SOURCE_PATH")
    if override:
        return Path(override).expanduser().resolve(), "env:SKILL_MANAGER_SOURCE_PATH"
    if shutil.which("chezmoi") is None:
        return None, "chezmoi not found in PATH"
    try:
        completed = subprocess.run(
            ["chezmoi", "source-path"], capture_output=True, text=True, timeout=10, check=False
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return None, f"chezmoi source-path failed: {exc}"
    if completed.returncode != 0 or not completed.stdout.strip():
        return None, f"chezmoi source-path exited {completed.returncode}"
    return Path(completed.stdout.strip()).expanduser().resolve(), "chezmoi source-path"


def read_local_path(skill_md: Path) -> str | None:
    """Return frontmatter `metadata.local-path` using a line scan (no regex backtracking)."""
    try:
        text = skill_md.read_text(encoding="utf-8")
    except OSError as exc:
        add_error("FILE_READ", skill_md, str(exc))
        return None
    if not text.startswith("---\n"):
        return None
    in_metadata = False
    for line in text.splitlines()[1:]:
        if line.strip() == "---":
            break
        if not line.strip():
            continue
        if not line.startswith((" ", "\t")):
            in_metadata = line.strip() == "metadata:"
            continue
        if not in_metadata:
            continue
        key, sep, value = line.strip().partition(":")
        if sep and key.strip() == "local-path":
            value = value.strip()
            if value[:1] in {'"', "'"} and value[-1:] == value[:1] and len(value) >= 2:
                value = value[1:-1]
            return value or None
    return None


def check_first_party_source_drift() -> None:
    """Detect installs whose `metadata.local-path` points outside the current publisher source."""
    source_path, how = resolve_source_path()
    if source_path is None:
        add_check("source_drift", "warn", "SOURCE_PATH_UNRESOLVED", "", f"publisher source path unresolved ({how}); set SKILL_MANAGER_SOURCE_PATH to enable stale detection", "source-path", "global")
        return
    expected_root = (source_path / "skills").resolve()
    for agent, skills_dir in (("claude-code", CLAUDE_HOME / "skills"), ("agents", AGENTS_HOME / "skills"), ("codex", CODEX_HOME / "skills")):
        if not skills_dir.exists():
            continue
        for path in sorted(skills_dir.iterdir()):
            if path.name.startswith(".") or not path.is_dir():
                continue
            skill_md = path / "SKILL.md"
            if not skill_md.exists():
                continue
            local_path_raw = read_local_path(skill_md)
            if local_path_raw is None:
                continue  # external or manual install; provenance handled elsewhere
            local_path = Path(local_path_raw).expanduser()
            subject = f"{agent}:{path.name}"
            try:
                local_resolved = local_path.resolve(strict=True)
            except FileNotFoundError:
                add_check("source_drift", "fail", "LOCAL_PATH_MISSING", skill_md, f"metadata.local-path does not exist: {local_path}", subject, "global")
                continue
            if local_resolved == expected_root / path.name:
                add_check("source_drift", "pass", "SOURCE_PATH_OK", skill_md, f"metadata.local-path matches {how}", subject, "global")
                continue
            if expected_root in local_resolved.parents:
                add_check("source_drift", "warn", "SOURCE_PATH_RENAMED", skill_md, f"metadata.local-path is under the publisher source but not at skills/{path.name}: {local_path}", subject, "global")
                continue
            add_check("source_drift", "warn", "SOURCE_PATH_STALE", skill_md, f"metadata.local-path {local_path} is outside {expected_root} ({how}); reinstall from the publisher source with gh skill install --from-local", subject, "global")
    add_pass_if_empty("source_drift", "no first-party installs with metadata.local-path found", "global", "source-path")



WORKTREE_MARKER = "/.claude/worktrees/"


def check_source_branch() -> None:
    """Detect first-party installs recorded from a branch worktree or from a checkout other than the publisher source."""
    source_path, how = resolve_source_path()
    if source_path is None:
        add_check("source_branch", "warn", "SOURCE_PATH_UNRESOLVED", "", f"publisher source path unresolved ({how}); set SKILL_MANAGER_SOURCE_PATH to enable source-branch detection", "source-path", "global")
        return
    for agent, skills_dir in (("claude-code", CLAUDE_HOME / "skills"), ("agents", AGENTS_HOME / "skills"), ("codex", CODEX_HOME / "skills")):
        if not skills_dir.exists():
            continue
        for path in sorted(skills_dir.iterdir()):
            if path.name.startswith(".") or not path.is_dir():
                continue
            skill_md = path / "SKILL.md"
            if not skill_md.exists():
                continue
            local_path_raw = read_local_path(skill_md)
            if local_path_raw is None:
                continue  # external or manual install; provenance handled elsewhere
            local_path = Path(local_path_raw).expanduser()
            local_resolved = local_path.resolve()  # non-strict: a removed worktree must still be reported as the origin
            subject = f"{agent}:{path.name}"
            if WORKTREE_MARKER in local_path.as_posix() or WORKTREE_MARKER in local_resolved.as_posix():
                add_check("source_branch", "warn", "SOURCE_BRANCH_WORKTREE", skill_md, f"metadata.local-path {local_path} was installed from a branch worktree, not from the publisher source checkout; after the branch merges, reinstall from `chezmoi source-path` with gh skill install --from-local --force", subject, "global")
                continue
            if local_resolved != source_path and source_path not in local_resolved.parents:
                add_check("source_branch", "warn", "SOURCE_BRANCH_OUTSIDE_SOURCE", skill_md, f"metadata.local-path {local_path} is not under {source_path} ({how}); reinstall from the publisher source with gh skill install --from-local --force", subject, "global")
                continue
            add_check("source_branch", "pass", "SOURCE_BRANCH_OK", skill_md, f"metadata.local-path is under {how} and not a branch worktree", subject, "global")
    add_pass_if_empty("source_branch", "no first-party installs with metadata.local-path found", "global", "source-path")

T0 = time.time()


def log(message: str) -> None:
    """Progress log on stderr; stdout stays reserved for the JSON result."""
    print(f"[doctor +{time.time() - T0:.1f}s] {message}", file=sys.stderr, flush=True)


DEPLOY_DIRS = (
    ("claude-code", CLAUDE_HOME / "skills"),
    ("agents", AGENTS_HOME / "skills"),
    ("codex", CODEX_HOME / "skills"),
)
RETIRED_HEADING = re.compile(r"^#{2,4}\s+`([^`]+)`\s*[（(]撤去済み")
INSTALL_LINE = re.compile(r"gh skill install \.\s+([A-Za-z0-9._-]+)\s+--from-local\s+--agent\s+([a-z-]+)")


def resolve_manifest(source_path: Path | None) -> Path | None:
    override = os.environ.get("SKILL_MANAGER_MANIFEST")
    if override:
        return Path(override).expanduser()
    if source_path is None:
        return None
    candidate = source_path / "docs" / "skills-install-manifest.md"
    return candidate if candidate.is_file() else None


def parse_manifest(manifest: Path) -> tuple[list[str], dict[str, set[str]]]:
    """Return (retired name patterns, {agent: expected first-party names}) from a docs-only install manifest."""
    retired: list[str] = []
    expected: dict[str, set[str]] = {}
    for line in manifest.read_text(encoding="utf-8").splitlines():
        heading = RETIRED_HEADING.match(line)
        if heading:
            retired.append(heading.group(1))
            continue
        install = INSTALL_LINE.search(line)
        if install:
            expected.setdefault(install.group(2), set()).add(install.group(1))
    return retired, expected


def check_retired_skills() -> None:
    """Cross-check retirement declarations against what is still deployed."""
    source_path, _ = resolve_source_path()
    manifest = resolve_manifest(source_path)
    source_skills = {p.name for p in (source_path / "skills").iterdir() if p.is_dir()} if source_path and (source_path / "skills").is_dir() else set()
    patterns: list[str] = []
    if manifest is None:
        add_check("retired_skills", "warn", "MANIFEST_UNRESOLVED", "", "install manifest not found; set SKILL_MANAGER_MANIFEST to enable retired-skill checks", "manifest", "global")
    else:
        patterns, _ = parse_manifest(manifest)
    log(f"retired_skills: manifest={manifest} retired_patterns={patterns} source_skills={len(source_skills)}")
    for agent, skills_dir in DEPLOY_DIRS:
        if not skills_dir.is_dir():
            continue
        for path in sorted(skills_dir.iterdir()):
            if path.name.startswith(".") or not valid_skill_target(path):
                continue
            subject = f"{agent}:{path.name}"
            if path.name in source_skills:
                continue  # an active first-party skill wins over a retired glob such as `gws-*`
            hit = next((pat for pat in patterns if fnmatch.fnmatch(path.name, pat)), None)
            if hit:
                add_check("retired_skills", "warn", "RETIRED_STILL_DEPLOYED", path, f"manifest declares `{hit}` retired but it is still deployed; move it out (or gh skill remove) after confirming with the user", subject, "global")
                continue
            local_path = read_local_path(path / "SKILL.md")
            if local_path and source_skills and path.name not in source_skills:
                add_check("retired_skills", "warn", "FIRST_PARTY_NOT_IN_SOURCE", path, f"installed from a local publisher path ({local_path}) but skills/{path.name} no longer exists in the publisher source; likely merged or retired", subject, "global")
    lock = AGENTS_HOME / ".skill-lock.json"
    if lock.is_file() and patterns:
        data = load_optional_json(lock, add_error) or {}
        for key in sorted((data.get("skills") or {}) if isinstance(data, dict) else {}):
            bare = key.rsplit("/", 1)[-1]
            if bare in source_skills:
                continue
            hit = next((pat for pat in patterns if fnmatch.fnmatch(bare, pat)), None)
            if hit:
                add_check("retired_skills", "warn", "RETIRED_IN_LOCK", lock, f"lock entry `{key}` matches retired `{hit}`; back up the lock file before pruning the entry", key, "global")
    add_pass_if_empty("retired_skills", "no retired skills deployed", "global", "retired")


def skill_fingerprint(skill_dir: Path) -> dict[str, str]:
    """Hash every file; SKILL.md is reduced to description + body so install-time metadata injection is ignored."""
    prints: dict[str, str] = {}
    for path in sorted(skill_dir.rglob("*")):
        if not path.is_file() or "__pycache__" in path.parts or path.name == ".DS_Store":
            continue
        rel = str(path.relative_to(skill_dir))
        if rel == "SKILL.md":
            text = path.read_text(encoding="utf-8", errors="replace")
            frontmatter, _ = parse_frontmatter(path, add_error)
            end = text.find("\n---", 4) if text.startswith("---\n") else -1
            body = text[end + 4:].lstrip("\n") if end >= 0 else text
            payload = (frontmatter.get("description", "") + "\0" + body).encode()
        else:
            payload = path.read_bytes()
        prints[rel] = hashlib.md5(payload).hexdigest()
    return prints


def diff_prints(expected: dict[str, str], actual: dict[str, str]) -> list[str]:
    return sorted(k for k in set(expected) | set(actual) if expected.get(k) != actual.get(k))


def check_first_party_sync() -> None:
    """Compare deployed first-party copies with the publisher source, and flag ~/.codex/skills copies that duplicate ~/.agents/skills."""
    source_path, how = resolve_source_path()
    if source_path is None or not (source_path / "skills").is_dir():
        add_check("first_party_sync", "warn", "SOURCE_PATH_UNRESOLVED", "", f"publisher source unresolved ({how})", "source-path", "global")
        return
    manifest = resolve_manifest(source_path)
    expected_by_agent = parse_manifest(manifest)[1] if manifest else {}
    source_skills = sorted(p for p in (source_path / "skills").iterdir() if valid_skill_target(p))
    total = len(source_skills)
    log(f"first_party_sync: source={source_path} skills={total} manifest={'yes' if manifest else 'no'}")
    for i, src in enumerate(source_skills, 1):
        name = src.name
        src_print = skill_fingerprint(src)
        stale_agents: list[str] = []
        for agent, skills_dir in DEPLOY_DIRS:
            deployed = skills_dir / name
            subject = f"{agent}:{name}"
            manifest_agent = "codex" if agent in {"agents", "codex"} else agent
            # `gh skill install --agent codex` writes ~/.agents/skills; ~/.codex/skills must stay empty of first-party copies.
            expected = agent != "codex" and name in expected_by_agent.get(manifest_agent, set())
            if not valid_skill_target(deployed):
                if expected:
                    add_check("first_party_sync", "fail", "FIRST_PARTY_MISSING", deployed, f"manifest installs {name} for {manifest_agent} but {deployed} is missing", subject, "global")
                continue
            changed = diff_prints(src_print, skill_fingerprint(deployed))
            if changed:
                stale_agents.append(agent)
                add_check("first_party_sync", "warn", "FIRST_PARTY_CONTENT_STALE", deployed, f"differs from publisher source in {', '.join(changed[:8])}{' ...' if len(changed) > 8 else ''}; reinstall from `chezmoi source-path` with --force", subject, "global")
        duplicate = CODEX_HOME / "skills" / name
        if valid_skill_target(AGENTS_HOME / "skills" / name) and valid_skill_target(duplicate):
            add_check("first_party_sync", "warn", "CODEX_DUPLICATE_COPY", duplicate, f"Codex lists {name} twice because it is also in ~/.agents/skills; rerun scripts/deploy-skills to retire the ~/.codex/skills copy", f"codex:{name}", "global")
        log(f"first_party_sync: [{i}/{total}] {name} stale={stale_agents or 'none'}")
    add_pass_if_empty("first_party_sync", "deployed first-party skills match the publisher source", "global", "first-party")


def check_deprecated_commands() -> None:
    global_commands = sorted((CLAUDE_HOME / "commands").glob("*.md")) if (CLAUDE_HOME / "commands").exists() else []
    if global_commands:
        for command in global_commands:
            add_check("deprecated_commands", "warn", "DEPRECATED_COMMAND", command, "deprecated command format detected", command.stem, "global")
    else:
        add_check("deprecated_commands", "pass", "NO_DEPRECATED_COMMANDS", CLAUDE_HOME / "commands", "no global deprecated commands", "global-commands", "global")

    if not GIT_ROOT:
        return

    project_commands_dir = GIT_ROOT / ".claude" / "commands"
    project_commands = sorted(project_commands_dir.glob("*.md")) if project_commands_dir.exists() else []
    if project_commands:
        for command in project_commands:
            add_check("deprecated_commands", "warn", "DEPRECATED_COMMAND", command, "deprecated command format detected", command.stem, "project")
    else:
        add_check("deprecated_commands", "pass", "NO_DEPRECATED_COMMANDS", project_commands_dir, "no project deprecated commands", "project-commands", "project")


def add_codex_presence_check(category: str, subject: str, scope: str, path: Path) -> None:
    status = codex_status(subject, scope)
    if status == "installed":
        add_check(category, "pass", "CODEX_INSTALLED", path, "valid Codex skill install detected", subject, scope)
        return
    if status == "system-preferred":
        add_check(category, "pass", "CODEX_SYSTEM_PREFERRED", path, "Codex .system skill takes precedence", subject, scope)
        return
    if status == "missing":
        add_check(category, "fail", "CODEX_MISSING", path, "mirror metadata exists but Codex install is missing", subject, scope)
        return
    add_check(category, "fail", "CODEX_BROKEN", path, "Codex skill install exists but is invalid", subject, scope)


def check_codex_presence() -> None:
    seen_global: set[str] = set()
    for link_name, link in GLOBAL_LINKS.items():
        link_path = Path(str(link.get("link", CODEX_HOME / "skills" / link_name))).expanduser()
        add_codex_presence_check("codex_presence", link_name, "global", link_path)
        seen_global.add(link_name)

    for global_skills_dir in (AGENTS_HOME / "skills", CODEX_HOME / "skills"):
        if not global_skills_dir.exists():
            continue
        for path in sorted(global_skills_dir.iterdir()):
            if path.name.startswith(".") or path.name in seen_global or path.name in SYSTEM_SKILLS:
                continue
            if valid_skill_collection(path):
                continue
            if valid_skill_target(path):
                add_check("codex_presence", "pass", "CODEX_INSTALLED", path, "valid Codex skill install detected", path.name, "global")
                continue
            if path.is_symlink():
                try:
                    resolved = path.resolve(strict=True)
                except FileNotFoundError:
                    add_check("codex_presence", "fail", "CODEX_BROKEN", path, "symlink target missing", path.name, "global")
                    continue
                if valid_skill_target(resolved):
                    add_check("codex_presence", "pass", "CODEX_INSTALLED", path, "valid Codex symlink install detected", path.name, "global")
                else:
                    add_check("codex_presence", "fail", "CODEX_BROKEN", path, "symlink target is not a valid skill", path.name, "global")
                continue
            add_check("codex_presence", "fail", "CODEX_BROKEN", path, "entry exists but is not a valid skill install", path.name, "global")

    if not GIT_ROOT:
        return

    seen_project: set[str] = set()
    for link_name, link in PROJECT_LINKS.items():
        link_path = Path(str(link.get("link", GIT_ROOT / ".agents" / "skills" / link_name))).expanduser()
        add_codex_presence_check("codex_presence", link_name, "project", link_path)
        seen_project.add(link_name)

    project_agents_dir = GIT_ROOT / ".agents" / "skills"
    if project_agents_dir.exists():
        for path in sorted(project_agents_dir.iterdir()):
            if path.name.startswith(".") or path.name in seen_project:
                continue
            if valid_skill_collection(path):
                continue
            if valid_skill_target(path):
                add_check("codex_presence", "pass", "CODEX_INSTALLED", path, "valid Codex skill install detected", path.name, "project")
                continue
            if path.is_symlink():
                try:
                    resolved = path.resolve(strict=True)
                except FileNotFoundError:
                    add_check("codex_presence", "fail", "CODEX_BROKEN", path, "symlink target missing", path.name, "project")
                    continue
                if valid_skill_target(resolved):
                    add_check("codex_presence", "pass", "CODEX_INSTALLED", path, "valid Codex symlink install detected", path.name, "project")
                else:
                    add_check("codex_presence", "fail", "CODEX_BROKEN", path, "symlink target is not a valid skill", path.name, "project")
                continue
            add_check("codex_presence", "fail", "CODEX_BROKEN", path, "entry exists but is not a valid skill install", path.name, "project")


def check_agents_integrity() -> None:
    if not GIT_ROOT:
        return
    agents_dir = GIT_ROOT / ".agents" / "skills"
    if not agents_dir.exists():
        add_check("agents_integrity", "pass", "NO_AGENTS_DIR", agents_dir, ".agents/skills does not exist", ".agents/skills", "project")
        return
    for path in sorted(agents_dir.iterdir()):
        if path.name.startswith("."):
            continue
        manifest_has = path.name in PROJECT_LINKS
        if valid_skill_target(path):
            status = "pass" if manifest_has else "warn"
            code = "AGENT_INSTALL_OK" if manifest_has else "AGENT_INSTALL_UNMANIFESTED"
            reason = "skill install is valid" if manifest_has else "valid install not recorded in mirror manifest"
            add_check("agents_integrity", status, code, path, reason, path.name, "project")
            continue
        if not path.is_symlink():
            add_check("agents_integrity", "fail", "AGENT_INSTALL_INVALID", path, "entry exists but is not a valid skill install", path.name, "project")
            continue
        try:
            resolved = path.resolve(strict=True)
        except FileNotFoundError:
            add_check("agents_integrity", "fail", "AGENT_LINK_BROKEN", path, "symlink target missing", path.name, "project")
            continue
        if valid_skill_target(resolved):
            status = "pass" if manifest_has else "warn"
            code = "AGENT_INSTALL_OK" if manifest_has else "AGENT_INSTALL_UNMANIFESTED"
            reason = "symlink target is valid" if manifest_has else "valid symlink not recorded in mirror manifest"
            add_check("agents_integrity", status, code, path, reason, path.name, "project")
        else:
            add_check("agents_integrity", "fail", "AGENT_LINK_INVALID_TARGET", path, "symlink target is not a valid skill", path.name, "project")


def make_collision_probe(
    *,
    bare_name: str,
    scope: str,
    source_type: str,
    source_id: str,
    source_path: Path,
    format_name: str = "skills",
    display_name: str | None = None,
    codex_state: str | None = None,
) -> dict[str, Any]:
    return {
        "name": bare_name,
        "bare_name": bare_name,
        "display_name": display_name or bare_name,
        "scope": scope,
        "source_type": source_type,
        "source_id": source_id,
        "source_key": build_skill_source_key(
            source_type=source_type,
            scope=scope,
            source_id=source_id,
            bare_name=bare_name,
        ),
        "identity": build_skill_identity(
            source_type=source_type,
            scope=scope,
            source_id=source_id,
            bare_name=bare_name,
            format_name=format_name,
        ),
        "source_path": str(source_path),
        "format": format_name,
        "codex_status": codex_state if codex_state is not None else codex_status(bare_name, scope),
    }


def load_bare_name(path: Path) -> str:
    frontmatter, _ = parse_frontmatter(path, add_error)
    fallback_name = path.parent.name if path.name == "SKILL.md" else path.stem
    return frontmatter.get("name") or fallback_name


def collect_collision_entries() -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []

    global_skills_dir = CLAUDE_HOME / "skills"
    if global_skills_dir.exists():
        for skill_md in sorted(global_skills_dir.glob("*/SKILL.md")):
            bare_name = load_bare_name(skill_md)
            entries.append(
                make_collision_probe(
                    bare_name=bare_name,
                    scope="global",
                    source_type="claude_global",
                    source_id="claude-global",
                    source_path=skill_md,
                )
            )

    if GIT_ROOT:
        project_skills_dir = GIT_ROOT / ".claude" / "skills"
        if project_skills_dir.exists():
            for skill_md in sorted(project_skills_dir.glob("*/SKILL.md")):
                bare_name = load_bare_name(skill_md)
                entries.append(
                    make_collision_probe(
                        bare_name=bare_name,
                        scope="project",
                        source_type="claude_project",
                        source_id=str(GIT_ROOT),
                        source_path=skill_md,
                    )
                )

    installed_plugins, marketplaces = load_plugin_inventory()
    for plugin_key, install_entries in installed_plugins.items():
        install_info = install_entries[0] if isinstance(install_entries, list) and install_entries else {}
        plugin_name, _, marketplace_name = plugin_key.partition("@")
        marketplace_info = marketplaces.get(marketplace_name)
        if marketplace_info is None:
            continue
        manifest_path = Path(marketplace_info.get("installLocation", "")) / ".claude-plugin" / "marketplace.json"
        manifest = load_json(manifest_path, add_error)
        if not isinstance(manifest, dict):
            continue
        plugin_def = next((item for item in manifest.get("plugins", []) if item.get("name") == plugin_name), None)
        if not isinstance(plugin_def, dict):
            continue
        install_path = Path(install_info.get("installPath", "")) if install_info.get("installPath") else None
        skills = plugin_def.get("skills")
        if not install_path or not isinstance(skills, list):
            continue
        for skill_ref in skills:
            skill_dir = install_path / str(skill_ref).lstrip("./")
            skill_md = skill_dir / "SKILL.md"
            bare_name = load_bare_name(skill_md)
            entries.append(
                make_collision_probe(
                    bare_name=bare_name,
                    scope="global",
                    source_type="plugin",
                    source_id=plugin_key,
                    source_path=skill_md,
                    display_name=f"{plugin_name}:{bare_name}",
                )
            )

    for plugin_key, cached_entry in CODEX_CACHED_PLUGINS.items():
        plugin_name, _, _marketplace_name = plugin_key.partition("@")
        for skill_md in declared_skill_files(cached_entry.get("skills_paths", [])):
            bare_name = load_bare_name(skill_md)
            entries.append(
                make_collision_probe(
                    bare_name=bare_name,
                    scope="global",
                    source_type="codex_plugin",
                    source_id=plugin_key,
                    source_path=skill_md,
                    display_name=f"{plugin_name}:{bare_name}",
                    codex_state="installed",
                )
            )

    system_dir = CODEX_HOME / "skills" / ".system"
    for skill_name in sorted(SYSTEM_SKILLS):
        skill_md = system_dir / skill_name / "SKILL.md"
        bare_name = load_bare_name(skill_md)
        entries.append(
            make_collision_probe(
                bare_name=bare_name,
                scope="global",
                source_type="codex_system",
                source_id="codex:.system",
                source_path=skill_md,
                display_name=f"system:{bare_name}",
                codex_state="installed",
            )
        )

    return entries


def check_skill_collisions() -> None:
    collisions = detect_source_collisions(collect_collision_entries())
    if not collisions:
        add_check("skill_collisions", "pass", "NO_COLLISIONS", "", "no cross-source skill name collisions", "skills", "global")
        return

    for collision in collisions:
        bare_name = str(collision.get("bare_name", "unknown"))
        members = collision.get("members", [])
        member_names = ", ".join(str(member.get("display_name") or member.get("identity") or "") for member in members)
        path = members[0].get("source_path", "") if members else ""
        if collision.get("collision_type") == "system-preferred":
            add_check(
                "skill_collisions",
                "warn",
                "SYSTEM_PREFERRED_COLLISION",
                path,
                f"Codex .system takes precedence; colliding entries: {member_names}",
                bare_name,
                "global",
            )
            continue
        add_check(
            "skill_collisions",
            "warn",
            "SKILL_NAME_COLLISION",
            path,
            f"same bare skill name appears in multiple sources: {member_names}",
            bare_name,
            "mixed",
        )


def count_lines(path: Path) -> int:
    with path.open(encoding="utf-8") as handle:
        return sum(1 for _ in handle)


def validate_project_skill(skill_dir: Path) -> tuple[bool, str]:
    skill_md = skill_dir / "SKILL.md"
    if not skill_md.exists():
        return False, "SKILL.md not found"

    frontmatter, warnings = parse_frontmatter(skill_md, add_error)
    if not frontmatter:
        return False, "No YAML frontmatter found"
    unexpected_keys = set(frontmatter) - {"name", "description", "license", "allowed-tools", "metadata"}
    if unexpected_keys:
        unexpected = ", ".join(sorted(unexpected_keys))
        return False, f"Unexpected key(s) in SKILL.md frontmatter: {unexpected}"

    name = frontmatter.get("name", "").strip()
    description = frontmatter.get("description", "").strip()
    if not name:
        return False, "Missing 'name' in frontmatter"
    if not description:
        return False, "Missing 'description' in frontmatter"
    if not all(part for part in name.split("-")) or not name.replace("-", "").isalnum() or name.lower() != name:
        return False, f"Name '{name}' should be hyphen-case (lowercase letters, digits, and hyphens only)"
    if len(name) > 64:
        return False, f"Name is too long ({len(name)} characters). Maximum is 64 characters."
    if "<" in description or ">" in description:
        return False, "Description cannot contain angle brackets (< or >)"
    if len(description) > 1024:
        return False, f"Description is too long ({len(description)} characters). Maximum is 1024 characters."
    if warnings:
        return False, "; ".join(str(warning.get("reason", warning)) for warning in warnings)
    return True, "Skill is valid!"


def check_project_skill_format() -> None:
    if not GIT_ROOT:
        return
    skills_dir = GIT_ROOT / ".claude" / "skills"
    if not skills_dir.exists():
        add_check("project_skill_format", "pass", "NO_PROJECT_SKILLS", skills_dir, "no project skills present", "project-skills", "project")
        return
    for skill_dir in sorted(skills_dir.iterdir()):
        if not skill_dir.is_dir():
            continue
        subject = skill_dir.name
        valid, reason = validate_project_skill(skill_dir)
        status = "pass" if valid else "fail"
        add_check("project_skill_format", status, "SKILL_VALIDATE", skill_dir / "SKILL.md", reason, subject, "project")
        skill_md = skill_dir / "SKILL.md"
        if skill_md.exists() and count_lines(skill_md) > 500:
            add_check("project_skill_format", "warn", "SKILL_MD_TOO_LONG", skill_md, "SKILL.md exceeds 500 lines", subject, "project")
        agent_yaml = skill_dir / "agents" / "openai.yaml"
        if agent_yaml.exists():
            # Informational only: doctor has no validator for this file, so its presence is not a finding.
            add_check("project_skill_format", "pass", "OPENAI_YAML_NOT_VALIDATED", agent_yaml, "agents/openai.yaml exists; doctor does not validate its content", subject, "project")
        frontmatter, warnings = parse_frontmatter(skill_md, add_error)
        if "compatibility" in frontmatter:
            add_check("project_skill_format", "fail", "COMPATIBILITY_UNSUPPORTED", skill_md, "compatibility is not allowed by the skill validator", subject, "project")
        for warning in warnings:
            add_check("project_skill_format", "warn", warning["code"], warning["path"], warning["reason"], subject, "project")


SETTINGS_CATEGORY = "claude_settings"
SETTINGS_DOCTOR_TIMEOUT = 120  # seconds per `claude doctor` run; measured runs took 1-8 s
INVALID_SETTINGS_HEADING = "Invalid settings"
# Every Claude Code version tried rejects this file. A CLI whose `doctor` output does not
# flag it cannot be trusted to flag the real file either, so that case is reported, not passed.
CANARY_SETTINGS = '{"permissions": 5}\n'
DESKTOP_CLI_PATTERNS = (
    "claude-code-fixed/*/claude.app/Contents/MacOS/claude",
    "claude-code/*/*/claude.app/Contents/MacOS/claude",
)


def find_claude_clis() -> list[Path]:
    """Claude Code executables to ask: `claude` on PATH and, on macOS, the copies the desktop app runs."""
    override = os.environ.get("SKILL_MANAGER_CLAUDE_CLIS")
    if override is not None:
        return [Path(item).expanduser() for item in override.split(os.pathsep) if item]
    found: list[Path] = []
    on_path = shutil.which("claude")
    if on_path:
        found.append(Path(on_path))
    desktop_root = Path("~/Library/Application Support/Claude").expanduser()
    for pattern in DESKTOP_CLI_PATTERNS:
        found.extend(sorted(desktop_root.glob(pattern)))
    return found


def claude_cli_version(cli: Path) -> str | None:
    try:
        completed = subprocess.run(
            [str(cli), "--version"], capture_output=True, text=True, timeout=30, check=False, stdin=subprocess.DEVNULL
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    words = completed.stdout.split()
    return words[0] if completed.returncode == 0 and words else None


def claude_doctor_invalid_settings(cli: Path, settings_text: str) -> tuple[list[str] | None, str]:
    """Entries `claude doctor` lists under "Invalid settings" for this settings text.

    The text goes into a throwaway CLAUDE_CONFIG_DIR and working directory and the environment
    carries no credentials, so the run reads nothing from the real config. `claude doctor`
    starts no session: it runs none of the file's hooks, apiKeyHelper, or statusLine commands.
    Returns (None, reason) when the run itself failed.
    """
    with tempfile.TemporaryDirectory(prefix="skill-manager-settings-") as tmp:
        root = Path(tmp)
        for name in ("config", "bin", "cwd"):
            (root / name).mkdir()
        config_dir = root / "config"
        (config_dir / "settings.json").write_text(settings_text, encoding="utf-8")
        # `claude doctor` looks up credentials and probes keychain writes through `security`,
        # which it finds on PATH. This stub fails every call, so the run never reaches the
        # macOS keychain. Keep it first on PATH and keep HOME real: with a throwaway HOME and
        # the real `security`, macOS put a "create login keychain" dialog on the user's screen
        # for every run (2026-12-25).
        security_stub = root / "bin" / "security"
        security_stub.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
        security_stub.chmod(0o755)
        env = {
            "HOME": str(Path.home()),
            "PATH": f"{root / 'bin'}:/usr/bin:/bin",
            "TERM": "dumb",
            "NO_COLOR": "1",
            "CLAUDE_CONFIG_DIR": str(config_dir),
        }
        try:
            completed = subprocess.run(
                [str(cli), "doctor"],
                cwd=root / "cwd",
                env=env,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=SETTINGS_DOCTOR_TIMEOUT,
                check=False,
            )
        except subprocess.TimeoutExpired:
            return None, f"`{cli} doctor` did not finish within {SETTINGS_DOCTOR_TIMEOUT}s"
        except OSError as exc:
            return None, f"`{cli} doctor` could not start: {exc}"
        if completed.returncode != 0:
            detail = (completed.stderr.strip() or completed.stdout.strip())[-300:]
            return None, f"`{cli} doctor` exited {completed.returncode}: {detail}"
        prefixes = {f"{config_dir}{os.sep}", f"{config_dir.resolve()}{os.sep}"}
        entries: list[str] = []
        in_section = False
        for line in completed.stdout.splitlines():
            if line.strip() == INVALID_SETTINGS_HEADING:
                in_section = True
                continue
            if not in_section:
                continue
            if not line.strip():
                break
            entry = line.strip().removeprefix("- ")
            for prefix in prefixes:
                entry = entry.replace(prefix, "")
            entries.append(entry)
        return entries, ""


def chezmoi_target_state(target: Path) -> str | None:
    """Text chezmoi would write to `target`; None when chezmoi is absent or does not manage it."""
    if shutil.which("chezmoi") is None:
        return None
    try:
        completed = subprocess.run(
            ["chezmoi", "cat", str(target)], capture_output=True, text=True, timeout=30, check=False
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        log(f"{SETTINGS_CATEGORY}: chezmoi cat {target} failed ({exc}); source state not validated")
        return None
    if completed.returncode != 0:
        log(f"{SETTINGS_CATEGORY}: chezmoi cat {target} exited {completed.returncode}; source state not validated")
        return None
    return completed.stdout


def check_claude_settings() -> None:
    """Ask each installed Claude Code CLI whether it accepts the user settings.json.

    Claude Code does not load a settings file that fails its validation, so one bad value
    silently turns off every hook and permission rule in the file. Each CLI version has its
    own schema, so every version found is asked, about the deployed file and, when chezmoi
    manages it and the two differ, about the state `chezmoi apply` would write.
    """
    settings_path = CLAUDE_HOME / "settings.json"
    if not settings_path.exists():
        add_check(SETTINGS_CATEGORY, "pass", "NO_ISSUES", settings_path, "no user settings.json to validate", "settings.json", "global")
        return
    try:
        deployed_text = settings_path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        add_check(SETTINGS_CATEGORY, "fail", "SETTINGS_UNREADABLE", settings_path, str(exc), "settings.json", "global")
        return

    clis: dict[str, Path] = {}
    for cli in find_claude_clis():
        version = claude_cli_version(cli)
        if version is None:
            add_check(SETTINGS_CATEGORY, "warn", "CLAUDE_CLI_UNUSABLE", cli, "`--version` failed, so this executable was not asked to validate settings.json", "claude", "global")
            continue
        clis.setdefault(version, cli)
    if not clis:
        if not RESULT["checks"].get(SETTINGS_CATEGORY):
            add_check(SETTINGS_CATEGORY, "warn", "CLAUDE_CLI_NOT_FOUND", settings_path, "no `claude` executable on PATH or in the desktop app's directory, so settings.json was not validated", "claude", "global")
        return

    texts = {"deployed": deployed_text}
    source_text = chezmoi_target_state(settings_path)
    if source_text is not None and source_text != deployed_text:
        texts["source"] = source_text
    jobs = [(version, kind, text) for version in clis for kind, text in (("canary", CANARY_SETTINGS), *texts.items())]
    log(f"{SETTINGS_CATEGORY}: {len(jobs)} `claude doctor` runs for versions {', '.join(sorted(clis))} ({', '.join(texts)})")
    with ThreadPoolExecutor(max_workers=min(6, len(jobs))) as pool:
        futures = {
            (version, kind): pool.submit(claude_doctor_invalid_settings, clis[version], text)
            for version, kind, text in jobs
        }
    for version in sorted(clis):
        cli = clis[version]
        canary, canary_error = futures[(version, "canary")].result()
        if canary is None:
            add_check(SETTINGS_CATEGORY, "warn", "SETTINGS_CHECK_FAILED", cli, canary_error, f"claude {version}", "global")
            log(f"{SETTINGS_CATEGORY}: claude {version} canary run failed")
            continue
        if not canary:
            add_check(SETTINGS_CATEGORY, "warn", "SETTINGS_CHECK_UNVERIFIED", cli, f'`claude doctor` listed nothing under "{INVALID_SETTINGS_HEADING}" for a deliberately invalid settings.json, so its output cannot show whether the real file loads', f"claude {version}", "global")
            log(f"{SETTINGS_CATEGORY}: claude {version} canary not flagged")
            continue
        for kind in texts:
            subject = f"claude {version} / {kind}"
            what = "settings.json" if kind == "deployed" else "the state `chezmoi apply` would write"
            entries, error = futures[(version, kind)].result()
            if entries is None:
                add_check(SETTINGS_CATEGORY, "warn", "SETTINGS_CHECK_FAILED", cli, error, subject, "global")
            elif entries:
                add_check(SETTINGS_CATEGORY, "fail", "SETTINGS_INVALID", settings_path, f"{cli} rejects {what}: {'; '.join(entries)}. Claude Code does not load a settings file that fails validation, hooks and permission rules included, unless the entry says only that field was ignored", subject, "global")
            else:
                add_check(SETTINGS_CATEGORY, "pass", "SETTINGS_LOAD_OK", settings_path, f'{cli} lists nothing under "{INVALID_SETTINGS_HEADING}" for {what}', subject, "global")
            log(f"{SETTINGS_CATEGORY}: {subject} entries={'error' if entries is None else len(entries)}")


def main() -> None:
    check_marketplace_plugins()
    check_codex_plugins()
    check_registry_health()
    check_first_party_source_drift()
    check_source_branch()
    check_retired_skills()
    check_first_party_sync()
    check_deprecated_commands()
    check_skill_collisions()
    check_codex_presence()
    check_agents_integrity()
    check_project_skill_format()
    check_claude_settings()
    print(json.dumps(RESULT, ensure_ascii=False))


if __name__ == "__main__":
    main()
