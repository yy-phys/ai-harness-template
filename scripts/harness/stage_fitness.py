from __future__ import annotations

import re
import subprocess
from pathlib import Path
from typing import Any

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
    list_slices,
    list_subdirs,
    normalize_rel_path,
    read_telemetry,
)
from .fitness_telemetry import check_telemetry_fitness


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


def check_fitness(root: Path, config: dict[str, Any]) -> dict[str, Any]:
    raw_f = config.get("fitness")
    if raw_f is False or (isinstance(raw_f, dict) and raw_f.get("enabled") is False):
        return {"violations": [], "warnings": [], "infos": [], "skipped": "fitness 無効のためスキップ"}

    opts = raw_f if isinstance(raw_f, dict) else {}
    fail_on_warn = opts.get("failOnWarn") is True
    max_slices = _num_opt(opts, "maxSlices", 10)
    max_files_per_slice = _num_opt(opts, "maxFilesPerSlice", 20)
    max_file_lines = _num_opt(opts, "maxFileLines", 400)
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
                "fix": ".agents/skills/architecture-evolution/SKILL.md を参照し、テストDB分離・並列化・trace.enabled: true の導入を検討してください",
            }
        )

    all_slice_files: set[Path] = set()
    prod_slice_files: set[Path] = set()
    all_shared_files: set[Path] = set()
    prod_shared_files: set[Path] = set()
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
        all_slice_files.update(p.resolve() for p in files)
        prod_slice_files.update(p.resolve() for p in prod_files)

    b = config.get("boundary") or {}
    for dir_rel in (b.get("sharedDir"), b.get("sharedDomainDir"), b.get("sharedUiDir")):
        if is_configured(dir_rel):
            for p in collect_files(root / normalize_rel_path(dir_rel)):
                rp = p.resolve()
                all_shared_files.add(rp)
                if not is_test_file(p.name):
                    prod_shared_files.add(rp)

    extra_dirs = opts.get("extraDirs") if isinstance(opts.get("extraDirs"), list) else []
    for dir_rel in [b.get("appDir"), *extra_dirs]:
        if is_configured(dir_rel):
            extra_line_files.update(p.resolve() for p in collect_files(root / normalize_rel_path(dir_rel)))
    for item in collect_slice_pattern_files(root, config):
        extra_line_files.add(item["absPath"])

    large_files: list[tuple[str, int]] = []
    for abs_path in all_slice_files | all_shared_files | extra_line_files:
        if NON_SOURCE_EXT_RE.search(abs_path.name):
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
                "fix": "責務単位でファイルを分割し、変更範囲と認知負荷を抑えてください",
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

    tel_findings, tel_infos = check_telemetry_fitness(
        telemetry["entries"],
        {
            "maxVerifyTaskSec": max_verify_task_sec,
            "maxVerifyFullSec": max_verify_full_sec,
            "maxFullEscalationRate": max_full_esc_rate,
            "maxDirectFullRate": max_direct_full_rate,
            "minTelemetryRuns": min_tel_runs,
            "repeatedFailureThreshold": rep_fail_threshold,
            "failureRecoveryPasses": recovery_passes,
        },
    )
    findings.extend(tel_findings)
    infos.extend(tel_infos)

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
