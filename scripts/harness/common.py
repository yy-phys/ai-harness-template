from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .models import AllowDirectiveResult, SliceInfo, SlicePatternFile

PLACEHOLDER_RE = re.compile(r"\{\{[A-Z0-9_]+\}\}")
NON_SOURCE_EXT_RE = re.compile(
    r"\.(?:md|json|lock|svg|png|jpg|jpeg|webp|gif|ico|woff|woff2|map|snap|pdf|zip)$",
    re.IGNORECASE,
)
MAX_FITNESS_FILE_BYTES = 512 * 1024

DEFAULT_UNIT_TEST_REGEX = r"(?:(?:[_.]test|[_.]spec)\.[A-Za-z0-9]+$|Tests?\.[A-Za-z0-9]+$)"
DEFAULT_E2E_TEST_REGEX = r"(?:[_.]e2e(?:[_.]test|[_.]spec)?\.[A-Za-z0-9]+$|E2eTests?\.[A-Za-z0-9]+$)"
HARNESS_META_EXACT = frozenset({"harness.config.json", "AGENTS.md"})
HARNESS_META_PREFIXES = (".ai-rules/", ".agents/skills/", "scripts/", ".github/")
SHELL_BUILTINS = frozenset({"test", "[", "printf", "echo", "true", "false", "cd", "exit", ".", ":"})
SHELL_PREFIX_CMDS = frozenset({"env", "command", "exec", "time"})

IGNORED_DIRS = frozenset(
    {
        "node_modules",
        "target",
        "dist",
        "build",
        "out",
        "coverage",
        "test-results",
        "playwright-report",
        "__pycache__",
        "venv",
        ".venv",
        ".pytest_cache",
        ".harness",
    }
)


def resolve_root(script_file: str, argv: list[str]) -> Path:
    for arg in argv:
        if arg.startswith("--root="):
            return Path(arg[len("--root=") :]).resolve()
    env_root = os.environ.get("HARNESS_ROOT")
    if env_root:
        return Path(env_root).resolve()
    return Path(script_file).resolve().parent.parent


def normalize_rel_path(p: str) -> str:
    text = p.replace("\\", "/")
    while text.startswith("./"):
        text = text[2:]
    return text.rstrip("/")


def is_harness_meta_path(rel_path: str) -> bool:
    norm = normalize_rel_path(rel_path)
    return norm in HARNESS_META_EXACT or any(norm.startswith(p) for p in HARNESS_META_PREFIXES)


def is_ci_env() -> bool:
    return os.environ.get("CI", "").strip().lower() in ("1", "true", "yes")


def should_skip_step_for_env(step: object, cmd_text: str, root: Path | None = None) -> str | None:
    if not isinstance(step, dict) or is_ci_env():
        return None
    if step.get("ciOnly") is True:
        return "ciOnly"
    if step.get("optionalInLocal") is True:
        probe_cmd = step.get("probeCmd")
        if is_configured(probe_cmd):
            env = dict(os.environ)
            env["PYTHONDONTWRITEBYTECODE"] = "1"
            try:
                proc = subprocess.run(
                    str(probe_cmd).strip(),
                    cwd=str(root) if root is not None else None,
                    shell=True,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    env=env,
                )
            except OSError:
                return "optionalInLocal: probeCmd 失敗"
            if proc.returncode != 0:
                return "optionalInLocal: probeCmd 失敗"
            return None
        try:
            tokens = shlex.split(cmd_text)
        except ValueError:
            return None
        idx = 0
        while idx < len(tokens):
            tok = tokens[idx]
            if ("=" in tok and not tok.startswith("=")) or tok in SHELL_PREFIX_CMDS:
                idx += 1
                continue
            break
        if idx >= len(tokens):
            return None
        exe = tokens[idx]
        if "/" in exe or exe in SHELL_BUILTINS:
            return None
        if shutil.which(exe) is None:
            return f"optionalInLocal: '{exe}' 未導入"
    return None


def is_configured(val: object) -> bool:
    return (
        isinstance(val, str)
        and len(val.strip()) > 0
        and val.strip() != "該当なし"
        and PLACEHOLDER_RE.search(val) is None
    )


def count_lines(raw: str) -> int:
    content = raw.replace("\r\n", "\n").strip()
    return len(content.split("\n")) if content else 0


def line_index_at(text: str, index: int) -> int:
    return text.count("\n", 0, index)


def median(values: list[float]) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    mid = len(ordered) // 2
    if len(ordered) % 2 == 0:
        return (ordered[mid - 1] + ordered[mid]) / 2.0
    return float(ordered[mid])


def collect_files(dir_path: Path, file_regex: re.Pattern[str] | None = None) -> list[Path]:
    if not dir_path.exists() or not dir_path.is_dir():
        return []
    out: list[Path] = []
    for entry in sorted(dir_path.iterdir(), key=lambda p: p.name):
        if entry.is_dir():
            if entry.name.startswith(".") or entry.name in IGNORED_DIRS:
                continue
            out.extend(collect_files(entry, file_regex))
        elif entry.is_file():
            if file_regex is None or file_regex.search(entry.name):
                out.append(entry)
    return out


def list_subdirs(dir_path: Path) -> list[str]:
    if not dir_path.exists() or not dir_path.is_dir():
        return []
    return sorted(
        entry.name
        for entry in dir_path.iterdir()
        if entry.is_dir()
        and not entry.name.startswith(".")
        and not entry.name.startswith("_")
        and entry.name not in IGNORED_DIRS
    )


def get_configured_slice_dirs(config: dict[str, Any]) -> list[str]:
    seen: list[str] = []
    boundary = config.get("boundary")
    if not isinstance(boundary, dict):
        return seen
    slice_dir = boundary.get("sliceDir")
    if is_configured(slice_dir):
        norm = normalize_rel_path(slice_dir)
        if norm and norm not in seen:
            seen.append(norm)
    slice_dirs = boundary.get("sliceDirs")
    if isinstance(slice_dirs, list):
        for rel in slice_dirs:
            if not is_configured(rel):
                continue
            norm = normalize_rel_path(rel)
            if norm and norm not in seen:
                seen.append(norm)
    return seen


def _has_meaningful_files(dir_path: Path) -> bool:
    if not dir_path.exists() or not dir_path.is_dir():
        return False
    for entry in dir_path.iterdir():
        if entry.name.startswith("."):
            continue
        if entry.is_dir():
            if entry.name in IGNORED_DIRS:
                continue
            if _has_meaningful_files(entry):
                return True
        elif entry.is_file():
            return True
    return False


def list_slices(root: Path, config: dict[str, Any]) -> list[SliceInfo]:
    out: list[SliceInfo] = []
    for root_rel in get_configured_slice_dirs(config):
        root_abs = root / root_rel
        for name in list_subdirs(root_abs):
            abs_dir = root_abs / name
            if not _has_meaningful_files(abs_dir):
                continue
            out.append(
                {
                    "name": name,
                    "rootRel": root_rel,
                    "relDir": f"{root_rel}/{name}",
                    "absDir": abs_dir,
                }
            )
    return out


def compile_slice_path_patterns(config: dict[str, Any]) -> list[dict[str, Any]]:
    boundary = config.get("boundary")
    raw_list = boundary.get("slicePathPatterns") if isinstance(boundary, dict) else None
    if not isinstance(raw_list, list):
        return []

    compiled: list[dict[str, Any]] = []
    for raw in raw_list:
        if not is_configured(raw):
            continue
        pattern = normalize_rel_path(raw)
        if "{slice}" not in pattern:
            continue
        m_meta = re.search(r"\{slice\}|\*|\?", pattern)
        before_meta = pattern if m_meta is None else pattern[: m_meta.start()]
        last_slash = before_meta.rfind("/")
        static_prefix = "" if last_slash == -1 else before_meta[:last_slash]

        expr = pattern.replace("{slice}", "__HARNESS_SLICE_TOKEN__")
        expr = re.sub(r"/\*\*/", "__HARNESS_SLASH_DS_SLASH__", expr)
        expr = re.sub(r"\*\*/", "__HARNESS_DS_SLASH__", expr)
        expr = re.sub(r"/\*\*$", "__HARNESS_SLASH_DS__", expr)
        expr = expr.replace("**", "__HARNESS_DS__")
        expr = expr.replace("*", "__HARNESS_STAR__")
        expr = expr.replace("?", "__HARNESS_Q__")
        expr = re.escape(expr)
        expr = (
            expr.replace("__HARNESS_SLASH_DS_SLASH__", "(?:/.+/|/)")
            .replace("__HARNESS_DS_SLASH__", "(?:.+/)?")
            .replace("__HARNESS_SLASH_DS__", "(?:/.*)?")
            .replace("__HARNESS_DS__", ".*")
            .replace("__HARNESS_STAR__", "[^/]*")
            .replace("__HARNESS_Q__", "[^/]")
        )
        first = True

        def _replace_token(_match: re.Match[str]) -> str:
            nonlocal first
            if first:
                first = False
                return "([A-Za-z0-9._-]+)"
            return r"\1"

        expr = re.sub("__HARNESS_SLICE_TOKEN__", _replace_token, expr)
        compiled.append({"regex": re.compile(f"^{expr}$"), "staticPrefix": static_prefix})
    return compiled


def match_slice_from_patterns(rel_file: str, compiled: list[dict[str, Any]]) -> str | None:
    for item in compiled:
        match = item["regex"].match(rel_file)
        if match and match.group(1):
            return match.group(1)
    return None


def collect_slice_pattern_files(root: Path, config: dict[str, Any]) -> list[SlicePatternFile]:
    patterns = compile_slice_path_patterns(config)
    if not patterns:
        return []
    seen: set[Path] = set()
    out: list[SlicePatternFile] = []
    for item in patterns:
        static_prefix = item["staticPrefix"]
        start_dir = root / static_prefix if static_prefix else root
        for file_abs in collect_files(start_dir):
            resolved = file_abs.resolve()
            if resolved in seen:
                continue
            try:
                rel_path = resolved.relative_to(root.resolve()).as_posix()
            except ValueError:
                continue
            match = item["regex"].match(rel_path)
            if not match or not match.group(1):
                continue
            seen.add(resolved)
            out.append({"absPath": resolved, "relPath": rel_path, "sliceName": match.group(1)})
    return out


def check_allow_directive(
    raw_lines: list[str], line_indices: list[int], comment_prefix: str = r"--|//"
) -> AllowDirectiveResult:
    inline_re = re.compile(rf"(?:{comment_prefix})\s*harness-allow(?::(.*))?$")
    preceding_re = re.compile(rf"^\s*(?:{comment_prefix})\s*harness-allow(?::(.*))?$")
    inline_set = set(line_indices)
    preceding_set = {idx - 1 for idx in line_indices if idx > 0 and (idx - 1) not in inline_set}

    saw_invalid = False
    for idx in sorted(inline_set):
        line = raw_lines[idx] if 0 <= idx < len(raw_lines) else ""
        match = inline_re.search(line)
        if match:
            reason = (match.group(1) or "").strip()
            if len(reason) >= 5:
                return {"allowed": True, "invalidReason": False, "reason": reason}
            saw_invalid = True

    for idx in sorted(preceding_set):
        line = raw_lines[idx] if 0 <= idx < len(raw_lines) else ""
        match = preceding_re.search(line)
        if match:
            reason = (match.group(1) or "").strip()
            if len(reason) >= 5:
                return {"allowed": True, "invalidReason": False, "reason": reason}
            saw_invalid = True

    return {"allowed": False, "invalidReason": saw_invalid, "reason": ""}


def _is_positive_int_like(val: object) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool) and val > 0


def get_telemetry_options(root: Path, config: dict[str, Any]) -> dict[str, Any]:
    tel = config.get("telemetry")
    if tel is False or os.environ.get("HARNESS_NO_TELEMETRY") == "1":
        return {"enabled": False}
    if isinstance(tel, dict) and tel.get("enabled") is False:
        return {"enabled": False}
    rel_path = (
        normalize_rel_path(tel["path"])
        if isinstance(tel, dict) and is_configured(tel.get("path"))
        else ".harness/metrics.jsonl"
    )
    max_entries = (
        int(tel["maxEntries"])
        if isinstance(tel, dict) and _is_positive_int_like(tel.get("maxEntries"))
        else 500
    )
    return {"enabled": True, "absPath": root / rel_path, "maxEntries": max_entries}


def append_metric(root: Path, config: dict[str, Any], entry: dict[str, Any], disabled: bool = False) -> None:
    if disabled:
        return
    opts = get_telemetry_options(root, config)
    if not opts.get("enabled"):
        return
    try:
        abs_path: Path = opts["absPath"]
        abs_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"ts": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"), **entry}
        with abs_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(payload, ensure_ascii=False) + "\n")
        lines = [line for line in abs_path.read_text(encoding="utf-8").splitlines() if line]
        max_entries: int = opts["maxEntries"]
        if len(lines) > max_entries:
            abs_path.write_text("\n".join(lines[-max_entries:]) + "\n", encoding="utf-8")
    except OSError:
        # Telemetry must never break harness execution
        pass


def read_telemetry(root: Path, config: dict[str, Any]) -> dict[str, Any]:
    tel = config.get("telemetry")
    rel_path = (
        normalize_rel_path(tel["path"])
        if isinstance(tel, dict) and is_configured(tel.get("path"))
        else ".harness/metrics.jsonl"
    )
    abs_path = root / rel_path
    if not abs_path.exists():
        return {"exists": False, "entries": []}
    entries: list[dict[str, Any]] = []
    try:
        for line in abs_path.read_text(encoding="utf-8").splitlines():
            trimmed = line.strip()
            if not trimmed:
                continue
            try:
                parsed = json.loads(trimmed)
                if isinstance(parsed, dict):
                    entries.append(parsed)
            except json.JSONDecodeError:
                continue
    except OSError:
        return {"exists": False, "entries": []}
    return {"exists": True, "entries": entries}
