#!/usr/bin/env python3
"""Example customCheck for destructive ORM code migrations (zero external deps).

Copy to scripts/project-checks/check_code_migrations.py and register it in
harness.config.json under "customChecks":
  { "name": "code-migrations", "cmd": "python3 scripts/project-checks/check_code_migrations.py" }
"""
from __future__ import annotations

import os
import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True

DEFAULT_DIRS = (
    "alembic/versions",
    "db/migrate",
    "migrations",
    "prisma/migrations",
    "drizzle",
)
CODE_EXTS = frozenset({".py", ".rb", ".ts", ".js", ".go", ".rs", ".java", ".kt", ".cs"})
IGNORED_DIRS = frozenset({"node_modules", "__pycache__", ".venv", "venv", "target", "dist", "build"})

ALLOW_RE = re.compile(r"(?:#|//)\s*harness-allow(?::(.*))?$")
PURE_COMMENT_RE = re.compile(r"^\s*(?:#|//|\*|/\*)")
RULES: tuple[tuple[re.Pattern[str], str, str], ...] = (
    (
        re.compile(r"\b(?:drop_table|dropTable|DeleteModel)\b"),
        "破壊的ORM操作 (テーブル削除) が検出されました",
        "二段階移行とし、人間承認済みの場合のみ `# harness-allow: <5文字以上の理由>` (または `//`) を付記してください",
    ),
    (
        re.compile(r"\b(?:drop_column|remove_column|dropColumn|RemoveField)\b"),
        "破壊的ORM操作 (カラム削除) が検出されました",
        "参照廃止リリース後の削除フェーズとし、承認済み時のみ `# harness-allow: <5文字以上の理由>` を付記してください",
    ),
    (
        re.compile(r"\b(?:truncate_table|TRUNCATE)\b|\.truncate\s*\("),
        "データ全削除ORM操作 (TRUNCATE) が検出されました",
        "マイグレーション内での全削除を避けてください（承認済み時のみ `# harness-allow: <5文字以上の理由>`）",
    ),
)


def _resolve_root(argv: list[str]) -> Path:
    for arg in argv:
        if arg.startswith("--root="):
            return Path(arg[len("--root=") :]).resolve()
    env_root = os.environ.get("HARNESS_ROOT")
    return Path(env_root).resolve() if env_root else Path.cwd().resolve()


def _resolve_dirs(argv: list[str]) -> tuple[str, ...]:
    for arg in argv:
        if arg.startswith("--dirs="):
            items = [d.strip().replace("\\", "/").strip("/") for d in arg[len("--dirs=") :].split(",")]
            return tuple(d for d in items if d)
    return DEFAULT_DIRS


def _collect_code_files(base: Path) -> list[Path]:
    if not base.is_dir():
        return []
    out: list[Path] = []
    for entry in sorted(base.iterdir(), key=lambda p: p.name):
        if entry.is_dir():
            if entry.name.startswith(".") or entry.name in IGNORED_DIRS:
                continue
            out.extend(_collect_code_files(entry))
        elif entry.is_file() and entry.suffix.lower() in CODE_EXTS:
            out.append(entry)
    return out


def _check_allow(lines: list[str], idx: int) -> tuple[bool, bool, str]:
    candidates = [lines[idx]]
    if idx > 0 and PURE_COMMENT_RE.search(lines[idx - 1]):
        candidates.append(lines[idx - 1])
    saw_invalid = False
    for text in candidates:
        m = ALLOW_RE.search(text)
        if not m:
            continue
        reason = (m.group(1) or "").strip()
        if len(reason) >= 5:
            return True, False, reason
        saw_invalid = True
    return False, saw_invalid, ""


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    root = _resolve_root(args)
    dirs = _resolve_dirs(args)

    seen: set[Path] = set()
    files: list[Path] = []
    for rel_dir in dirs:
        for f in _collect_code_files(root / rel_dir):
            rf = f.resolve()
            if rf not in seen:
                seen.add(rf)
                files.append(rf)

    if not files:
        print("[SKIP] code-migrations: 対象ファイル未作成のためスキップ")
        return 0

    violations: list[tuple[str, int, str, str]] = []
    allows: list[tuple[str, int, str]] = []
    for f in files:
        rel = f.relative_to(root).as_posix()
        try:
            lines = f.read_text(encoding="utf-8").replace("\r\n", "\n").splitlines()
        except (OSError, UnicodeDecodeError):
            continue
        for idx, line in enumerate(lines):
            if PURE_COMMENT_RE.search(line):
                continue
            matched = [(msg, fix) for pat, msg, fix in RULES if pat.search(line)]
            if not matched:
                continue
            allowed, invalid_reason, reason = _check_allow(lines, idx)
            if invalid_reason:
                violations.append(
                    (
                        rel,
                        idx + 1,
                        "harness-allow の理由が不足しています",
                        "`# harness-allow: <5文字以上の具体的な理由>`（または `//`）を明記してください",
                    )
                )
            elif allowed:
                allows.append((rel, idx + 1, reason))
            else:
                for msg, fix in matched:
                    violations.append((rel, idx + 1, msg, fix))

    if violations:
        print(f"[FAIL] code-migrations ({len(violations)}件)", file=sys.stderr)
        for rel, line_no, msg, fix in violations:
            print(f"  - {rel}:{line_no}: {msg}", file=sys.stderr)
            print(f"    [FIX] {fix}", file=sys.stderr)
        return 1

    print("[PASS] code-migrations")
    if allows:
        print(f"[INFO] harness-allow 検出 ({len(allows)}件):")
        for rel, line_no, reason in allows:
            print(f"  - {rel}:{line_no} - {reason}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
