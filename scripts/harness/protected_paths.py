#!/usr/bin/env python3
from __future__ import annotations

import sys
from typing import Iterable

sys.dont_write_bytecode = True

CORE_PROTECTED_PATHS: tuple[str, ...] = (
    ".ai-rules/00-core-immutable.md",
    ".agents/skills/architecture-evolution/SKILL.md",
    ".agents/skills/harness-evolution/SKILL.md",
    ".agents/skills/independent-evaluate/SKILL.md",
    ".agents/skills/web-ui-quality/SKILL.md",
    "scripts/sync_ai_rules.py",
    "scripts/check_harness.py",
    "scripts/verify_task.py",
    "scripts/verify_full.py",
    "scripts/harness/*",
    "scripts/tests/*",
    ".githooks/pre-commit",
    ".github/workflows/harness-guard.yml",
)

PROJECT_CONFIG_PATHS: tuple[str, ...] = (
    ".ai-rules/10-project-config.md",
    "harness.config.json",
    ".github/workflows/ci.yml",
    "scripts/project-checks/*",
)

UNSTAGED_GUARD_PATHS: tuple[str, ...] = (
    ".ai-rules",
    ".agents/skills",
    "AGENTS.md",
    "DESIGN.md",
    "harness.config.json",
    ".github/workflows/ci.yml",
    ".github/workflows/harness-guard.yml",
    "docs/PRODUCT_SPEC.md",
    "scripts/project-checks",
)


def _normalize_path(rel_path: str) -> str:
    norm = rel_path.strip().replace("\\", "/")
    while norm.startswith("./"):
        norm = norm[2:]
    return norm


def matches_pattern(rel_path: str, pattern: str) -> bool:
    norm = _normalize_path(rel_path)
    if not norm:
        return False
    if pattern.endswith("/*"):
        return norm.startswith(pattern[:-1])
    return norm == pattern


def filter_protected(paths: Iterable[str], kind: str) -> list[str]:
    if kind == "core":
        patterns = CORE_PROTECTED_PATHS
    elif kind == "config":
        patterns = PROJECT_CONFIG_PATHS
    else:
        raise ValueError(f"Unknown protected path kind: {kind!r}")
    return [
        norm
        for raw in paths
        if (norm := _normalize_path(raw)) and any(matches_pattern(norm, pat) for pat in patterns)
    ]


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if args == ["--list-unstaged-targets"]:
        for path in UNSTAGED_GUARD_PATHS:
            print(path)
        return 0
    if len(args) == 1 and args[0] in ("--match=core", "--match=config"):
        kind = args[0].split("=", 1)[1]
        for match in filter_protected(sys.stdin.read().splitlines(), kind):
            print(match)
        return 0
    print(
        "Usage: protected_paths.py [--match=core|--match=config|--list-unstaged-targets]",
        file=sys.stderr,
    )
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
