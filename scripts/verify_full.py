#!/usr/bin/env python3
from __future__ import annotations

import os
import re
import subprocess
import sys
import time
from typing import Any

sys.dont_write_bytecode = True

from harness.config import load_config
from harness.models import StepResult
from harness.common import PLACEHOLDER_RE, append_metric, resolve_root, should_skip_step_for_env

CHECK_HARNESS_CMD_RE = re.compile(r"\bcheck_harness\.py\b")


def _fail(msg: str, fix: str | None = None) -> int:
    print(f"[verify:full] FAIL: {msg}", file=sys.stderr)
    if fix:
        print(f"  [FIX] {fix}", file=sys.stderr)
    return 1


def main() -> int:
    argv = sys.argv[1:]
    root = resolve_root(__file__, argv)
    dry_run = "--dry-run" in argv
    escalated_from_task = os.environ.get("HARNESS_ESCALATED_FROM_TASK") == "1"

    loaded = load_config(root)
    if not loaded["ok"]:
        for v in loaded["violations"]:
            print(f"[FAIL:config] {v['msg']}\n  [FIX] {v['fix']}", file=sys.stderr)
        return _fail("harness.config.json の設定検証に失敗しました", "上記の [FAIL:config] を解消してください")
    config = loaded["config"]

    steps = (config.get("verify") or {}).get("full")
    if not isinstance(steps, list) or not steps:
        return _fail("harness.config.json の verify.full が未設定です", "verify.full に検証ステップ配列を設定してください")

    started_all = time.monotonic()
    step_results: list[StepResult] = []
    skipped_steps: list[str] = []
    esc_flag = {"escalatedFromTask": True} if escalated_from_task else {}
    print(f"[verify:full] Start{' [dry-run]' if dry_run else ''}")

    for idx, raw_step in enumerate(steps):
        step = {"name": f"step-{idx + 1}", "cmd": raw_step} if isinstance(raw_step, str) else raw_step
        name = (step.get("name") if isinstance(step, dict) else None) or f"step-{idx + 1}"
        raw_cmd = step.get("cmd") if isinstance(step, dict) else None
        if raw_cmd is None or str(raw_cmd).strip() in ("", "該当なし"):
            print(f"[SKIP] {name}")
            continue
        cmd_text = str(raw_cmd).strip()
        if PLACEHOLDER_RE.search(cmd_text):
            return _fail(
                f"ステップ '{name}' に未置換のプレースホルダが残っています: {cmd_text}",
                "harness.config.json の verify.full を実コマンドへ置換してください（不要なステップは null）",
            )
        if isinstance(step, dict) and isinstance(step.get("probeCmd"), str) and PLACEHOLDER_RE.search(step["probeCmd"]):
            return _fail(
                f"ステップ '{name}' の probeCmd に未置換のプレースホルダが残っています: {step['probeCmd']}",
                "harness.config.json の verify.full の probeCmd を実コマンドへ置換してください（不要時は null または削除）",
            )
        skip_reason = should_skip_step_for_env(step, cmd_text, root)
        if skip_reason:
            skipped_steps.append(name)
            print(f"[SKIP] {name} ({skip_reason})")
            continue
        if dry_run:
            print(f"[DRY-RUN] [{name}] {cmd_text}")
            continue

        print(f"\n[RUN] [{name}] {cmd_text}", flush=True)
        started = time.monotonic()
        env = dict(os.environ)
        env.pop("HARNESS_ROOT", None)
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        if CHECK_HARNESS_CMD_RE.search(cmd_text):
            env["HARNESS_NO_TELEMETRY"] = "1"
        try:
            proc = subprocess.run(cmd_text, cwd=str(root), shell=True, env=env)
        except OSError as err:
            sec = round(time.monotonic() - started, 2)
            step_results.append({"name": name, "ok": False, "sec": sec})
            append_metric(
                root,
                config,
                {
                    "tool": "verify-full",
                    **esc_flag,
                    "ok": False,
                    "failedStep": name,
                    "exitCode": 1,
                    "totalSec": round(time.monotonic() - started_all, 2),
                    "steps": step_results,
                    **({"skippedSteps": skipped_steps} if skipped_steps else {}),
                },
                disabled=dry_run,
            )
            return _fail(f"ステップ '{name}' の起動に失敗しました: {err}")

        sec = round(time.monotonic() - started, 2)
        if proc.returncode != 0:
            step_results.append({"name": name, "ok": False, "sec": sec})
            append_metric(
                root,
                config,
                {
                    "tool": "verify-full",
                    **esc_flag,
                    "ok": False,
                    "failedStep": name,
                    "exitCode": proc.returncode,
                    "totalSec": round(time.monotonic() - started_all, 2),
                    "steps": step_results,
                    **({"skippedSteps": skipped_steps} if skipped_steps else {}),
                },
                disabled=dry_run,
            )
            return _fail(
                f"ステップ '{name}' が終了コード {proc.returncode} で失敗しました ({sec:.1f}s)",
                f"失敗したコマンドを個別確認してください: {cmd_text}",
            )
        step_results.append({"name": name, "ok": True, "sec": sec})
        print(f"[PASS] [{name}] ({sec:.1f}s)", flush=True)

    total_sec = round(time.monotonic() - started_all, 2)
    append_metric(
        root,
        config,
        {
            "tool": "verify-full",
            **esc_flag,
            "ok": True,
            "totalSec": total_sec,
            "steps": step_results,
            **({"skippedSteps": skipped_steps} if skipped_steps else {}),
        },
        disabled=dry_run,
    )
    print(f"\n[verify:full] All steps passed ({total_sec:.1f}s).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
