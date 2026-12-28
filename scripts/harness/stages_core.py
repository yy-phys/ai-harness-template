from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

from .models import StageResult, Violation
from .common import (
    DEFAULT_E2E_TEST_REGEX,
    DEFAULT_UNIT_TEST_REGEX,
    collect_files,
    count_lines,
    get_configured_slice_dirs,
    is_configured,
    list_slices,
    normalize_rel_path,
)


def check_rules(root: Path, script_dir: Path) -> StageResult:
    local_sync = root / "scripts" / "sync_ai_rules.py"
    sync_script = local_sync if local_sync.exists() else script_dir / "sync_ai_rules.py"
    env = dict(os.environ)
    env["HARNESS_ROOT"] = str(root)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    proc = subprocess.run(
        [sys.executable, str(sync_script), "--check"],
        capture_output=True,
        text=True,
        env=env,
        cwd=str(root),
    )
    if proc.returncode == 0:
        return {"violations": []}
    stderr = proc.stderr.strip()
    return {
        "violations": [
            {
                "msg": stderr or "sync_ai_rules.py --check が失敗しました",
                "fix": "未初期化マーカーやプレースホルダを解消し `python3 scripts/sync_ai_rules.py` を実行してください",
            }
        ]
    }


def collect_slice_tests(root: Path, slice_abs: Path, slice_name: str, sdd: dict[str, Any]) -> dict[str, list[Path]]:
    unit_re = re.compile(sdd.get("unitTestRegex") or DEFAULT_UNIT_TEST_REGEX)
    e2e_re = re.compile(sdd.get("e2eTestRegex") or DEFAULT_E2E_TEST_REGEX)

    unit_dirs = [slice_abs]
    if is_configured(sdd.get("unitTestDir")):
        unit_dirs.append(root / normalize_rel_path(sdd["unitTestDir"]) / slice_name)
    e2e_dirs = [slice_abs]
    if is_configured(sdd.get("e2eTestDir")):
        e2e_dirs.append(root / normalize_rel_path(sdd["e2eTestDir"]) / slice_name)

    unit_seen: set[Path] = set()
    unit_files: list[Path] = []
    for d in unit_dirs:
        for f in collect_files(d):
            if unit_re.search(f.name) and not e2e_re.search(f.name):
                rf = f.resolve()
                if rf not in unit_seen:
                    unit_seen.add(rf)
                    unit_files.append(f)

    e2e_seen: set[Path] = set()
    e2e_files: list[Path] = []
    for d in e2e_dirs:
        for f in collect_files(d):
            if e2e_re.search(f.name):
                rf = f.resolve()
                if rf not in e2e_seen:
                    e2e_seen.add(rf)
                    e2e_files.append(f)

    all_seen: set[Path] = set()
    all_files: list[Path] = []
    for f in [*unit_files, *e2e_files]:
        rf = f.resolve()
        if rf not in all_seen:
            all_seen.add(rf)
            all_files.append(f)
    return {"unitFiles": unit_files, "e2eFiles": e2e_files, "allTestFiles": all_files}


def check_sdd(root: Path, config: dict[str, Any]) -> StageResult:
    slice_dirs = get_configured_slice_dirs(config)
    if not slice_dirs:
        return {"violations": [], "skipped": "boundary.sliceDir / boundary.sliceDirs 未設定のためスキップ"}
    existing_dirs = [d for d in slice_dirs if (root / d).exists()]
    if not existing_dirs:
        return {"violations": [], "skipped": f"{', '.join(slice_dirs)} 未作成のためスキップ"}

    sdd = config.get("sdd") or {}
    spec_name = sdd.get("specFileName") or "SPEC.md"
    max_lines = sdd.get("maxSpecLines") if isinstance(sdd.get("maxSpecLines"), (int, float)) else 50
    e2e_exempt = set(sdd.get("e2eExemptSlices") if isinstance(sdd.get("e2eExemptSlices"), list) else [])
    product_spec_rel = sdd.get("productSpecPath") if "productSpecPath" in sdd else "docs/PRODUCT_SPEC.md"
    check_product_spec = is_configured(product_spec_rel)
    product_spec_path = root / product_spec_rel if check_product_spec else None

    violations: list[dict[str, str]] = []
    if check_product_spec and product_spec_path is not None:
        if not product_spec_path.exists():
            violations.append(
                {
                    "msg": f"{product_spec_rel} が存在しません",
                    "fix": f"プロダクト全体仕様 ({product_spec_rel}) を作成し、目的・主要データ不変条件・横断業務ルールを記載してください",
                }
            )
        elif not product_spec_path.read_text(encoding="utf-8").strip():
            violations.append(
                {
                    "msg": f"{product_spec_rel} が空です",
                    "fix": f"{product_spec_rel} にプロダクト概要と横断的な業務ルール・不変条件を記載してください",
                }
            )

    slices = list_slices(root, config)
    if not slices and not violations:
        return {"violations": [], "skipped": f"{', '.join(existing_dirs)} 配下にスライス未作成のためスキップ"}

    unit_hint = f"{normalize_rel_path(sdd['unitTestDir'])}/<slice>" if is_configured(sdd.get("unitTestDir")) else None
    e2e_hint = f"{normalize_rel_path(sdd['e2eTestDir'])}/<slice>" if is_configured(sdd.get("e2eTestDir")) else None

    for sl in slices:
        slice_name = sl["name"]
        dir_abs: Path = sl["absDir"]
        rel_dir = sl["relDir"]
        spec_path = dir_abs / spec_name
        if not spec_path.exists():
            violations.append(
                {
                    "msg": f"{rel_dir}/{spec_name} が存在しません",
                    "fix": f"目的・公開境界/契約・観測可能な受け入れ基準（AC-01...）・主要異常系を {int(max_lines)} 行以内で {rel_dir}/{spec_name} に作成してください",
                }
            )
        else:
            lines = count_lines(spec_path.read_text(encoding="utf-8"))
            if lines > max_lines:
                violations.append(
                    {
                        "msg": f"{rel_dir}/{spec_name} が上限 {int(max_lines)} 行を超えています ({lines} 行)",
                        "fix": f"各スライスの仕様書（{spec_name}）を20〜30行程度へ簡潔に整理するか、責務過多ならスライス分割を検討してください",
                    }
                )

        tests = collect_slice_tests(root, dir_abs, slice_name, sdd)
        if sdd.get("requireUnitTest") is not False and not tests["unitFiles"]:
            hint = f"{rel_dir} または {unit_hint.replace('<slice>', slice_name)}" if unit_hint else rel_dir
            violations.append(
                {
                    "msg": f"{rel_dir} に単体/結合テストがありません",
                    "fix": f"{rel_dir}/{spec_name} の受け入れ基準に基づき {hint} へ単体/結合テストを追加してください",
                }
            )
        is_exempt = slice_name in e2e_exempt or rel_dir in e2e_exempt
        if sdd.get("requireE2eTest") is not False and not is_exempt and not tests["e2eFiles"]:
            hint = f"{rel_dir} または {e2e_hint.replace('<slice>', slice_name)}" if e2e_hint else rel_dir
            violations.append(
                {
                    "msg": f"{rel_dir} に外部境界E2Eテストがありません",
                    "fix": f"{rel_dir}/{spec_name} の主要導線・異常系を検証する E2E テストを {hint} へ追加してください（純粋ドメイン/内部専用スライスのみ harness.config.json の sdd.e2eExemptSlices へ明示登録可）",
                }
            )
    return {"violations": violations}


def check_trace(root: Path, config: dict[str, Any]) -> StageResult:
    tr = config.get("trace")
    enabled = tr is True or (isinstance(tr, dict) and tr.get("enabled") is True)
    if not enabled:
        return {"violations": [], "skipped": "trace 無効または未設定のためスキップ"}

    ac_source = (
        tr["acPattern"]
        if isinstance(tr, dict) and isinstance(tr.get("acPattern"), str) and tr["acPattern"]
        else r"AC-\d{2,}"
    )
    try:
        ac_re = re.compile(rf"(?<![A-Za-z0-9_-])(?:{ac_source})(?![A-Za-z0-9_-])")
    except re.error as err:
        return {
            "violations": [
                {
                    "msg": f"harness.config.json の trace.acPattern 正規表現が不正です: {err}",
                    "fix": "trace.acPattern の正規表現構文を修正してください",
                }
            ]
        }

    slices = list_slices(root, config)
    if not slices:
        return {"violations": [], "skipped": "検証対象のスライスが未作成のためスキップ"}

    sdd = config.get("sdd") or {}
    spec_name = sdd.get("specFileName") or "SPEC.md"
    violations: list[dict[str, str]] = []
    spec_ac_by_rel: dict[str, set[str]] = {}
    covered_by_rel: dict[str, set[str]] = {}
    name_to_rels: dict[str, list[str]] = {}
    ac_to_rels: dict[str, list[str]] = {}
    scanned_files: set[Path] = set()
    root_res = root.resolve()

    for sl in slices:
        rel_dir = sl["relDir"]
        spec_rel = f"{rel_dir}/{spec_name}"
        spec_abs: Path = sl["absDir"] / spec_name
        if not spec_abs.exists():
            continue
        cleaned = re.sub(r"<!--[\s\S]*?-->", "", spec_abs.read_text(encoding="utf-8"))
        spec_ac_set = set(ac_re.findall(cleaned))
        spec_ac_by_rel[rel_dir] = spec_ac_set
        covered_by_rel[rel_dir] = set()
        name_to_rels.setdefault(sl["name"], []).append(rel_dir)
        for ac_id in spec_ac_set:
            ac_to_rels.setdefault(ac_id, []).append(rel_dir)
        if not spec_ac_set:
            violations.append(
                {
                    "msg": f"{spec_rel} に受け入れ基準 ID（例: AC-01）が定義されていません",
                    "fix": f"{spec_rel} の各受け入れ基準に AC-01, AC-02 ... を付与し、対応するテストで参照してください",
                }
            )

        tests = collect_slice_tests(root, sl["absDir"], sl["name"], sdd)
        for test_abs in tests["allTestFiles"]:
            resolved = test_abs.resolve()
            scanned_files.add(resolved)
            rel_file = resolved.relative_to(root_res).as_posix()
            raw_lines = test_abs.read_text(encoding="utf-8").replace("\r\n", "\n").split("\n")
            seen_orphans: set[str] = set()
            for idx, line in enumerate(raw_lines):
                for ac_id in ac_re.findall(line):
                    if ac_id not in spec_ac_set:
                        if ac_id not in seen_orphans:
                            seen_orphans.add(ac_id)
                            violations.append(
                                {
                                    "msg": f"{rel_file}:{idx + 1}: {spec_rel} に存在しない受け入れ基準 ID '{ac_id}' を参照しています",
                                    "fix": f"{spec_rel} に '{ac_id}' を定義するか、廃止された受け入れ基準のテスト参照を整理してください",
                                }
                            )
                    else:
                        covered_by_rel[rel_dir].add(ac_id)

    extra_dirs = tr.get("extraTestDirs") if isinstance(tr, dict) and isinstance(tr.get("extraTestDirs"), list) else []
    if extra_dirs:
        unit_re = re.compile(sdd.get("unitTestRegex") or DEFAULT_UNIT_TEST_REGEX)
        e2e_re = re.compile(sdd.get("e2eTestRegex") or DEFAULT_E2E_TEST_REGEX)
        qualified_re = re.compile(rf"(?<![A-Za-z0-9_/-])([A-Za-z0-9._-]+)[:/]({ac_source})(?![A-Za-z0-9_-])")
        for extra_dir in extra_dirs:
            if not is_configured(extra_dir):
                continue
            for test_abs in collect_files(root / normalize_rel_path(extra_dir)):
                if not (unit_re.search(test_abs.name) or e2e_re.search(test_abs.name)):
                    continue
                resolved = test_abs.resolve()
                if resolved in scanned_files:
                    continue
                scanned_files.add(resolved)
                rel_file = resolved.relative_to(root_res).as_posix()
                raw_lines = test_abs.read_text(encoding="utf-8").replace("\r\n", "\n").split("\n")
                seen_q_orphans: set[tuple[str, str]] = set()
                seen_u_orphans: set[str] = set()
                for idx, line in enumerate(raw_lines):
                    consumed_spans: list[tuple[int, int]] = []
                    for qm in qualified_re.finditer(line):
                        slice_token, ac_id = qm.group(1), qm.group(2)
                        if slice_token not in name_to_rels:
                            continue
                        consumed_spans.append(qm.span())
                        for rel_dir in name_to_rels[slice_token]:
                            if ac_id in spec_ac_by_rel.get(rel_dir, set()):
                                covered_by_rel[rel_dir].add(ac_id)
                            elif (rel_dir, ac_id) not in seen_q_orphans:
                                seen_q_orphans.add((rel_dir, ac_id))
                                spec_rel = f"{rel_dir}/{spec_name}"
                                violations.append(
                                    {
                                        "msg": f"{rel_file}:{idx + 1}: {spec_rel} に存在しない受け入れ基準 ID '{ac_id}' を参照しています",
                                        "fix": f"{spec_rel} に '{ac_id}' を定義するか、廃止された受け入れ基準のテスト参照を整理してください",
                                    }
                                )
                    for um in ac_re.finditer(line):
                        us, ue = um.span()
                        if any(cs <= us and ue <= ce for cs, ce in consumed_spans):
                            continue
                        ac_id = um.group(0)
                        owners = ac_to_rels.get(ac_id, [])
                        if len(owners) == 1:
                            covered_by_rel[owners[0]].add(ac_id)
                        elif len(owners) == 0 and ac_id not in seen_u_orphans:
                            seen_u_orphans.add(ac_id)
                            violations.append(
                                {
                                    "msg": f"{rel_file}:{idx + 1}: いずれの {spec_name} にも存在しない受け入れ基準 ID '{ac_id}' を参照しています",
                                    "fix": f"対象スライスの {spec_name} に '{ac_id}' を定義するか、廃止された受け入れ基準のテスト参照を整理してください",
                                }
                            )

    for sl in slices:
        rel_dir = sl["relDir"]
        if rel_dir not in spec_ac_by_rel:
            continue
        spec_rel = f"{rel_dir}/{spec_name}"
        covered = covered_by_rel.get(rel_dir, set())
        for ac_id in sorted(spec_ac_by_rel[rel_dir]):
            if ac_id not in covered:
                violations.append(
                    {
                        "msg": f"{spec_rel} の受け入れ基準 '{ac_id}' を検証するテストがありません",
                        "fix": f"{sl['relDir']} 内のテスト名またはコメントに '{ac_id}' を明記した検証を追加してください",
                    }
                )
    return {"violations": violations}


def check_custom(root: Path, config: dict[str, Any]) -> StageResult:
    checks = config.get("customChecks")
    if not isinstance(checks, list) or not checks:
        return {"violations": [], "skipped": "customChecks 未設定のためスキップ"}

    violations: list[dict[str, str]] = []
    env = dict(os.environ)
    env["HARNESS_ROOT"] = str(root)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    for idx, raw_item in enumerate(checks):
        item = {"name": f"custom-{idx + 1}", "cmd": raw_item} if isinstance(raw_item, str) else raw_item
        name = (item.get("name") if isinstance(item, dict) else None) or f"custom-{idx + 1}"
        raw_cmd = item.get("cmd") if isinstance(item, dict) else None
        if not is_configured(raw_cmd):
            continue
        cmd = str(raw_cmd).strip()
        try:
            proc = subprocess.run(cmd, cwd=str(root), shell=True, capture_output=True, text=True, env=env)
        except OSError as err:
            violations.append(
                {
                    "msg": f"customCheck '{name}' の起動に失敗しました: {err}",
                    "fix": f"harness.config.json の customChecks['{name}'] コマンドを確認してください: {cmd}",
                }
            )
            continue
        if proc.returncode != 0:
            raw_detail = (proc.stderr or proc.stdout or "").strip()
            detail = " / ".join(raw_detail.splitlines()[:3]) if raw_detail else ""
            suffix = f": {detail}" if detail else ""
            violations.append(
                {
                    "msg": f"customCheck '{name}' が失敗しました (exit {proc.returncode}){suffix}",
                    "fix": f"個別実行して違反を解消してください: {cmd}",
                }
            )
    return {"violations": violations}
