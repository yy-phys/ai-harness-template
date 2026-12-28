#!/usr/bin/env python3
from __future__ import annotations

import os
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

sys.dont_write_bytecode = True

from harness.config import load_config
from harness.models import StepResult
from harness.common import (
    PLACEHOLDER_RE,
    append_metric,
    get_configured_slice_dirs,
    is_configured,
    list_slices,
    normalize_rel_path,
    resolve_root,
    should_skip_step_for_env,
)
from harness.review_surface import classify_changes, collect_changed_files, print_review_surface

SLICE_NAME_RE = re.compile(r"^[a-zA-Z0-9._-]+$")
CHECK_HARNESS_CMD_RE = re.compile(r"\bcheck_harness\.py\b")


def _fail(msg: str, fix: str | None = None) -> int:
    print(f"[verify:task] FAIL: {msg}", file=sys.stderr)
    if fix:
        print(f"  [FIX] {fix}", file=sys.stderr)
    return 1


def _is_slice_e2e_exempt(sl: str, e2e_exempt: set[str], name_to_rels: dict[str, list[str]]) -> bool:
    if sl in e2e_exempt:
        return True
    rels = name_to_rels.get(sl)
    return bool(rels) and all(r in e2e_exempt for r in rels)


def _execute(root: Path, name: str, cmd: str, dry_run: bool, step_results: list[StepResult]) -> dict[str, Any]:
    if dry_run:
        print(f"[DRY-RUN] [{name}] {cmd}")
        return {"ok": True, "sec": 0.0}
    print(f"\n[RUN] [{name}] {cmd}", flush=True)
    started = time.monotonic()
    env = dict(os.environ)
    env.pop("HARNESS_ROOT", None)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    if CHECK_HARNESS_CMD_RE.search(cmd):
        env["HARNESS_NO_TELEMETRY"] = "1"
    try:
        proc = subprocess.run(cmd, cwd=str(root), shell=True, env=env)
    except OSError as err:
        sec = round(time.monotonic() - started, 2)
        step_results.append({"name": name, "ok": False, "sec": sec})
        return {"ok": False, "sec": sec, "exitCode": 1, "msg": f"ステップ '{name}' の起動に失敗しました: {err}"}
    sec = round(time.monotonic() - started, 2)
    if proc.returncode != 0:
        step_results.append({"name": name, "ok": False, "sec": sec})
        return {
            "ok": False,
            "sec": sec,
            "exitCode": proc.returncode,
            "msg": f"ステップ '{name}' が終了コード {proc.returncode} で失敗しました ({sec:.1f}s)",
            "fix": f"失敗したコマンドを個別確認してください: {cmd}",
        }
    step_results.append({"name": name, "ok": True, "sec": sec})
    print(f"[PASS] [{name}] ({sec:.1f}s)", flush=True)
    return {"ok": True, "sec": sec}


def _run_eval_bundle(
    root: Path,
    script_dir: Path,
    changed_files: list[str],
    config: dict[str, Any],
    base_ref: str | None,
    used_fallback: bool,
) -> int:
    print("\n[eval-bundle] git diff --stat:")
    diff_cmds = (
        [["diff", "--stat", f"{base_ref}...HEAD"]]
        if base_ref
        else (
            [["diff", "--stat", "HEAD~1..HEAD"]]
            if used_fallback
            else [["diff", "--stat"], ["diff", "--cached", "--stat"]]
        )
    )
    printed_diff = False
    for d_args in diff_cmds:
        proc = subprocess.run(
            ["git", "-c", "core.quotepath=false", *d_args],
            cwd=str(root),
            capture_output=True,
            text=True,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            print(proc.stdout.rstrip())
            printed_diff = True
    if not printed_diff:
        print("  (no tracked diff)")

    sdd = config.get("sdd") or {}
    spec_name = sdd.get("specFileName") or "SPEC.md"
    product_spec = (
        normalize_rel_path(sdd["productSpecPath"])
        if is_configured(sdd.get("productSpecPath"))
        else "docs/PRODUCT_SPEC.md"
    )
    _, slices = classify_changes(root, changed_files, config)
    slice_set = set(slices)
    spec_candidates: set[str] = set()
    for rel in (product_spec, "DESIGN.md"):
        if (root / rel).exists():
            spec_candidates.add(rel)
    for sl_info in list_slices(root, config):
        if sl_info["name"] in slice_set:
            spec_rel = f"{sl_info['relDir']}/{spec_name}"
            if (root / spec_rel).exists():
                spec_candidates.add(spec_rel)
    for f in changed_files:
        if (f == spec_name or f.endswith(f"/{spec_name}")) and (root / f).exists():
            spec_candidates.add(f)

    print("\n[eval-bundle] 関連仕様 (SPEC):")
    if spec_candidates:
        for sp in sorted(spec_candidates):
            print(f"  - {sp}")
    else:
        print("  (none)")

    print("\n[eval-bundle] check_harness --all:", flush=True)
    local_check = root / "scripts" / "check_harness.py"
    check_script = local_check if local_check.exists() else script_dir / "check_harness.py"
    chk_env = dict(os.environ)
    chk_env.pop("HARNESS_ROOT", None)
    chk_env["PYTHONDONTWRITEBYTECODE"] = "1"
    chk_env["HARNESS_NO_TELEMETRY"] = "1"
    proc = subprocess.run(
        [sys.executable, str(check_script), f"--root={root}", "--all"],
        cwd=str(root),
        env=chk_env,
    )
    print(f"\n[eval-bundle] check_harness exit={proc.returncode}")
    return 0


def main() -> int:
    argv = sys.argv[1:]
    script_dir = Path(__file__).resolve().parent
    root = resolve_root(__file__, argv)
    base_arg = next((a for a in argv if a.startswith("--base=")), None)
    base_ref = base_arg[len("--base=") :] if base_arg else None
    dry_run = "--dry-run" in argv
    github_summary = "--github-summary" in argv
    eval_bundle = "--eval-bundle" in argv
    review_only = "--review-surface" in argv or github_summary
    changed_mode = "--changed" in argv or review_only or eval_bundle
    positional = [a for a in argv if not a.startswith("--")]
    explicit_slice = positional[0] if positional else None

    if changed_mode and explicit_slice is not None:
        return _fail(
            "--changed とスライス名指定は同時に使用できません",
            "`python3 scripts/verify_task.py --changed` または `python3 scripts/verify_task.py <slice>` を選んでください",
        )
    if explicit_slice is not None and (not SLICE_NAME_RE.match(explicit_slice) or ".." in explicit_slice):
        return _fail(
            f'不正なスライス名です: "{explicit_slice}"',
            "英数字・ドット・ハイフン・アンダースコアのみで構成されたスライス名を指定してください",
        )

    loaded = load_config(root)
    if not loaded["ok"]:
        for v in loaded["violations"]:
            print(f"[FAIL:config] {v['msg']}\n  [FIX] {v['fix']}", file=sys.stderr)
        return _fail("harness.config.json の設定検証に失敗しました", "上記の [FAIL:config] を解消してください")
    config = loaded["config"]

    target_slices: list[str] = []
    if changed_mode:
        try:
            changed_files, modified_tracked, used_fallback = collect_changed_files(root, base_ref)
        except RuntimeError as err:
            return _fail(str(err))
        print_review_surface(root, changed_files, modified_tracked, config, base_ref, used_fallback, github_summary)
        if eval_bundle:
            return _run_eval_bundle(root, script_dir, changed_files, config, base_ref, used_fallback)
        if review_only:
            return 0
        full_reasons, slices = classify_changes(root, changed_files, config)
        if full_reasons:
            esc_started = time.monotonic()
            print("[verify:task] --changed: 全体検証対象の変更を検知したため verify:full へ昇格します:")
            for f in full_reasons:
                print(f"  - {f}")
            local_full = root / "scripts" / "verify_full.py"
            full_script = local_full if local_full.exists() else script_dir / "verify_full.py"
            full_args = [sys.executable, str(full_script), f"--root={root}", *(["--dry-run"] if dry_run else [])]
            esc_env = dict(os.environ)
            esc_env.pop("HARNESS_ROOT", None)
            esc_env["HARNESS_ESCALATED_FROM_TASK"] = "1"
            esc_env["PYTHONDONTWRITEBYTECODE"] = "1"
            proc = subprocess.run(full_args, cwd=str(root), env=esc_env)
            metric: dict[str, Any] = {
                "tool": "verify-task",
                "mode": "changed",
                "escalated": True,
                "escalatedTo": "verify-full",
                "fullReasons": full_reasons[:20],
                "slices": slices,
                "ok": proc.returncode == 0,
                "totalSec": round(time.monotonic() - esc_started, 2),
            }
            if proc.returncode != 0:
                metric["exitCode"] = proc.returncode
            append_metric(root, config, metric, disabled=dry_run)
            return proc.returncode
        target_slices = slices
        if target_slices:
            print(f"[verify:task] --changed: 変更スライスを検出 ({', '.join(target_slices)})")
        else:
            print("[verify:task] --changed: スライス変更なし（デフォルト検証を実行します）")
    elif explicit_slice is not None:
        slice_dirs = get_configured_slice_dirs(config)
        existing_roots = [root / d for d in slice_dirs if (root / d).exists()]
        if existing_roots and not any((sr / explicit_slice).is_dir() for sr in existing_roots):
            joined = ", ".join(slice_dirs)
            return _fail(
                f"スライス '{explicit_slice}' が {joined} 配下にディレクトリとして見つかりません",
                f"{joined} 配下に存在するスライスディレクトリ名を指定してください",
            )
        target_slices = [explicit_slice]

    steps = (config.get("verify") or {}).get("task")
    if not isinstance(steps, list) or not steps:
        return _fail("harness.config.json の verify.task が未設定です", "verify.task に検証ステップ配列を設定してください")
    e2e_exempt = set((config.get("sdd") or {}).get("e2eExemptSlices") or [])
    name_to_rels: dict[str, list[str]] = {}
    for sl_info in list_slices(root, config):
        name_to_rels.setdefault(sl_info["name"], []).append(sl_info["relDir"])
    run_mode = "changed" if changed_mode else ("slice" if explicit_slice is not None else "default")
    started_all = time.monotonic()
    step_results: list[StepResult] = []
    skipped_steps: list[str] = []

    header = f" (slice: {', '.join(target_slices)})" if target_slices else " (all/default)"
    print(f"[verify:task] Start{header}{' [dry-run]' if dry_run else ''}")

    for idx, raw_step in enumerate(steps):
        step = {"name": f"step-{idx + 1}", "cmd": raw_step} if isinstance(raw_step, str) else raw_step
        name = (step.get("name") if isinstance(step, dict) else None) or f"step-{idx + 1}"
        skip_exempt = isinstance(step, dict) and step.get("skipIfE2eExempt") is True
        has_no_slice = isinstance(step, dict) and "cmdWhenNoSlice" in step
        raw_cmd = step.get("cmd") if target_slices else (step.get("cmdWhenNoSlice") if has_no_slice else step.get("cmd"))

        if raw_cmd is None or str(raw_cmd).strip() in ("", "該当なし"):
            print(f"[SKIP] {name}")
            continue
        cmd_text = str(raw_cmd).strip()
        if PLACEHOLDER_RE.search(cmd_text):
            return _fail(
                f"ステップ '{name}' に未置換のプレースホルダが残っています: {cmd_text}",
                "harness.config.json の verify.task を実コマンドへ置換してください（不要なステップは null）",
            )
        if isinstance(step, dict) and isinstance(step.get("probeCmd"), str) and PLACEHOLDER_RE.search(step["probeCmd"]):
            return _fail(
                f"ステップ '{name}' の probeCmd に未置換のプレースホルダが残っています: {step['probeCmd']}",
                "harness.config.json の verify.task の probeCmd を実コマンドへ置換してください（不要時は null または削除）",
            )
        skip_reason = should_skip_step_for_env(step, cmd_text, root)
        if skip_reason:
            skipped_steps.append(name)
            print(f"[SKIP] {name} ({skip_reason})")
            continue
        if "{slice}" in cmd_text:
            if not target_slices:
                return _fail(
                    f"ステップ '{name}' はスライス指定が必要です: {cmd_text}",
                    "python3 scripts/verify_task.py <slice>（または --changed）を指定するか cmdWhenNoSlice を設定してください",
                )
            for sl in target_slices:
                label = f"{name}:{sl}" if len(target_slices) > 1 else name
                if skip_exempt and _is_slice_e2e_exempt(sl, e2e_exempt, name_to_rels):
                    print(f"[SKIP] {label} (sdd.e2eExemptSlices)")
                    continue
                outcome = _execute(root, label, cmd_text.replace("{slice}", sl), dry_run, step_results)
                if not outcome["ok"]:
                    append_metric(
                        root,
                        config,
                        {
                            "tool": "verify-task",
                            "mode": run_mode,
                            "escalated": False,
                            "slices": target_slices,
                            "ok": False,
                            "failedStep": label,
                            "exitCode": outcome["exitCode"],
                            "totalSec": round(time.monotonic() - started_all, 2),
                            "steps": step_results,
                            **({"skippedSteps": skipped_steps} if skipped_steps else {}),
                        },
                        disabled=dry_run,
                    )
                    return _fail(outcome["msg"], outcome.get("fix"))
        else:
            if skip_exempt and target_slices and all(_is_slice_e2e_exempt(sl, e2e_exempt, name_to_rels) for sl in target_slices):
                print(f"[SKIP] {name} (sdd.e2eExemptSlices)")
                continue
            outcome = _execute(root, name, cmd_text, dry_run, step_results)
            if not outcome["ok"]:
                append_metric(
                    root,
                    config,
                    {
                        "tool": "verify-task",
                        "mode": run_mode,
                        "escalated": False,
                        "slices": target_slices,
                        "ok": False,
                        "failedStep": name,
                        "exitCode": outcome["exitCode"],
                        "totalSec": round(time.monotonic() - started_all, 2),
                        "steps": step_results,
                        **({"skippedSteps": skipped_steps} if skipped_steps else {}),
                    },
                    disabled=dry_run,
                )
                return _fail(outcome["msg"], outcome.get("fix"))

    total_sec = round(time.monotonic() - started_all, 2)
    append_metric(
        root,
        config,
        {
            "tool": "verify-task",
            "mode": run_mode,
            "escalated": False,
            "slices": target_slices,
            "ok": True,
            "totalSec": total_sec,
            "steps": step_results,
            **({"skippedSteps": skipped_steps} if skipped_steps else {}),
        },
        disabled=dry_run,
    )
    print(f"\n[verify:task] All steps passed ({total_sec:.1f}s).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
