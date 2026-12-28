from __future__ import annotations

import json
import sys
import unittest

sys.dont_write_bytecode = True

from helpers import (
    CHECK_HARNESS,
    VERIFY_FULL,
    VERIFY_TASK,
    base_config,
    cleanup_workspace,
    make_workspace,
    read_metrics,
    run_git,
    run_inproc,
    run_py,
    write_json,
)


class TestFitnessAndTelemetry(unittest.TestCase):
    def test_fitness_all_thresholds_pruning_and_fail_on_warn(self) -> None:
        root = make_workspace({"harness.config.json": json.dumps(base_config())})
        try:
            skip = run_inproc(CHECK_HARNESS, root, ["--only=fitness"])
            self.assertEqual(skip.returncode, 0, skip.stderr)
            self.assertIn("[SKIP] fitness:", skip.stdout)

            files = {
                "src/features/alpha/SPEC.md": "# alpha\n",
                "src/features/alpha/a1.ts": "\n".join(f"export const a{i} = {i};" for i in range(12)),
                "src/features/alpha/a2.ts": "export const a = 2;\n",
                "src/features/beta/SPEC.md": "# beta\n",
                "src/features/beta/b1.ts": "export const b = 1;\n",
                "src/features/beta/b2.ts": "export const b = 2;\n",
                "src/features/gamma/SPEC.md": "# gamma\n",
                "src/features/gamma/c1.ts": "export const c = 1;\n",
                "src/features/gamma/c2.ts": "export const c = 2;\n",
                "src/shared/ui/btn.ts": "export const btn = 1;\n",
                "src/shared/ui/card.ts": "export const card = 1;\n",
                "src/shared/domain/money.ts": "export const money = 1;\n",
                "src/shared/domain/time.ts": "export const time = 1;\n",
                "src/shared/domain/tax.ts": "export const tax = 1;\n",
                "src/shared/util.ts": "export const util = 1;\n",
                "src/shared/format.ts": "export const format = 1;\n",
                ".ai-rules/20-project-mutable.md": "# Notes <!-- comment -->\n- n1\n- n2\n- n3\n- n4\n- n5\n",
                ".agents/skills/s1/SKILL.md": "---\nname: s1\ndescription: s1\n---\n",
                ".agents/skills/s2/SKILL.md": "---\nname: s2\ndescription: s2\n---\n",
                ".agents/skills/s3/SKILL.md": "---\nname: s3\ndescription: s3\n---\n",
                ".agents/skills/empty-dir/README.md": "not a skill\n",
            }
            for rel, content in files.items():
                p = root / rel
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(content, encoding="utf-8")

            entries = [
                *({"tool": "verify-task", "mode": "changed", "escalated": False, "totalSec": 75, "ok": True} for _ in range(5)),
                *(
                    {
                        "tool": "verify-task",
                        "mode": "changed",
                        "escalated": True,
                        "fullReasons": ["src/shared/ui/btn.ts"],
                        "totalSec": 20,
                        "ok": True,
                    }
                    for _ in range(5)
                ),
                *({"tool": "verify-full", "totalSec": 210, "ok": True} for _ in range(5)),
                *({"tool": "check-harness", "ok": False, "failedStages": ["sdd"]} for _ in range(3)),
            ]
            metrics_path = root / ".harness" / "metrics.jsonl"
            metrics_path.parent.mkdir(parents=True, exist_ok=True)
            metrics_path.write_text("\n".join(json.dumps(e) for e in entries) + "\n", encoding="utf-8")

            self.assertEqual(run_git(root, ["init", "-b", "main"]).returncode, 0)
            for i in range(1, 4):
                for s_file in ("src/features/alpha/a2.ts", "src/features/beta/b2.ts", "src/features/gamma/c2.ts"):
                    with (root / s_file).open("a", encoding="utf-8") as fh:
                        fh.write(f"// c{i}\n")
                self.assertEqual(run_git(root, ["add", "-A"]).returncode, 0)
                self.assertEqual(run_git(root, ["commit", "-m", f"cochange {i}"]).returncode, 0)

            fit_cfg = {
                "enabled": True,
                "maxSlices": 2,
                "maxFilesPerSlice": 1,
                "maxFileLines": 10,
                "maxSharedRatio": 0.4,
                "maxVerifyTaskSec": 60,
                "maxVerifyFullSec": 180,
                "maxFullEscalationRate": 0.5,
                "minTelemetryRuns": 5,
                "repeatedFailureThreshold": 3,
                "maxCoChangeSlices": 3,
                "maxMutableLines": 5,
                "maxSkills": 2,
            }
            write_json(root / "harness.config.json", base_config({"fitness": fit_cfg, "telemetry": {"enabled": False}}))
            warn = run_inproc(CHECK_HARNESS, root, ["--only=fitness"])
            self.assertEqual(warn.returncode, 0, warn.stderr)
            for expected in (
                "[WARN] stage: fitness",
                "スライス数が閾値を超えています",
                "ファイル数が閾値を超えています",
                "単一ファイル行数が閾値",
                "共有領域のファイル比率が高くなっています (45.5%",
                "verify:task が遅延しています",
                "verify:full が遅延しています",
                "verify:full 昇格率が閾値を超えています",
                "同一の失敗が繰り返されています: check-harness:sdd(3回)",
                "ホットスポット",
                ".ai-rules/20-project-mutable.md が警告閾値を超えています (6行 > 5行 / 上限50行)",
                ".agents/skills/ のスキル総数が閾値を超えています (3個 > 2個)",
            ):
                self.assertIn(expected, warn.stdout)

            write_json(
                root / "harness.config.json",
                base_config({"fitness": {**fit_cfg, "failOnWarn": True}, "telemetry": {"enabled": False}}),
            )
            fail = run_inproc(CHECK_HARNESS, root, ["--only=fitness"])
            self.assertEqual(fail.returncode, 1)
            self.assertIn("[FAIL] stage: fitness", fail.stderr)
        finally:
            cleanup_workspace(root)

    def test_fitness_recovery_3_states_and_extra_dirs_line_checks(self) -> None:
        root = make_workspace(
            {
                "harness.config.json": json.dumps(
                    base_config(
                        {
                            "fitness": {
                                "enabled": True,
                                "maxFileLines": 10,
                                "maxSharedRatio": 0.45,
                                "extraDirs": ["src/server"],
                                "repeatedFailureThreshold": 3,
                                "failureRecoveryPasses": 2,
                            },
                            "telemetry": {"enabled": False},
                        }
                    )
                ),
                "src/features/a/a.ts": "export const a = 1;\n",
                "src/features/b/b.ts": "export const b = 1;\n",
                "src/features/c/c.ts": "export const c = 1;\n",
                "src/features/d/d.ts": "export const d = 1;\n",
                "src/features/e/e.ts": "export const e = 1;\n",
                "src/features/f/f.ts": "export const f = 1;\n",
                "src/features/g/g.ts": "export const g = 1;\n",
                "src/features/h/h.ts": "export const h = 1;\n",
                "src/shared/s1.ts": "export const s1 = 1;\n",
                "src/shared/s2.ts": "export const s2 = 1;\n",
                "src/app/router.ts": "\n".join(f"export const r{i} = {i};" for i in range(12)),
                "src/server/entry.ts": "\n".join(f"export const s{i} = {i};" for i in range(12)),
            }
        )
        try:
            metrics_path = root / ".harness" / "metrics.jsonl"
            metrics_path.parent.mkdir(parents=True, exist_ok=True)
            failing = [
                *({"tool": "verify-full", "escalatedFromTask": True, "ok": False, "failedStep": "e2e"} for _ in range(3)),
                *(
                    {"tool": "check-harness", "ok": False, "stages": ["sdd"], "failedStages": ["sdd"]}
                    for _ in range(3)
                ),
            ]
            metrics_path.write_text("\n".join(json.dumps(m) for m in failing) + "\n", encoding="utf-8")

            warn0 = run_inproc(CHECK_HARNESS, root, ["--only=fitness"])
            self.assertEqual(warn0.returncode, 0, warn0.stderr)
            self.assertIn("src/app/router.ts (12行)", warn0.stdout)
            self.assertIn("src/server/entry.ts (12行)", warn0.stdout)
            self.assertNotIn("共有領域のファイル比率が高くなっています", warn0.stdout)
            self.assertIn("verify-full:e2e(3回)", warn0.stdout)
            self.assertIn("check-harness:sdd(3回)", warn0.stdout)

            # 1 pass after 3 failures -> [INFO] only, passes even when failOnWarn=True
            recovering = [
                *failing,
                {"tool": "verify-full", "escalatedFromTask": True, "ok": True, "steps": [{"name": "e2e", "ok": True}]},
                {"tool": "check-harness", "ok": True, "stages": ["sdd"], "failedStages": []},
            ]
            metrics_path.write_text("\n".join(json.dumps(m) for m in recovering) + "\n", encoding="utf-8")
            write_json(
                root / "harness.config.json",
                base_config(
                    {
                        "fitness": {
                            "enabled": True,
                            "failOnWarn": True,
                            "maxFileLines": 100,
                            "extraDirs": ["src/server"],
                            "repeatedFailureThreshold": 3,
                            "failureRecoveryPasses": 2,
                        },
                        "telemetry": {"enabled": False},
                    }
                ),
            )
            info = run_inproc(CHECK_HARNESS, root, ["--only=fitness"])
            self.assertEqual(info.returncode, 0, info.stderr)
            self.assertRegex(info.stdout, r"\[INFO\] fitness: 回復確認中.*verify-full:e2e\(1/2\)")
            self.assertIn("check-harness:sdd(1/2)", info.stdout)
            self.assertNotIn("同一の失敗が繰り返されています", info.stdout)

            # 2nd pass clears both [WARN] and [INFO]
            cleared = [
                *recovering,
                {"tool": "verify-full", "escalatedFromTask": True, "ok": True, "steps": [{"name": "e2e", "ok": True}]},
                {"tool": "check-harness", "ok": True, "stages": ["sdd"], "failedStages": []},
            ]
            metrics_path.write_text("\n".join(json.dumps(m) for m in cleared) + "\n", encoding="utf-8")
            done = run_inproc(CHECK_HARNESS, root, ["--only=fitness"])
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertNotIn("同一の失敗が繰り返されています", done.stdout)
            self.assertNotIn("回復確認中", done.stdout)
        finally:
            cleanup_workspace(root)

    def test_harness_root_isolation_double_telemetry_and_direct_verify_full_sensor(self) -> None:
        root = make_workspace(
            {
                "docs/PRODUCT_SPEC.md": "# Product\n- rules\n",
                "src/features/tasks/SPEC.md": "# tasks\n",
                "src/features/tasks/tasks.ts": "export const ok = true;\n",
                "src/features/tasks/tasks.test.ts": "// unit\n",
                "src/features/tasks/tasks.e2e.ts": "// e2e\n",
                "harness.config.json": json.dumps(
                    base_config(
                        {
                            "verify": {
                                "fullTriggerPaths": [],
                                "task": [
                                    {"name": "env-check", "cmd": 'test -z "${HARNESS_ROOT:-}"'},
                                    {"name": "harness", "cmd": f"{sys.executable} -B {CHECK_HARNESS} --only=sdd"},
                                ],
                                "full": [
                                    {"name": "env-check", "cmd": 'test -z "${HARNESS_ROOT:-}"'},
                                    {"name": "harness", "cmd": f"{sys.executable} -B {CHECK_HARNESS} --only=sdd"},
                                ],
                            },
                            "fitness": {"enabled": True, "minTelemetryRuns": 2, "maxDirectFullRate": 0.8},
                            "telemetry": {"enabled": True},
                        }
                    )
                ),
            }
        )
        try:
            self.assertEqual(run_py(VERIFY_TASK, root, ["tasks"]).returncode, 0)
            self.assertEqual(run_py(VERIFY_FULL, root).returncode, 0)
            self.assertEqual([e["tool"] for e in read_metrics(root)], ["verify-task", "verify-full"])

            # Direct verify-full bypass sensor
            (root / ".harness" / "metrics.jsonl").unlink()
            self.assertEqual(run_git(root, ["init", "-b", "main"]).returncode, 0)
            self.assertEqual(run_git(root, ["add", "-A"]).returncode, 0)
            self.assertEqual(run_git(root, ["commit", "-m", "init"]).returncode, 0)

            for i in range(1, 3):
                with (root / "docs/PRODUCT_SPEC.md").open("a", encoding="utf-8") as fh:
                    fh.write(f"- r{i}\n")
                self.assertEqual(run_inproc(VERIFY_TASK, root, ["--changed"]).returncode, 0)
            esc_entries = [e for e in read_metrics(root) if e["tool"] == "verify-full"]
            self.assertTrue(esc_entries and all(e.get("escalatedFromTask") is True for e in esc_entries))
            no_warn = run_inproc(CHECK_HARNESS, root, ["--only=fitness"])
            self.assertNotIn("verify:full の直接実行比率が高くなっています", no_warn.stdout)

            (root / ".harness" / "metrics.jsonl").unlink()
            for _ in range(2):
                self.assertEqual(run_inproc(VERIFY_FULL, root).returncode, 0)
            warn = run_inproc(CHECK_HARNESS, root, ["--only=fitness"])
            self.assertIn("verify:full の直接実行比率が高くなっています (100% > 80%, direct=2/2)", warn.stdout)

            # Failed retries (ok: False) are excluded from escalation and direct verify:full ratios
            retry_metrics = [
                *(
                    {
                        "tool": "verify-task",
                        "mode": "changed",
                        "escalated": True,
                        "fullReasons": ["migrations/0004.sql"],
                        "ok": False,
                    }
                    for _ in range(4)
                ),
                *({"tool": "verify-full", "ok": False} for _ in range(4)),
                {
                    "tool": "verify-task",
                    "mode": "changed",
                    "escalated": True,
                    "fullReasons": ["migrations/0004.sql"],
                    "ok": True,
                },
                {"tool": "verify-full", "ok": True},
            ]
            (root / ".harness" / "metrics.jsonl").write_text(
                "\n".join(json.dumps(m) for m in retry_metrics) + "\n", encoding="utf-8"
            )
            write_json(
                root / "harness.config.json",
                base_config(
                    {
                        "fitness": {
                            "enabled": True,
                            "minTelemetryRuns": 2,
                            "maxFullEscalationRate": 0.5,
                            "maxDirectFullRate": 0.8,
                        },
                        "telemetry": {"enabled": False},
                    }
                ),
            )
            no_retry_warn = run_inproc(CHECK_HARNESS, root, ["--only=fitness"])
            self.assertEqual(no_retry_warn.returncode, 0, no_retry_warn.stderr)
            self.assertNotIn("verify:full 昇格率が閾値を超えています", no_retry_warn.stdout)
            self.assertNotIn("verify:full の直接実行比率が高くなっています", no_retry_warn.stdout)
        finally:
            cleanup_workspace(root)

    def test_fitness_excludes_tests_from_ratios_and_harness_from_escalation(self) -> None:
        root = make_workspace(
            {
                "harness.config.json": json.dumps(
                    base_config(
                        {
                            "fitness": {
                                "enabled": True,
                                "maxFilesPerSlice": 1,
                                "maxFileLines": 5,
                                "maxSharedRatio": 0.45,
                                "maxFullEscalationRate": 0.5,
                                "minTelemetryRuns": 2,
                            },
                            "telemetry": {"enabled": False},
                        }
                    )
                ),
                "src/features/a/a.ts": "\n".join(f"export const a{i} = {i};" for i in range(7)),
                "src/features/a/a.test.ts": "\n".join(f"// line {i}" for i in range(8)),
                "src/features/b/b.ts": "export const b = 1;\n",
                "src/features/c/c.ts": "export const c = 1;\n",
                "src/features/d/d.ts": "export const d = 1;\n",
                "src/features/e/e.ts": "export const e = 1;\n",
                "src/features/f/f.ts": "export const f = 1;\n",
                "src/features/g/g.ts": "export const g = 1;\n",
                "src/shared/s1.ts": "export const s1 = 1;\n",
                "src/shared/s2.ts": "export const s2 = 1;\n",
                "src/shared/s3.ts": "export const s3 = 1;\n",
                # Many test files in shared and UI primitives in sharedUiDir must NOT inflate sharedRatio
                **{f"src/shared/s{i}.test.ts": "// test\n" for i in range(1, 10)},
                "src/shared/ui/dialog.ts": "\n".join(f"export const d{i} = {i};" for i in range(7)),
                **{f"src/shared/ui/part{i}.ts": f"export const p{i} = {i};\n" for i in range(1, 10)},
            }
        )
        try:
            metrics = [
                {
                    "tool": "verify-task",
                    "mode": "changed",
                    "escalated": True,
                    "fullReasons": ["harness.config.json", "scripts/project-checks/check_x.py"],
                    "ok": True,
                },
                {
                    "tool": "verify-task",
                    "mode": "changed",
                    "escalated": True,
                    "fullReasons": [".ai-rules/10-project-config.md"],
                    "ok": True,
                },
                {"tool": "verify-task", "mode": "changed", "escalated": False, "ok": True},
                {"tool": "verify-task", "mode": "changed", "escalated": False, "ok": True},
            ]
            metrics_path = root / ".harness" / "metrics.jsonl"
            metrics_path.parent.mkdir(parents=True, exist_ok=True)
            metrics_path.write_text("\n".join(json.dumps(m) for m in metrics) + "\n", encoding="utf-8")

            res = run_inproc(CHECK_HARNESS, root, ["--only=fitness"])
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertNotIn("ファイル数が閾値を超えています", res.stdout)
            self.assertNotIn("共有領域のファイル比率が高くなっています", res.stdout)
            self.assertNotIn("verify:full 昇格率が閾値を超えています", res.stdout)
            # Test file line count is excluded while production and sharedUiDir file line counts are still checked
            self.assertNotIn("src/features/a/a.test.ts", res.stdout)
            self.assertIn("src/features/a/a.ts (7行)", res.stdout)
            self.assertIn("src/shared/ui/dialog.ts (7行)", res.stdout)

            # Default maxFileLines is 800 (a 500-line production file does not warn)
            (root / "src/features/a/a.ts").write_text(
                "\n".join(f"export const a{i} = {i};" for i in range(500)), encoding="utf-8"
            )
            write_json(
                root / "harness.config.json",
                base_config({"fitness": {"enabled": True}, "telemetry": {"enabled": False}}),
            )
            default_res = run_inproc(CHECK_HARNESS, root, ["--only=fitness"])
            self.assertEqual(default_res.returncode, 0, default_res.stderr)
            self.assertNotIn("単一ファイル行数が閾値", default_res.stdout)
        finally:
            cleanup_workspace(root)


    def test_skipped_local_steps_telemetry_and_fitness_warning(self) -> None:
        from helpers import VERIFY_TASK

        root = make_workspace(
            {
                "harness.config.json": json.dumps(
                    base_config(
                        {
                            "verify": {
                                "fullTriggerPaths": [],
                                "task": [
                                    {
                                        "name": "mypy",
                                        "cmd": "definitely-missing-mypy-xyz",
                                        "optionalInLocal": True,
                                    },
                                    {
                                        "name": "security",
                                        "cmd": "definitely-missing-audit-xyz",
                                        "optionalInLocal": True,
                                    },
                                    {"name": "unit", "cmd": f"{sys.executable} -c \"print('ok')\""},
                                ],
                                "full": [{"name": "all", "cmd": "true"}],
                            }
                        }
                    )
                ),
            }
        )
        try:
            env_local = {"CI": ""}
            for _ in range(2):
                res = run_py(VERIFY_TASK, root, [], env_local)
                self.assertEqual(res.returncode, 0, res.stderr)

            metrics_lines = (root / ".harness/metrics.jsonl").read_text(encoding="utf-8").splitlines()
            self.assertEqual(len(metrics_lines), 2)
            last = json.loads(metrics_lines[-1])
            self.assertEqual(last.get("skippedSteps"), ["mypy", "security"])

            # fitness warns on repeated non-security skipped step ('mypy'), not 'security'
            fit = run_inproc(CHECK_HARNESS, root, ["--only=fitness"])
            self.assertEqual(fit.returncode, 0, fit.stderr)
            self.assertIn("security 以外のステップが反復スキップされています: mypy(2回)", fit.stdout)
            self.assertNotIn("security(2回)", fit.stdout)
        finally:
            cleanup_workspace(root)


if __name__ == "__main__":
    unittest.main()
