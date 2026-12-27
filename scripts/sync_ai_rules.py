#!/usr/bin/env python3
from __future__ import annotations

import json
import re
import sys

sys.dont_write_bytecode = True

from harness.common import PLACEHOLDER_RE, resolve_root
from harness.config import VALID_PROFILES, get_profile

RULE_FILES = (
    ".ai-rules/00-core-immutable.md",
    ".ai-rules/10-project-config.md",
    ".ai-rules/20-project-mutable.md",
)
ALWAYS_CHECKED_FILES = (
    ".ai-rules/10-project-config.md",
    "docs/PRODUCT_SPEC.md",
    "harness.config.json",
    ".github/workflows/ci.yml",
    "README.md",
)
MAX_MUTABLE_LINES = 50
INIT_MARKERS = ("<!-- INIT_REQUIRED -->", "# INIT_REQUIRED")


def _check_init_file(rel_path: str, raw: str, errors: list[str]) -> None:
    if rel_path.endswith(".json"):
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, dict) and parsed.get("_initRequired") is True:
                errors.append(f'{rel_path} has "_initRequired": true. Remove it after bootstrap.')
        except json.JSONDecodeError as err:
            errors.append(f"{rel_path} is invalid JSON: {err}")
    elif any(marker in raw for marker in INIT_MARKERS):
        errors.append(f"{rel_path} still contains an init marker. Complete bootstrap first.")

    matches = sorted(set(PLACEHOLDER_RE.findall(raw)))
    if matches:
        errors.append(f"{rel_path} contains unresolved placeholders: {', '.join(matches)}")


def main() -> int:
    argv = sys.argv[1:]
    root = resolve_root(__file__, argv)
    is_check = "--check" in argv
    errors: list[str] = []

    config_data = None
    is_init_required = False
    config_path = root / "harness.config.json"
    if config_path.exists():
        try:
            parsed = json.loads(config_path.read_text(encoding="utf-8"))
            if isinstance(parsed, dict):
                config_data = parsed
                is_init_required = parsed.get("_initRequired") is True
                raw_profile = parsed.get("profile")
                if raw_profile is not None and not is_init_required and raw_profile not in VALID_PROFILES:
                    allowed = " | ".join(VALID_PROFILES)
                    errors.append(f"harness.config.json has invalid profile {raw_profile!r}. Use one of: {allowed}.")
        except (OSError, json.JSONDecodeError):
            pass

    effective_profile = get_profile(config_data) if isinstance(config_data, dict) else "web-ui"
    design_required = is_init_required or effective_profile == "web-ui"

    for rel_path in ALWAYS_CHECKED_FILES:
        full_path = root / rel_path
        if not full_path.exists():
            errors.append(f"Missing required file: {rel_path}")
            continue
        _check_init_file(rel_path, full_path.read_text(encoding="utf-8"), errors)

    design_path = root / "DESIGN.md"
    if design_path.exists():
        _check_init_file("DESIGN.md", design_path.read_text(encoding="utf-8"), errors)
    elif design_required:
        errors.append(
            f"Missing required file: DESIGN.md (required when profile is '{effective_profile}'). "
            "Create DESIGN.md or change profile in harness.config.json."
        )

    if is_check and (root / "BOOTSTRAP.md").exists():
        errors.append("BOOTSTRAP.md still exists. Remove BOOTSTRAP.md after completing initialization.")
    if is_check:
        readme_path = root / "README.md"
        if readme_path.exists() and not readme_path.read_text(encoding="utf-8").strip():
            errors.append("README.md is empty. Rewrite README.md for the app during bootstrap.")

    sections: list[str] = []
    for rel_path in RULE_FILES:
        full_path = root / rel_path
        if not full_path.exists():
            if rel_path not in ALWAYS_CHECKED_FILES:
                errors.append(f"Missing required file: {rel_path}")
            sections.append("")
            continue
        raw = full_path.read_text(encoding="utf-8").replace("\r\n", "\n")
        cleaned = re.sub(r"\n{3,}", "\n\n", re.sub(r"<!--[\s\S]*?-->", "", raw)).strip()
        if rel_path.endswith("20-project-mutable.md"):
            lines = len(cleaned.split("\n")) if cleaned else 0
            if lines > MAX_MUTABLE_LINES:
                errors.append(f"{rel_path} exceeds {MAX_MUTABLE_LINES} lines ({lines}).")
        sections.append(cleaned)

    if errors:
        for err in errors:
            print(f"[sync-ai-rules] ERROR: {err}", file=sys.stderr)
        return 1

    banner = (
        "<!-- AUTO-GENERATED FROM .ai-rules/. DO NOT EDIT DIRECTLY. "
        'RUN "python3 scripts/sync_ai_rules.py" AFTER UPDATING .ai-rules/ -->'
    )
    output = f"{banner}\n\n" + "\n\n---\n\n".join(sections) + "\n"
    out_path = root / "AGENTS.md"

    if is_check:
        current = out_path.read_bytes().decode("utf-8") if out_path.exists() else ""
        if current != output:
            if current.replace("\r\n", "\n") == output:
                print(
                    "[sync-ai-rules] ERROR: AGENTS.md uses CRLF line endings (LF required). "
                    "Run: python3 scripts/sync_ai_rules.py",
                    file=sys.stderr,
                )
            else:
                print(
                    "[sync-ai-rules] ERROR: AGENTS.md is out of sync. Run: python3 scripts/sync_ai_rules.py",
                    file=sys.stderr,
                )
            return 1
        return 0

    out_path.write_bytes(output.encode("utf-8"))
    print("Synced .ai-rules/ (00, 10, 20) -> AGENTS.md")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
