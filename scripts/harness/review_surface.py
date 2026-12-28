from __future__ import annotations

import os
import posixpath
import re
import subprocess
from pathlib import Path
from typing import Any

from .common import (
    DEFAULT_E2E_TEST_REGEX,
    DEFAULT_UNIT_TEST_REGEX,
    compile_slice_path_patterns,
    get_configured_slice_dirs,
    is_configured,
    is_harness_meta_path,
    match_slice_from_patterns,
    normalize_rel_path,
)

SQL_OR_MIGRATION_RE = re.compile(r"(?:^|/)migrations?/|\.sql$", re.IGNORECASE)
AUTH_PATH_RE = re.compile(r"(?:^|[/._-])(?:auth|authentication|authorization)(?:[/._-]|$)", re.IGNORECASE)
NON_CODE_RE = re.compile(r"\.(?:md|txt|json|ya?ml|toml|lock)$", re.IGNORECASE)
ALLOW_ADD_RE = re.compile(r"^\+(?!\+\+).*(?://|--|#|/\*)\s*harness-allow:")


def run_git_lines(root: Path, git_args: list[str]) -> list[str] | None:
    proc = subprocess.run(
        ["git", "-c", "core.quotepath=false", *git_args],
        cwd=str(root),
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        return None
    return [line.strip().replace("\\", "/").removeprefix("./") for line in proc.stdout.splitlines() if line.strip()]


def collect_changed_files(root: Path, base_ref: str | None) -> tuple[list[str], set[str], bool]:
    inside = run_git_lines(root, ["rev-parse", "--is-inside-work-tree"])
    if not inside or inside[0] != "true":
        raise RuntimeError(
            "--changed は Git リポジトリ内でのみ使用できます。"
            "Git リポジトリを初期化するか、スライス名を明示指定してください (python3 scripts/verify_task.py <slice>)"
        )

    files: set[str] = set()
    modified_tracked: set[str] = set()

    if base_ref:
        base_diff = run_git_lines(root, ["diff", "--name-only", f"{base_ref}...HEAD"])
        if base_diff is None:
            raise RuntimeError(f"ベース参照 '{base_ref}' の差分を取得できませんでした")
        files.update(base_diff)
        modified_tracked.update(run_git_lines(root, ["diff", "--diff-filter=MDR", "--name-only", f"{base_ref}...HEAD"]) or [])

    files.update(run_git_lines(root, ["diff", "--name-only"]) or [])
    files.update(run_git_lines(root, ["diff", "--cached", "--name-only"]) or [])
    files.update(run_git_lines(root, ["ls-files", "--others", "--exclude-standard"]) or [])
    modified_tracked.update(run_git_lines(root, ["diff", "--diff-filter=MDR", "--name-only"]) or [])
    modified_tracked.update(run_git_lines(root, ["diff", "--cached", "--diff-filter=MDR", "--name-only"]) or [])

    used_head_fallback = False
    if not files and not base_ref:
        has_prev = run_git_lines(root, ["rev-parse", "--verify", "HEAD~1"])
        if has_prev:
            used_head_fallback = True
            files.update(run_git_lines(root, ["diff", "--name-only", "HEAD~1..HEAD"]) or [])
            modified_tracked.update(run_git_lines(root, ["diff", "--diff-filter=MDR", "--name-only", "HEAD~1..HEAD"]) or [])

    return sorted(files), modified_tracked, used_head_fallback


def inspect_existing_test_change(
    root: Path, rel_file: str, base_ref: str | None, used_head_fallback: bool
) -> dict[str, Any] | None:
    if not (root / rel_file).exists():
        return {"deleted": True, "added": 0, "removed": 0}
    diff_cmds: list[list[str]] = []
    if base_ref:
        diff_cmds.append(["diff", "-U0", f"{base_ref}...HEAD", "--", rel_file])
    if used_head_fallback:
        diff_cmds.append(["diff", "-U0", "HEAD~1..HEAD", "--", rel_file])
    else:
        diff_cmds.append(["diff", "-U0", "--", rel_file])
        diff_cmds.append(["diff", "--cached", "-U0", "--", rel_file])

    added = 0
    removed = 0
    for diff_args in diff_cmds:
        proc = subprocess.run(
            ["git", "-c", "core.quotepath=false", *diff_args],
            cwd=str(root),
            capture_output=True,
            text=True,
        )
        if proc.returncode != 0:
            return {"deleted": False, "added": 0, "removed": 0, "unknown": True}
        in_hunk = False
        for line in proc.stdout.splitlines():
            if line.startswith("diff --git "):
                in_hunk = False
                continue
            if line.startswith("@@"):
                in_hunk = True
                continue
            if not in_hunk:
                continue
            if line.startswith("+") and not line.startswith("+++"):
                added += 1
            elif line.startswith("-") and not line.startswith("---"):
                removed += 1
    if removed > 0:
        return {"deleted": False, "added": added, "removed": removed}
    return None


def get_configured_trigger_paths(config: dict[str, Any]) -> list[str]:
    verify = config.get("verify")
    raw = verify.get("fullTriggerPaths") if isinstance(verify, dict) else None
    if not isinstance(raw, list):
        return []
    return [normalize_rel_path(p) for p in raw if is_configured(p) and normalize_rel_path(p)]


def get_slice_roots(config: dict[str, Any]) -> list[str]:
    roots = list(get_configured_slice_dirs(config))
    sdd = config.get("sdd") or {}
    for d in (sdd.get("unitTestDir"), sdd.get("e2eTestDir")):
        if is_configured(d):
            norm = normalize_rel_path(d)
            if norm and norm not in roots:
                roots.append(norm)
    return roots


def _matches_prefix(file_rel: str, norm_path: str) -> bool:
    return file_rel == norm_path or file_rel.startswith(f"{norm_path}/")


def _get_public_api_files(config: dict[str, Any]) -> set[str]:
    b = config.get("boundary") or {}
    raw_apis = b.get("publicApiFiles") if isinstance(b.get("publicApiFiles"), list) else []
    return {f.strip("/") for f in raw_apis if is_configured(f)}


def _is_public_api_file(rel_file: str, slice_prefixes: list[str], api_exact: set[str]) -> bool:
    if not slice_prefixes or not api_exact:
        return False
    for sp in slice_prefixes:
        if not rel_file.startswith(sp):
            continue
        parts = rel_file[len(sp) :].split("/")
        if len(parts) == 2 and parts[0] and not parts[0].startswith(".") and not parts[0].startswith("_") and parts[1] in api_exact:
            return True
    return False


def _compile_test_regexes(config: dict[str, Any]) -> tuple[re.Pattern[str], re.Pattern[str]]:
    sdd = config.get("sdd") or {}
    raw_u = sdd.get("unitTestRegex")
    raw_e = sdd.get("e2eTestRegex")
    unit_re = re.compile(raw_u if is_configured(raw_u) else DEFAULT_UNIT_TEST_REGEX)
    e2e_re = re.compile(raw_e if is_configured(raw_e) else DEFAULT_E2E_TEST_REGEX)
    return unit_re, e2e_re


def _is_migration_or_sql_file(rel_file: str, unit_re: re.Pattern[str], e2e_re: re.Pattern[str]) -> bool:
    if SQL_OR_MIGRATION_RE.search(rel_file) is None:
        return False
    if rel_file.lower().endswith(".sql"):
        return True
    base = posixpath.basename(rel_file)
    return not (unit_re.search(base) or e2e_re.search(base))


def classify_changes(root: Path, changed_files: list[str], config: dict[str, Any]) -> tuple[list[str], list[str]]:
    b = config.get("boundary") or {}
    sdd = config.get("sdd") or {}
    unit_re, e2e_re = _compile_test_regexes(config)
    slice_dirs = get_configured_slice_dirs(config)
    slice_prefixes = [f"{d}/" for d in slice_dirs]
    slice_root_prefixes = [f"{d}/" for d in get_slice_roots(config)]
    compiled_patterns = compile_slice_path_patterns(config)

    full_trigger_dirs = [
        normalize_rel_path(p)
        for p in [
            b.get("sharedDir"),
            b.get("sharedUiDir"),
            b.get("sharedDomainDir"),
            b.get("appDir"),
            "scripts/project-checks",
            *get_configured_trigger_paths(config),
        ]
        if is_configured(p) and normalize_rel_path(p)
    ]

    product_spec = (
        normalize_rel_path(sdd["productSpecPath"])
        if is_configured(sdd.get("productSpecPath"))
        else "docs/PRODUCT_SPEC.md"
    )
    full_trigger_exact = {
        ".ai-rules/00-core-immutable.md",
        ".ai-rules/10-project-config.md",
        "harness.config.json",
        "AGENTS.md",
        "DESIGN.md",
        product_spec,
        ".github/workflows/ci.yml",
        ".github/workflows/harness-guard.yml",
    }

    changed_set = set(changed_files)
    mutable_only_agents_sync = (
        ".ai-rules/20-project-mutable.md" in changed_set
        and ".ai-rules/00-core-immutable.md" not in changed_set
        and ".ai-rules/10-project-config.md" not in changed_set
    )

    full_reasons: list[str] = []
    slice_set: set[str] = set()
    api_exact = _get_public_api_files(config)

    for f in changed_files:
        if (
            (f in full_trigger_exact and not (f == "AGENTS.md" and mutable_only_agents_sync))
            or any(_matches_prefix(f, p) for p in full_trigger_dirs)
            or _is_public_api_file(f, slice_prefixes, api_exact)
            or AUTH_PATH_RE.search(f) is not None
            or _is_migration_or_sql_file(f, unit_re, e2e_re)
        ):
            full_reasons.append(f)

        matched_slice = False
        if slice_prefixes:
            for prefix in slice_root_prefixes:
                if not f.startswith(prefix):
                    continue
                seg = f[len(prefix) :].split("/")[0]
                if seg and not seg.startswith(".") and not seg.startswith("_"):
                    if any((root / sp / seg).is_dir() for sp in slice_prefixes):
                        slice_set.add(seg)
                        matched_slice = True
                break
        if not matched_slice and compiled_patterns:
            seg = match_slice_from_patterns(f, compiled_patterns)
            if seg and not seg.startswith(".") and not seg.startswith("_"):
                if not slice_prefixes or any((root / sp / seg).is_dir() for sp in slice_prefixes):
                    slice_set.add(seg)

    return full_reasons, sorted(slice_set)


def print_review_surface(
    root: Path,
    changed_files: list[str],
    modified_tracked: set[str],
    config: dict[str, Any],
    base_ref: str | None = None,
    used_head_fallback: bool = False,
    github_summary: bool = False,
) -> None:
    if not changed_files:
        print("[verify:task] Review Surface: 変更ファイルなし")
        return

    changed_set = set(changed_files)
    b = config.get("boundary") or {}
    sdd = config.get("sdd") or {}
    spec_name = sdd.get("specFileName") or "SPEC.md"
    unit_re, e2e_re = _compile_test_regexes(config)
    product_spec = (
        normalize_rel_path(sdd["productSpecPath"])
        if is_configured(sdd.get("productSpecPath"))
        else "docs/PRODUCT_SPEC.md"
    )
    slice_prefixes = [f"{d}/" for d in get_configured_slice_dirs(config)]
    slice_root_prefixes = [f"{d}/" for d in get_slice_roots(config)]
    compiled_patterns = compile_slice_path_patterns(config)
    api_exact = _get_public_api_files(config)
    configured_triggers = get_configured_trigger_paths(config)
    shared_dep_paths = [
        normalize_rel_path(p)
        for p in [
            b.get("sharedDir"),
            b.get("sharedUiDir"),
            b.get("sharedDomainDir"),
            b.get("appDir"),
            *configured_triggers,
        ]
        if is_configured(p) and normalize_rel_path(p)
    ]

    specs: list[str] = []
    contracts: list[str] = []
    auth_guards: list[str] = []
    shared_deps: list[str] = []
    spec_less_tests: list[tuple[str, str]] = []
    internal_count = 0

    for f in changed_files:
        base = posixpath.basename(f)
        is_spec = (
            f in (product_spec, "DESIGN.md", spec_name)
            or f.endswith(f"/{spec_name}")
            or f.startswith("docs/decisions/")
        )
        is_public_api = _is_public_api_file(f, slice_prefixes, api_exact)
        is_contract = is_public_api or _is_migration_or_sql_file(f, unit_re, e2e_re)
        is_auth_guard = AUTH_PATH_RE.search(f) is not None or is_harness_meta_path(f)
        is_shared_dep = any(_matches_prefix(f, p) for p in shared_dep_paths)

        existing_test_suffix: str | None = None
        if f in modified_tracked and (unit_re.search(base) or e2e_re.search(base)):
            synced_with_spec = product_spec in changed_set
            if not synced_with_spec and slice_prefixes:
                seg: str | None = None
                for prefix in slice_root_prefixes:
                    if f.startswith(prefix):
                        seg = f[len(prefix) :].split("/")[0] or None
                        break
                if not seg and compiled_patterns:
                    seg = match_slice_from_patterns(f, compiled_patterns)
                if seg and any(f"{sp}{seg}/{spec_name}" in changed_set for sp in slice_prefixes):
                    synced_with_spec = True
            if not synced_with_spec:
                change_info = inspect_existing_test_change(root, f, base_ref, used_head_fallback)
                if change_info is not None:
                    if change_info.get("deleted"):
                        existing_test_suffix = "(deleted)"
                    elif change_info.get("unknown"):
                        existing_test_suffix = ""
                    else:
                        existing_test_suffix = f"(+{change_info['added']}/-{change_info['removed']})"

        if is_spec:
            specs.append(f)
        elif is_contract:
            contracts.append(f)
        elif is_auth_guard:
            auth_guards.append(f)
        elif is_shared_dep:
            shared_deps.append(f)
        elif existing_test_suffix is not None:
            spec_less_tests.append((f, existing_test_suffix))
        else:
            internal_count += 1

    fmt = lambda items: ", ".join(items) if items else "なし"
    fmt_tests = lambda items: ", ".join(f"{f} {suf}" if suf else f for f, suf in items)
    print("[verify:task] Review Surface (人間レビュー優先面 / 機械検証面):")
    print(f"  - 仕様・Why ({len(specs)}): {fmt(specs)}")
    print(f"  - 公開契約・DB変更 ({len(contracts)}): {fmt(contracts)}")
    print(f"  - 認可・ガード・ルール ({len(auth_guards)}): {fmt(auth_guards)}")
    print(f"  - 共有領域・依存・構成 ({len(shared_deps)}): {fmt(shared_deps)}")
    drift_label = f"[要確認] {fmt_tests(spec_less_tests)}" if spec_less_tests else "なし"
    print(f"  - 仕様未変更の既存テスト変更（弱体化がないか確認） ({len(spec_less_tests)}): {drift_label}")
    print(f"  - スライス内部実装・新規/同期テスト: {internal_count} ファイル（ハーネス＋自動テストで検証）")

    if not github_summary:
        return
    for f, _ in spec_less_tests:
        print(
            f"::warning file={f}::Existing test modified or deleted without corresponding {spec_name} change. "
            "Verify assertions were not weakened."
        )
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if not summary_path:
        return

    code_targets = [f for f in changed_files if not NON_CODE_RE.search(f) and not f.startswith("docs/")]
    allow_adds = 0
    if code_targets:
        diff_cmds = (
            [["diff", "-U0", f"{base_ref}...HEAD", "--", *code_targets]]
            if base_ref
            else [["diff", "-U0", "--", *code_targets], ["diff", "--cached", "-U0", "--", *code_targets]]
        )
        for d_args in diff_cmds:
            proc = subprocess.run(
                ["git", "-c", "core.quotepath=false", *d_args],
                cwd=str(root),
                capture_output=True,
                text=True,
            )
            if proc.returncode == 0:
                allow_adds += sum(1 for ln in proc.stdout.splitlines() if ALLOW_ADD_RE.search(ln))

    md_list = lambda items, empty="_No changes_": "\n".join(f"- `{f}`" for f in items) if items else empty
    md_test_list = (
        "\n".join(f"- `{f}` {suf}" if suf else f"- `{f}`" for f, suf in spec_less_tests)
        if spec_less_tests
        else "_None_"
    )
    md = "\n".join(
        [
            "### Human Review Surface",
            "",
            "#### 1. Specs & Decisions (Why / Acceptance Criteria)",
            md_list(specs),
            "",
            "#### 2. Public Contracts & DB Schema / Migrations",
            md_list(contracts),
            "",
            f"#### 3. Auth, Guards & Rules (New `harness-allow` lines: {allow_adds})",
            md_list(auth_guards),
            "",
            "#### 4. Shared Areas, Dependencies & Build Config",
            md_list(shared_deps),
            "",
            "#### 5. Existing Tests Modified/Deleted Without Spec Change",
            md_test_list,
            "",
            "#### 6. Machine-Verified Slice Internals & New/Synced Tests",
            f"- **{internal_count}** file(s) covered by `check:harness` + `verify:full`",
            "",
        ]
    )
    with open(summary_path, "a", encoding="utf-8") as fh:
        fh.write(md)
