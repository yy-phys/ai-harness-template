from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path
from typing import Any

from .models import AllowEntry, StageResult, Violation
from .common import (
    MAX_FITNESS_FILE_BYTES,
    NON_SOURCE_EXT_RE,
    check_allow_directive,
    collect_files,
    collect_slice_pattern_files,
    is_configured,
    line_index_at,
    list_slices,
    normalize_rel_path,
)

DEFAULT_MIGRATION_DIRS = (
    "migrations",
    "db/migrations",
)

SOURCE_ALLOW_RE = re.compile(r"(?:^|[\s;)}])(?://|#|--|/\*)\s*harness-allow(?::(.*?))?(?:\*/)?\s*$")
SQL_EXT_RE = re.compile(r"\.sql$", re.IGNORECASE)
DROP_TABLE_RE = re.compile(r"\bDROP\s+TABLE\b", re.IGNORECASE)
DROP_COLUMN_RE = re.compile(r"\bDROP\s+COLUMN\b", re.IGNORECASE)
TRUNCATE_RE = re.compile(r"\bTRUNCATE\b", re.IGNORECASE)
ALTER_TABLE_RE = re.compile(r"^\s*ALTER\s+TABLE\b", re.IGNORECASE)
ADD_COL_RE = re.compile(r"\bADD\s+(?:COLUMN\s+)?(?!(?:CONSTRAINT|PRIMARY|FOREIGN|UNIQUE|CHECK)\b)", re.IGNORECASE)
NOT_NULL_RE = re.compile(r"\bNOT\s+NULL\b", re.IGNORECASE)
DEFAULT_RE = re.compile(r"\b(?:DEFAULT|GENERATED|IDENTITY)\b", re.IGNORECASE)
PAREN_RE = re.compile(r"\([^()]*\)")


def strip_sql_comments_and_strings(source: str) -> str:
    normalized = source.replace("\r\n", "\n")
    length = len(normalized)
    out: list[str] = []
    i = 0
    while i < length:
        ch = normalized[i]
        nxt = normalized[i + 1] if i + 1 < length else ""
        if ch == "-" and nxt == "-":
            out.append("  ")
            i += 2
            while i < length and normalized[i] != "\n":
                out.append(" ")
                i += 1
            continue
        if ch == "/" and nxt == "*":
            out.append("  ")
            i += 2
            while i < length:
                if normalized[i] == "*" and i + 1 < length and normalized[i + 1] == "/":
                    out.append("  ")
                    i += 2
                    break
                out.append("\n" if normalized[i] == "\n" else " ")
                i += 1
            continue
        if ch == "'":
            out.append("'")
            i += 1
            while i < length:
                c = normalized[i]
                if c == "'" and i + 1 < length and normalized[i + 1] == "'":
                    out.append("  ")
                    i += 2
                    continue
                if c == "\\" and i + 1 < length:
                    out.append(" ")
                    out.append("\n" if normalized[i + 1] == "\n" else " ")
                    i += 2
                    continue
                if c == "'":
                    out.append("'")
                    i += 1
                    break
                out.append("\n" if c == "\n" else " ")
                i += 1
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def _check_migration_immutability(
    root: Path,
    candidate_dirs: list[str],
    git_root: Path | None = None,
    staged_only: bool = False,
) -> tuple[list[Violation], list[AllowEntry]]:
    repo_root = git_root if git_root is not None else root
    if not (repo_root / ".git").exists() or not candidate_dirs:
        return [], []
    head_chk = subprocess.run(
        ["git", "rev-parse", "--verify", "HEAD"],
        cwd=str(repo_root),
        capture_output=True,
        text=True,
    )
    if head_chk.returncode != 0:
        return [], []

    diff_arg_sets: tuple[list[str], ...] = (
        (["diff", "--cached", "--diff-filter=MD", "--name-status", "HEAD"],)
        if staged_only
        else (
            ["diff", "--diff-filter=MD", "--name-status", "HEAD"],
            ["diff", "--cached", "--diff-filter=MD", "--name-status", "HEAD"],
        )
    )
    changed: dict[str, str] = {}
    for diff_args in diff_arg_sets:
        proc = subprocess.run(
            ["git", "-c", "core.quotepath=false", *diff_args],
            cwd=str(repo_root),
            capture_output=True,
            text=True,
        )
        if proc.returncode != 0:
            continue
        for line in proc.stdout.splitlines():
            parts = line.split("\t", 1)
            if len(parts) != 2:
                continue
            status = parts[0].strip()[:1]
            rel_path = normalize_rel_path(parts[1].strip())
            if not SQL_EXT_RE.search(rel_path):
                continue
            if not any(rel_path.startswith(f"{d}/") for d in candidate_dirs):
                continue
            if status == "D" or rel_path not in changed:
                changed[rel_path] = status

    violations: list[dict[str, str]] = []
    allows: list[dict[str, Any]] = []
    for rel_path in sorted(changed.keys()):
        status = changed[rel_path]
        abs_path = root / rel_path
        if status == "D" or not abs_path.exists():
            violations.append(
                {
                    "msg": f"{rel_path}: 既存の確定済みマイグレーションファイルが削除されています",
                    "fix": "確定済みマイグレーションは不変として残し、変更は新しい連番ファイルで追加してください",
                }
            )
            continue
        try:
            head_lines = abs_path.read_text(encoding="utf-8").replace("\r\n", "\n").split("\n")[:5]
        except (OSError, UnicodeDecodeError):
            violations.append(
                {
                    "msg": f"{rel_path}: 既存の確定済みマイグレーションファイルが改変されています",
                    "fix": "確定済みマイグレーションは不変として残し、変更は新しい連番ファイルで追加してください",
                }
            )
            continue
        directive = check_allow_directive(head_lines, list(range(len(head_lines))), r"--|//")
        if directive["invalidReason"]:
            violations.append(
                {
                    "msg": f"{rel_path}:1: harness-allow の理由が不足しています",
                    "fix": "先頭5行以内に `-- harness-allow: <5文字以上の具体的な理由>` を明記してください",
                }
            )
        elif directive["allowed"]:
            allow_line = 1
            allow_re = re.compile(r"(?:--|//)\s*harness-allow:")
            for idx, ln in enumerate(head_lines):
                if allow_re.search(ln):
                    allow_line = idx + 1
                    break
            allows.append(
                {
                    "stage": "migration-safety",
                    "file": rel_path,
                    "line": allow_line,
                    "reason": directive["reason"],
                }
            )
        else:
            violations.append(
                {
                    "msg": f"{rel_path}: 既存の確定済みマイグレーションファイルが改変されています",
                    "fix": "変更は新しい連番ファイルで追加してください（人間承認済みの場合のみ先頭5行以内に `-- harness-allow: <5文字以上の理由>` を明記可）",
                }
            )
    return violations, allows


def check_migration_safety(
    root: Path,
    config: dict[str, Any],
    git_root: Path | None = None,
    staged_only: bool | None = None,
) -> StageResult:
    ms = config.get("migrationSafety") or {}
    if isinstance(ms, dict) and ms.get("enabled") is False:
        return {"violations": [], "skipped": "migrationSafety 無効のためスキップ"}
    raw_dirs = ms.get("dirs") if isinstance(ms, dict) and isinstance(ms.get("dirs"), list) else DEFAULT_MIGRATION_DIRS
    candidate_dirs = [normalize_rel_path(d) for d in raw_dirs if is_configured(d)]
    check_immutability = ms.get("checkImmutability") is not False if isinstance(ms, dict) else True

    violations: list[dict[str, str]] = []
    allows: list[dict[str, Any]] = []
    if check_immutability:
        env_git_root = os.environ.get("HARNESS_GIT_ROOT")
        effective_git_root = git_root if git_root is not None else (Path(env_git_root).resolve() if env_git_root else root)
        effective_staged = staged_only if staged_only is not None else (os.environ.get("HARNESS_STAGED_ONLY") == "1")
        imm_violations, imm_allows = _check_migration_immutability(
            root, candidate_dirs, git_root=effective_git_root, staged_only=effective_staged
        )
        violations.extend(imm_violations)
        allows.extend(imm_allows)

    seen: set[Path] = set()
    sql_files: list[Path] = []
    for d in candidate_dirs:
        for file_abs in collect_files(root / d, SQL_EXT_RE):
            rf = file_abs.resolve()
            if rf not in seen:
                seen.add(rf)
                sql_files.append(rf)
    if not sql_files:
        if violations or allows:
            return {"violations": violations, "allows": allows}
        return {"violations": [], "skipped": "マイグレーションSQL未作成のためスキップ"}

    root_res = root.resolve()

    for file_abs in sql_files:
        rel_file = file_abs.relative_to(root_res).as_posix()
        raw = file_abs.read_text(encoding="utf-8").replace("\r\n", "\n")
        raw_lines = raw.split("\n")
        stripped = strip_sql_comments_and_strings(raw)

        stmt_start = 0
        for pos in range(len(stripped) + 1):
            if pos < len(stripped) and stripped[pos] != ";":
                continue
            chunk = stripped[stmt_start:pos]
            prev_start = stmt_start
            stmt_start = pos + 1
            m_ns = re.search(r"\S", chunk)
            if m_ns is None:
                continue
            first_char_idx = prev_start + m_ns.start()
            last_char_idx = prev_start + len(chunk.rstrip()) - 1
            start_line = line_index_at(stripped, first_char_idx)
            end_line = line_index_at(stripped, max(first_char_idx, last_char_idx))
            stmt_text = chunk.strip()

            hits: list[dict[str, str]] = []
            if DROP_TABLE_RE.search(stmt_text):
                hits.append(
                    {
                        "msg": "破壊的DDL (DROP TABLE) が検出されました",
                        "fix": "稼働データの消失を防ぐため二段階移行とし、人間承認済みの場合のみ `-- harness-allow: <5文字以上の理由>` を明記してください",
                    }
                )
            if DROP_COLUMN_RE.search(stmt_text):
                hits.append(
                    {
                        "msg": "破壊的DDL (DROP COLUMN) が検出されました",
                        "fix": "後方互換デプロイのため先にアプリ側のカラム参照を廃止し、人間承認済みの削除フェーズのみ `-- harness-allow: <5文字以上の理由>` を明記してください",
                    }
                )
            if TRUNCATE_RE.search(stmt_text):
                hits.append(
                    {
                        "msg": "データ全削除DDL (TRUNCATE) が検出されました",
                        "fix": "マイグレーション内での TRUNCATE を避けてください（人間承認済みの場合のみ `-- harness-allow: <5文字以上の理由>` を明記）",
                    }
                )
            if ALTER_TABLE_RE.search(stmt_text):
                collapsed = stmt_text
                while PAREN_RE.search(collapsed):
                    collapsed = PAREN_RE.sub("", collapsed)
                for clause in collapsed.split(","):
                    if ADD_COL_RE.search(clause) and NOT_NULL_RE.search(clause) and not DEFAULT_RE.search(clause):
                        hits.append(
                            {
                                "msg": "後方互換性のない NOT NULL カラム追加（DEFAULT 未指定）が検出されました",
                                "fix": "既存行への適用失敗を防ぐため DEFAULT 値を付与するか、NULL許容で追加→バックフィル→NOT NULL制約付与の段階移行にしてください（空テーブル確定時のみ `-- harness-allow: <理由>` 可）",
                            }
                        )
                        break

            if not hits:
                continue
            directive = check_allow_directive(raw_lines, list(range(start_line, end_line + 1)), r"--|//")
            if directive["invalidReason"]:
                violations.append(
                    {
                        "msg": f"{rel_file}:{start_line + 1}: harness-allow の理由が不足しています",
                        "fix": "`-- harness-allow: <5文字以上の具体的な理由>` を明記してください",
                    }
                )
            elif directive["allowed"]:
                allows.append(
                    {
                        "stage": "migration-safety",
                        "file": rel_file,
                        "line": start_line + 1,
                        "reason": directive["reason"],
                    }
                )
            else:
                for hit in hits:
                    violations.append({"msg": f"{rel_file}:{start_line + 1}: {hit['msg']}", "fix": hit["fix"]})
    dedup_allows: list[dict[str, Any]] = []
    seen_allow_keys: set[tuple[str, int, str]] = set()
    for a in allows:
        key = (str(a.get("file")), int(a.get("line", 0)), str(a.get("reason")))
        if key not in seen_allow_keys:
            seen_allow_keys.add(key)
            dedup_allows.append(a)
    return {"violations": violations, "allows": dedup_allows}


def check_allow_audit(root: Path, config: dict[str, Any]) -> StageResult:
    b = config.get("boundary") or {}
    sdd = config.get("sdd") or {}
    f = config.get("fitness") if isinstance(config.get("fitness"), dict) else {}
    target_dirs = [sl["absDir"] for sl in list_slices(root, config)]
    for rel in [
        b.get("sharedDir"),
        b.get("sharedDomainDir"),
        b.get("sharedUiDir"),
        b.get("appDir"),
        sdd.get("unitTestDir"),
        sdd.get("e2eTestDir"),
        *(f.get("extraDirs") if isinstance(f.get("extraDirs"), list) else []),
    ]:
        if is_configured(rel):
            target_dirs.append(root / normalize_rel_path(rel))

    source_files: set[Path] = set()
    for abs_dir in target_dirs:
        for file_abs in collect_files(abs_dir):
            if NON_SOURCE_EXT_RE.search(file_abs.name) or SQL_EXT_RE.search(file_abs.name):
                continue
            source_files.add(file_abs.resolve())
    for item in collect_slice_pattern_files(root, config):
        abs_path: Path = item["absPath"]
        if NON_SOURCE_EXT_RE.search(abs_path.name) or SQL_EXT_RE.search(abs_path.name):
            continue
        source_files.add(abs_path)

    if not source_files:
        return {"violations": [], "allows": [], "skipped": "検査対象のソースファイル未作成のためスキップ"}

    violations: list[dict[str, str]] = []
    allows: list[dict[str, Any]] = []
    root_res = root.resolve()

    for file_abs in sorted(source_files, key=lambda p: p.as_posix()):
        try:
            if file_abs.stat().st_size > MAX_FITNESS_FILE_BYTES:
                continue
            rel_file = file_abs.relative_to(root_res).as_posix()
            raw_lines = file_abs.read_text(encoding="utf-8").replace("\r\n", "\n").split("\n")
        except (OSError, UnicodeDecodeError):
            continue
        for idx, line in enumerate(raw_lines):
            match = SOURCE_ALLOW_RE.search(line)
            if not match:
                continue
            reason = (match.group(1) or "").strip()
            if len(reason) >= 5:
                allows.append({"stage": "allow", "file": rel_file, "line": idx + 1, "reason": reason})
            else:
                violations.append(
                    {
                        "msg": f"{rel_file}:{idx + 1}: harness-allow の理由が不足しています",
                        "fix": "`// harness-allow: <5文字以上の具体的な理由>`（または言語のコメント形式）を明記してください",
                    }
                )
    dedup_allows: list[dict[str, Any]] = []
    seen_allow_keys: set[tuple[str, int, str]] = set()
    for a in allows:
        key = (str(a.get("file")), int(a.get("line", 0)), str(a.get("reason")))
        if key not in seen_allow_keys:
            seen_allow_keys.add(key)
            dedup_allows.append(a)
    return {"violations": violations, "allows": dedup_allows}
