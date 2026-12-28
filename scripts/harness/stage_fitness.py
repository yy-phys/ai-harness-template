from __future__ import annotations

import re
import subprocess
from pathlib import Path
from typing import Any

from .models import StageResult, Violation
from .common import (
    DEFAULT_E2E_TEST_REGEX,
    DEFAULT_UNIT_TEST_REGEX,
    MAX_FITNESS_FILE_BYTES,
    NON_SOURCE_EXT_RE,
    collect_files,
    collect_slice_pattern_files,
    compile_slice_path_patterns,
    count_lines,
    get_configured_slice_dirs,
    is_configured,
    is_harness_meta_path,
    list_slices,
    list_subdirs,
    median,
    normalize_rel_path,
    read_telemetry,
)


def _num_opt(opts: dict[str, Any], key: str, default: float, min_val: float = 0.0) -> float:
    v = opts.get(key)
    if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0 and v >= min_val:
        return float(v)
    return default


def _unit_opt(opts: dict[str, Any], key: str, default: float) -> float:
    v = opts.get(key)
    if isinstance(v, (int, float)) and not isinstance(v, bool) and 0 < v <= 1:
        return float(v)
    return default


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


def _check_skipped_local_steps(entries: list[dict[str, Any]]) -> dict[str, str] | None:
    recent = [
        e
        for e in entries
        if e.get("tool") in ("verify-task", "verify-full")
        and e.get("escalated") is not True
    ][-5:]
    if not recent:
        return None
    counts: dict[str, int] = {}
    for e in recent:
        skipped = e.get("skippedSteps")
        if not isinstance(skipped, list):
            continue
        for step in skipped:
            if isinstance(step, str) and step and step != "security":
                counts[step] = counts.get(step, 0) + 1
    repeated = {name: c for name, c in counts.items() if c >= 2}
    if not repeated:
        return None
    detail = ", ".join(f"{name}({c}回)" for name, c in sorted(repeated.items(), key=lambda kv: kv[1], reverse=True)[:3])
    return {
        "msg": f"直近のローカル検証で security 以外のステップが反復スキップされています: {detail}",
        "fix": "optionalInLocal / ciOnly は外部依存の監査（security 等）に限定し、静的型検査・Linter はローカル環境へ導入して必須実行してください",
    }


def check_fitness(root: Path, config: dict[str, Any]) -> StageResult:
    raw_f = config.get("fitness")
    if raw_f is False or (isinstance(raw_f, dict) and raw_f.get("enabled") is False):
        return {"violations": [], "warnings": [], "infos": [], "skipped": "fitness 無効のためスキップ"}

    opts = raw_f if isinstance(raw_f, dict) else {}
    fail_on_warn = opts.get("failOnWarn") is True
    max_slices = _num_opt(opts, "maxSlices", 10)
    max_files_per_slice = _num_opt(opts, "maxFilesPerSlice", 20)
    max_file_lines = _num_opt(opts, "maxFileLines", 800)
    max_shared_ratio = _unit_opt(opts, "maxSharedRatio", 0.45)
    max_verify_task_sec = _num_opt(opts, "maxVerifyTaskSec", 60)
    max_verify_full_sec = _num_opt(opts, "maxVerifyFullSec", 180)
    max_full_esc_rate = _unit_opt(opts, "maxFullEscalationRate", 0.6)
    max_direct_full_rate = _unit_opt(opts, "maxDirectFullRate", 0.8)
    min_tel_runs = int(_num_opt(opts, "minTelemetryRuns", 5, 1))
    rep_fail_threshold = int(_num_opt(opts, "repeatedFailureThreshold", 3, 2))
    recovery_passes = int(_num_opt(opts, "failureRecoveryPasses", 2, 1))
    max_cochange = int(_num_opt(opts, "maxCoChangeSlices", 3, 2))
    max_mutable_lines = _num_opt(opts, "maxMutableLines", 35)
    max_skills = _num_opt(opts, "maxSkills", 10)

    slices = list_slices(root, config)
    telemetry = read_telemetry(root, config)
    mutable_path = root / ".ai-rules" / "20-project-mutable.md"
    mutable_exists = mutable_path.exists()
    skills_dir = root / ".agents" / "skills"
    skill_count = sum(1 for name in list_subdirs(skills_dir) if (skills_dir / name / "SKILL.md").exists())

    if not slices and not telemetry["exists"] and not mutable_exists and skill_count == 0:
        return {
            "violations": [],
            "warnings": [],
            "infos": [],
            "skipped": "計測対象のスライスおよびテレメトリが未作成のためスキップ",
        }

    findings: list[dict[str, str]] = []
    infos: list[str] = []
    sdd = config.get("sdd") or {}
    spec_name = sdd.get("specFileName") or "SPEC.md"
    unit_re = re.compile(sdd.get("unitTestRegex") or DEFAULT_UNIT_TEST_REGEX)
    e2e_re = re.compile(sdd.get("e2eTestRegex") or DEFAULT_E2E_TEST_REGEX)
    is_test_file = lambda name: bool(unit_re.search(name) or e2e_re.search(name))
    root_res = root.resolve()

    if len(slices) > max_slices:
        findings.append(
            {
                "msg": f"スライス数が閾値を超えています ({len(slices)} > {max_slices:g})",
                "fix": ".agents/skills/architecture-evolution/SKILL.md を参照し、テストDB分離・差分実行の整理・trace.enabled: true の導入を検討してください",
            }
        )

    prod_slice_files: set[Path] = set()
    prod_shared_files: set[Path] = set()
    prod_shared_ui_files: set[Path] = set()
    extra_line_files: set[Path] = set()
    for sl in slices:
        files = [p for p in collect_files(sl["absDir"]) if p.name != spec_name]
        prod_files = [p for p in files if not is_test_file(p.name)]
        if len(prod_files) > max_files_per_slice:
            findings.append(
                {
                    "msg": f"{sl['relDir']} のファイル数が閾値を超えています ({len(prod_files)} > {max_files_per_slice:g})",
                    "fix": ".agents/skills/architecture-evolution/SKILL.md に従い、責務単位でスライス分割を検討してください",
                }
            )
        prod_slice_files.update(p.resolve() for p in prod_files)

    b = config.get("boundary") or {}
    if is_configured(b.get("sharedUiDir")):
        for p in collect_files(root / normalize_rel_path(b["sharedUiDir"])):
            if not is_test_file(p.name):
                prod_shared_ui_files.add(p.resolve())
    for dir_rel in (b.get("sharedDir"), b.get("sharedDomainDir")):
        if is_configured(dir_rel):
            for p in collect_files(root / normalize_rel_path(dir_rel)):
                rp = p.resolve()
                if not is_test_file(p.name) and rp not in prod_shared_ui_files:
                    prod_shared_files.add(rp)

    extra_dirs = opts.get("extraDirs") if isinstance(opts.get("extraDirs"), list) else []
    for dir_rel in [b.get("appDir"), *extra_dirs]:
        if is_configured(dir_rel):
            extra_line_files.update(p.resolve() for p in collect_files(root / normalize_rel_path(dir_rel)))
    for item in collect_slice_pattern_files(root, config):
        extra_line_files.add(item["absPath"])

    large_files: list[tuple[str, int]] = []
    for abs_path in prod_slice_files | prod_shared_files | prod_shared_ui_files | extra_line_files:
        if NON_SOURCE_EXT_RE.search(abs_path.name) or is_test_file(abs_path.name):
            continue
        try:
            if abs_path.stat().st_size > MAX_FITNESS_FILE_BYTES:
                continue
            lines = count_lines(abs_path.read_text(encoding="utf-8"))
            if lines > max_file_lines:
                large_files.append((abs_path.relative_to(root_res).as_posix(), lines))
        except (OSError, UnicodeDecodeError):
            continue

    if large_files:
        large_files.sort(key=lambda item: item[1], reverse=True)
        top = ", ".join(f"{rel} ({ln}行)" for rel, ln in large_files[:5])
        rest = f" 他{len(large_files) - 5}件" if len(large_files) > 5 else ""
        findings.append(
            {
                "msg": f"単一ファイル行数が閾値 ({max_file_lines:g}行) を超えています: {top}{rest}",
                "fix": "責務が混在している場合は高凝集な単位へ分割してください（意図的にまとめる場合は harness.config.json の fitness.maxFileLines で調整可）",
            }
        )

    total_tracked = len(prod_shared_files) + len(prod_slice_files)
    if len(slices) >= 3 and total_tracked >= 10:
        ratio = len(prod_shared_files) / total_tracked
        if ratio > max_shared_ratio:
            findings.append(
                {
                    "msg": f"共有領域のファイル比率が高くなっています ({ratio * 100:.1f}% > {max_shared_ratio * 100:.1f}%, shared={len(prod_shared_files)} / total={total_tracked})",
                    "fix": ".agents/skills/architecture-evolution/SKILL.md を参照し、sharedDomainDir のドメイン別サブ分割やスライス内への戻し入れを検討してください",
                }
            )

    entries: list[dict[str, Any]] = telemetry["entries"]
    if entries:
        lat_task = _check_verify_latency(
            entries,
            "verify-task",
            "verify:task",
            max_verify_task_sec,
            min_tel_runs,
            ".agents/skills/architecture-evolution/SKILL.md を参照し、ビルド分離・テストDB分離・差分テスト高速化・キャッシュ活用（環境余裕時のみ並列化）を検討してください",
        )
        if lat_task:
            findings.append(lat_task)
        lat_full = _check_verify_latency(
            entries,
            "verify-full",
            "verify:full",
            max_verify_full_sec,
            min_tel_runs,
            ".agents/skills/architecture-evolution/SKILL.md を参照し、ビルド分離・キャッシュ活用・CI シャーディング（環境余裕時のみ並列化）を検討してください",
        )
        if lat_full:
            findings.append(lat_full)

        recent_changed = [
            e
            for e in entries
            if e.get("tool") == "verify-task"
            and e.get("mode") == "changed"
            and e.get("ok") is True
            and not _is_harness_only_escalation(e)
        ][-10:]
        if len(recent_changed) >= min_tel_runs:
            escalated = [e for e in recent_changed if e.get("escalated") is True]
            rate = len(escalated) / len(recent_changed)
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
                        "fix": "規約自動発見の採用や共有領域のサブ分割で日常変更をスライス内へ閉じてください",
                    }
                )

        recent_verify = [
            e
            for e in entries
            if e.get("ok") is True
            and (e.get("tool") == "verify-task" or (e.get("tool") == "verify-full" and e.get("escalatedFromTask") is not True))
        ][-10:]
        if len(recent_verify) >= min_tel_runs:
            direct_full = sum(1 for e in recent_verify if e.get("tool") == "verify-full")
            direct_rate = direct_full / len(recent_verify)
            if direct_rate > max_direct_full_rate:
                findings.append(
                    {
                        "msg": f"verify:full の直接実行比率が高くなっています ({direct_rate * 100:.0f}% > {max_direct_full_rate * 100:.0f}%, direct={direct_full}/{len(recent_verify)})",
                        "fix": "日常タスクの検証は verify:task --changed を経由してください（共有領域・設定変更時は自動で verify:full へ昇格し、昇格率テレメトリも蓄積されます）",
                    }
                )

        rep_findings, rep_infos = _check_repeated_failures(entries, rep_fail_threshold, recovery_passes)
        findings.extend(rep_findings)
        infos.extend(rep_infos)
        skip_finding = _check_skipped_local_steps(entries)
        if skip_finding:
            findings.append(skip_finding)

    # 6. Git co-change hotspots
    slice_prefixes = [f"{d}/" for d in get_configured_slice_dirs(config)]
    compiled_patterns = compile_slice_path_patterns(config)
    if (slice_prefixes or compiled_patterns) and len(slices) >= max_cochange and (root / ".git").exists():
        proc = subprocess.run(
            ["git", "-c", "core.quotepath=false", "log", "--name-only", "--pretty=format:---", "-n", "20"],
            cwd=str(root),
            capture_output=True,
            text=True,
        )
        if proc.returncode == 0 and proc.stdout:
            valid_rel_dirs = {sl["relDir"] for sl in slices}
            name_to_rels: dict[str, list[str]] = {}
            for sl in slices:
                name_to_rels.setdefault(sl["name"], []).append(sl["relDir"])
            hotspots = 0
            for block in re.split(r"^---$", proc.stdout, flags=re.MULTILINE):
                touched: set[str] = set()
                for raw_line in block.splitlines():
                    f_rel = raw_line.strip().replace("\\", "/")
                    if not f_rel:
                        continue
                    matched = False
                    for prefix in slice_prefixes:
                        if not f_rel.startswith(prefix):
                            continue
                        seg = f_rel[len(prefix) :].split("/")[0]
                        rel_dir = f"{prefix}{seg}" if seg else ""
                        if rel_dir in valid_rel_dirs:
                            touched.add(rel_dir)
                        matched = True
                        break
                    if not matched:
                        for pat in compiled_patterns:
                            m = pat["regex"].match(f_rel)
                            if m and m.group(1):
                                rel_dirs = name_to_rels.get(m.group(1), [])
                                if len(rel_dirs) == 1:
                                    touched.add(rel_dirs[0])
                                elif len(rel_dirs) > 1:
                                    touched.add(m.group(1))
                                break
                if len(touched) >= max_cochange:
                    hotspots += 1
            if hotspots >= 3:
                findings.append(
                    {
                        "msg": f"直近20コミット中 {hotspots} 件で {max_cochange} スライス以上の同時変更（ホットスポット）を検知しました",
                        "fix": ".agents/skills/architecture-evolution/SKILL.md を参照し、オーケストレーションスライス・非同期イベント分離・境界再設計を検討してください",
                    }
                )

    # 7. Pruning sensors
    if mutable_exists:
        raw_mutable = mutable_path.read_text(encoding="utf-8").replace("\r\n", "\n")
        cleaned = re.sub(r"\n{3,}", "\n\n", re.sub(r"<!--[\s\S]*?-->", "", raw_mutable)).strip()
        m_lines = len(cleaned.split("\n")) if cleaned else 0
        if m_lines > max_mutable_lines:
            findings.append(
                {
                    "msg": f".ai-rules/20-project-mutable.md が警告閾値を超えています ({m_lines}行 > {max_mutable_lines:g}行 / 上限50行)",
                    "fix": ".agents/skills/harness-evolution/SKILL.md に従い、再発項目を Linter / scripts/project-checks/* へ機械化昇格し、不要メモを剪定してください",
                }
            )
    if skill_count > max_skills:
        findings.append(
            {
                "msg": f".agents/skills/ のスキル総数が閾値を超えています ({skill_count}個 > {max_skills:g}個)",
                "fix": ".agents/skills/harness-evolution/SKILL.md に従い、完了済み Temporary Skill の削除や Project Skill の統合を行ってください",
            }
        )

    if fail_on_warn:
        return {"violations": findings, "warnings": [], "infos": infos}
    return {"violations": [], "warnings": findings, "infos": infos}
