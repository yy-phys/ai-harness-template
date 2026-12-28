#!/usr/bin/env python3
from __future__ import annotations

import sys
import time
from pathlib import Path
from typing import Any

sys.dont_write_bytecode = True

from harness.common import append_metric, resolve_root
from harness.config import load_config
from harness.stage_fitness import check_fitness
from harness.stages_audit import check_allow_audit, check_migration_safety
from harness.stages_core import check_custom, check_rules, check_sdd, check_trace

VALID_STAGES = ("rules", "sdd", "trace", "migration-safety", "allow", "fitness", "custom")


def main() -> int:
    argv = sys.argv[1:]
    script_dir = Path(__file__).resolve().parent
    root = resolve_root(__file__, argv)
    git_root_arg = next((a for a in argv if a.startswith("--git-root=")), None)
    git_root = Path(git_root_arg[len("--git-root=") :]).resolve() if git_root_arg else None
    staged_only = True if "--staged-only" in argv else None
    run_all = "--all" in argv
    only_arg = next((a for a in argv if a.startswith("--only=")), None)
    selected: list[str] | None = None
    if only_arg is not None:
        selected = [s.strip() for s in only_arg[len("--only=") :].split(",") if s.strip()]
        unknown = [s for s in selected if s not in VALID_STAGES]
        if unknown:
            print(f"[check-harness] Unknown stage(s): {', '.join(unknown)}", file=sys.stderr)
            print(f"[FIX] Valid stages: {', '.join(VALID_STAGES)}", file=sys.stderr)
            return 1

    loaded = load_config(root)
    if not loaded["ok"]:
        for v in loaded["violations"]:
            print(f"[FAIL:config] {v['msg']}\n  [FIX] {v['fix']}", file=sys.stderr)
        return 1
    config: dict[str, Any] = loaded["config"]

    stage_map = {
        "rules": lambda: check_rules(root, script_dir),
        "sdd": lambda: check_sdd(root, config),
        "trace": lambda: check_trace(root, config),
        "migration-safety": lambda: check_migration_safety(root, config, git_root=git_root, staged_only=staged_only),
        "allow": lambda: check_allow_audit(root, config),
        "fitness": lambda: check_fitness(root, config),
        "custom": lambda: check_custom(root, config),
    }

    stages_to_run = selected if selected is not None else list(VALID_STAGES)
    started = time.monotonic()
    failed_count = 0
    failed_stages: list[str] = []
    warning_stages: list[str] = []
    all_allows: list[dict[str, Any]] = []

    for stage in stages_to_run:
        res = stage_map[stage]()
        allows = res.get("allows") or []
        if allows:
            all_allows.extend(allows)
        for info in res.get("infos") or []:
            print(f"[INFO] {stage}: {info}")
        violations = res.get("violations") or []
        warnings = res.get("warnings") or []
        if violations:
            failed_count += 1
            failed_stages.append(stage)
            print(f"\n[FAIL] stage: {stage} ({len(violations)}件)", file=sys.stderr)
            for v in violations:
                print(f"  - {v['msg']}", file=sys.stderr)
                if v.get("fix"):
                    print(f"    [FIX] {v['fix']}", file=sys.stderr)
            print(f"  [RE-RUN] python3 scripts/check_harness.py --only={stage}", file=sys.stderr)
            if not run_all:
                append_metric(
                    root,
                    config,
                    {
                        "tool": "check-harness",
                        "ok": False,
                        "totalSec": round(time.monotonic() - started, 2),
                        "stages": stages_to_run,
                        "failedStages": failed_stages,
                        "warningStages": warning_stages,
                        "allowCount": len(all_allows),
                    },
                )
                print(f"\n[check-harness] Fail-Fast: '{stage}' で停止しました（全件確認は --all）。", file=sys.stderr)
                return 1
        elif warnings:
            warning_stages.append(stage)
            print(f"\n[WARN] stage: {stage} ({len(warnings)}件)")
            for w in warnings:
                print(f"  - {w['msg']}")
                if w.get("fix"):
                    print(f"    [FIX] {w['fix']}")
        elif res.get("skipped"):
            print(f"[SKIP] {stage}: {res['skipped']}")
        else:
            print(f"[PASS] {stage}")

    append_metric(
        root,
        config,
        {
            "tool": "check-harness",
            "ok": failed_count == 0,
            "totalSec": round(time.monotonic() - started, 2),
            "stages": stages_to_run,
            "failedStages": failed_stages,
            "warningStages": warning_stages,
            "allowCount": len(all_allows),
        },
    )

    if all_allows:
        print(f"\n[INFO] harness-allow 検出 ({len(all_allows)}件):")
        for item in all_allows:
            print(f"  - [{item['stage']}] {item['file']}:{item['line']} - {item['reason']}")

    if failed_count > 0:
        return 1
    if warning_stages:
        print(f"\n[check-harness] Checks completed with warnings ({', '.join(warning_stages)}).")
    else:
        print(f"\n[check-harness] All checks passed ({', '.join(stages_to_run)}).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
