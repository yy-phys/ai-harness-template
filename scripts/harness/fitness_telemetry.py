from __future__ import annotations

from typing import Any

from .common import is_harness_meta_path, median


def _is_harness_only_escalation(entry: dict[str, Any]) -> bool:
    if entry.get("escalated") is not True:
        return False
    reasons = entry.get("fullReasons")
    if not isinstance(reasons, list) or not reasons:
        return False
    return all(isinstance(r, str) and is_harness_meta_path(r) for r in reasons)


def _check_verify_latency(
    entries: list[dict[str, Any]],
    tool: str,
    label: str,
    threshold: float,
    min_runs: int,
    fix_msg: str,
) -> dict[str, str] | None:
    recent = [
        e
        for e in entries
        if e.get("tool") == tool
        and (tool != "verify-task" or e.get("escalated") is not True)
        and isinstance(e.get("totalSec"), (int, float))
        and not isinstance(e.get("totalSec"), bool)
    ][-10:]
    if len(recent) < min_runs:
        return None
    secs = [float(e["totalSec"]) for e in recent]
    med = median(secs)
    latest = secs[-1]
    if med > threshold or latest > threshold:
        return {
            "msg": f"{label} が遅延しています (中央値 {med:.1f}s / 最新 {latest:.1f}s > {threshold:g}s)",
            "fix": fix_msg,
        }
    return None


def _check_repeated_failures(
    entries: list[dict[str, Any]],
    threshold: int,
    recovery_passes: int,
) -> tuple[list[dict[str, str]], list[str]]:
    active: dict[str, int] = {}
    recovering: list[tuple[str, int]] = []

    def classify(key: str, count: int, passes_after: int) -> None:
        if passes_after >= recovery_passes:
            return
        if passes_after > 0:
            recovering.append((key, passes_after))
        else:
            active[key] = count

    for tool_name, predicate in (
        ("verify-task", lambda e: e.get("tool") == "verify-task" and e.get("escalated") is not True),
        ("verify-full", lambda e: e.get("tool") == "verify-full"),
    ):
        window = [e for e in entries if predicate(e)][-20:]
        stats: dict[str, list[int]] = {}
        for i, e in enumerate(window):
            step = e.get("failedStep")
            if isinstance(step, str) and step:
                cur = stats.get(step, [0, -1])
                stats[step] = [cur[0] + 1, i]
        for step, (count, last_fail) in stats.items():
            if count < threshold:
                continue
            passes_after = 0
            for e in window[last_fail + 1 :]:
                steps = e.get("steps")
                step_ok = isinstance(steps, list) and any(
                    isinstance(s, dict) and s.get("name") == step and s.get("ok") is True for s in steps
                )
                if e.get("ok") is True or step_ok:
                    passes_after += 1
            classify(f"{tool_name}:{step}", count, passes_after)

    h_window = [e for e in entries if e.get("tool") == "check-harness"][-20:]
    h_stats: dict[str, list[int]] = {}
    for i, e in enumerate(h_window):
        failed_stages = e.get("failedStages")
        if not isinstance(failed_stages, list):
            continue
        for stage_name in failed_stages:
            if isinstance(stage_name, str) and stage_name:
                cur = h_stats.get(stage_name, [0, -1])
                h_stats[stage_name] = [cur[0] + 1, i]
    for stage_name, (count, last_fail) in h_stats.items():
        if count < threshold:
            continue
        passes_after = 0
        for e in h_window[last_fail + 1 :]:
            stages = e.get("stages")
            failed = e.get("failedStages")
            ran_stage = not isinstance(stages, list) or stage_name in stages
            failed_stage = isinstance(failed, list) and stage_name in failed
            if ran_stage and not failed_stage:
                passes_after += 1
        classify(f"check-harness:{stage_name}", count, passes_after)

    findings: list[dict[str, str]] = []
    infos: list[str] = []
    if active:
        top = sorted(active.items(), key=lambda kv: kv[1], reverse=True)[:3]
        summary = ", ".join(f"{k}({c}回)" for k, c in top)
        findings.append(
            {
                "msg": f"直近の実行で同一の失敗が繰り返されています: {summary}",
                "fix": ".agents/skills/harness-evolution/SKILL.md に従い、原因解消または Linter / scripts/project-checks/* への機械化昇格を行ってください",
            }
        )
    if recovering:
        summary = ", ".join(f"{k}({p}/{recovery_passes})" for k, p in recovering[:3])
        infos.append(f"回復確認中 (直近PASS済み・再実行不要): {summary}")
    return findings, infos


def check_telemetry_fitness(
    entries: list[dict[str, Any]], thresholds: dict[str, Any]
) -> tuple[list[dict[str, str]], list[str]]:
    findings: list[dict[str, str]] = []
    infos: list[str] = []
    if not entries:
        return findings, infos

    min_tel_runs: int = thresholds["minTelemetryRuns"]
    lat_task = _check_verify_latency(
        entries,
        "verify-task",
        "verify:task",
        thresholds["maxVerifyTaskSec"],
        min_tel_runs,
        ".agents/skills/architecture-evolution/SKILL.md を参照し、ビルド分離・テストDB分離・並列化を検討してください",
    )
    if lat_task:
        findings.append(lat_task)
    lat_full = _check_verify_latency(
        entries,
        "verify-full",
        "verify:full",
        thresholds["maxVerifyFullSec"],
        min_tel_runs,
        ".agents/skills/architecture-evolution/SKILL.md を参照し、並列化や CI シャーディングを検討してください",
    )
    if lat_full:
        findings.append(lat_full)

    recent_changed = [
        e
        for e in entries
        if e.get("tool") == "verify-task" and e.get("mode") == "changed" and not _is_harness_only_escalation(e)
    ][-10:]
    if len(recent_changed) >= min_tel_runs:
        escalated = [e for e in recent_changed if e.get("escalated") is True]
        rate = len(escalated) / len(recent_changed)
        max_full_esc_rate: float = thresholds["maxFullEscalationRate"]
        if rate >= max_full_esc_rate:
            counts: dict[str, int] = {}
            for run in escalated:
                reasons = run.get("fullReasons")
                if isinstance(reasons, list):
                    for r in reasons:
                        if isinstance(r, str):
                            counts[r] = counts.get(r, 0) + 1
            top_r = ", ".join(f"{p}({c})" for p, c in sorted(counts.items(), key=lambda kv: kv[1], reverse=True)[:3])
            detail = f", 上位: {top_r}" if top_r else ""
            findings.append(
                {
                    "msg": f"verify:full 昇格率が閾値を超えています ({rate * 100:.0f}% >= {max_full_esc_rate * 100:.0f}%{detail})",
                    "fix": "ナビ・ルート定義のレジストリ化や共有領域のサブ分割で日常変更をスライス内へ閉じてください",
                }
            )

    recent_verify = [
        e
        for e in entries
        if e.get("tool") == "verify-task" or (e.get("tool") == "verify-full" and e.get("escalatedFromTask") is not True)
    ][-10:]
    if len(recent_verify) >= min_tel_runs:
        direct_full = sum(1 for e in recent_verify if e.get("tool") == "verify-full")
        direct_rate = direct_full / len(recent_verify)
        max_direct_full_rate: float = thresholds["maxDirectFullRate"]
        if direct_rate > max_direct_full_rate:
            findings.append(
                {
                    "msg": f"verify:full の直接実行比率が高くなっています ({direct_rate * 100:.0f}% > {max_direct_full_rate * 100:.0f}%, direct={direct_full}/{len(recent_verify)})",
                    "fix": "日常タスクの検証は verify:task --changed を経由してください（共有領域・設定変更時は自動で verify:full へ昇格し、昇格率テレメトリも蓄積されます）",
                }
            )

    rep_findings, rep_infos = _check_repeated_failures(
        entries, thresholds["repeatedFailureThreshold"], thresholds["failureRecoveryPasses"]
    )
    findings.extend(rep_findings)
    infos.extend(rep_infos)
    return findings, infos
