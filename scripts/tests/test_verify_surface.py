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
    py_cmd,
    read_metrics,
    run_git,
    run_py,
    write_json,
)


class TestVerifyAndReviewSurface(unittest.TestCase):
    def test_verify_task_escalation_review_surface_oracle_drift_and_exit_code(self) -> None:
        root = make_workspace(
            {
                "docs/PRODUCT_SPEC.md": "# Product\n- Why & invariants\n",
                "docs/NOTES.md": "# Notes\n",
                "README.md": "# App\n",
                "manifest.toml": "name = 'app'\n",
                "db/migrate/001_init.rb": "class Init; end\n",
                "harness.config.json": json.dumps(
                    base_config(
                        {
                            "boundary": {"publicApiFiles": ["api.go"]},
                            "sdd": {
                                "unitTestRegex": r"_test\.go$",
                                "e2eTestRegex": r"\.e2e\.ts$",
                                "e2eExemptSlices": ["calc-core"],
                            },
                            "verify": {
                                "fullTriggerPaths": ["manifest.toml", "db/migrate"],
                                "task": [
                                    {"name": "static", "cmd": py_cmd("print('RUN:static')")},
                                    {
                                        "name": "unit",
                                        "cmd": py_cmd("print('RUN:unit:{slice}')"),
                                        "cmdWhenNoSlice": py_cmd("print('RUN:unit:default')"),
                                    },
                                    {
                                        "name": "e2e-slice",
                                        "cmd": py_cmd("print('RUN:e2e:{slice}')"),
                                        "cmdWhenNoSlice": None,
                                        "skipIfE2eExempt": True,
                                    },
                                ],
                                "full": [{"name": "full-1", "cmd": py_cmd("print('RUN:full-escalated')")}],
                            },
                        }
                    )
                ),
                "migrations/0001_init.sql": "CREATE TABLE t (id INT);\n",
                "src/features/tasks/SPEC.md": "# tasks\n- [ ] AC-01: ok\n",
                "src/features/tasks/api.go": "package tasks\n",
                "src/features/tasks/tasks_test.go": "package tasks\n",
                "src/features/calc-core/api.go": "package calccore\n",
                "src/features/author/api.go": "package author\n",
                "src/features/receipt/SPEC.md": "# receipt\n- [ ] AC-01: ok\n",
                "src/features/receipt/receipt_test.go": "package receipt\n",
            }
        )
        try:
            self.assertEqual(run_git(root, ["init", "-b", "main"]).returncode, 0)
            self.assertEqual(run_git(root, ["add", "-A"]).returncode, 0)
            self.assertEqual(run_git(root, ["commit", "-m", "init"]).returncode, 0)

            # 1. Exempt slice skips e2e-slice
            exempt = run_py(VERIFY_TASK, root, ["calc-core"])
            self.assertEqual(exempt.returncode, 0, exempt.stderr)
            self.assertIn("RUN:unit:calc-core", exempt.stdout)
            self.assertIn("[SKIP] e2e-slice (sdd.e2eExemptSlices)", exempt.stdout)
            self.assertNotIn("RUN:e2e:calc-core", exempt.stdout)

            # 2. 'author' does NOT falsely trigger auth escalation
            with (root / "src/features/author/api.go").open("a", encoding="utf-8") as fh:
                fh.write("// tweak\n")
            author = run_py(VERIFY_TASK, root, ["--changed"])
            self.assertEqual(author.returncode, 0, author.stderr)
            self.assertIn("RUN:unit:author", author.stdout)
            self.assertNotIn("verify:full へ昇格", author.stdout)
            self.assertEqual(run_git(root, ["checkout", "--", "src/features/author/api.go"]).returncode, 0)

            # 3. fullTriggerPaths & SQL escalate
            for trigger in ("manifest.toml", "db/migrate/001_init.rb", "migrations/0001_init.sql"):
                with (root / trigger).open("a", encoding="utf-8") as fh:
                    fh.write("\n")
                esc = run_py(VERIFY_TASK, root, ["--changed"])
                self.assertEqual(esc.returncode, 0, esc.stderr)
                self.assertIn("verify:full へ昇格", esc.stdout)
                self.assertIn("RUN:full-escalated", esc.stdout)
                self.assertEqual(run_git(root, ["checkout", "--", trigger]).returncode, 0)

            # 4. Pure append to existing test without SPEC change does NOT trigger Oracle Drift
            with (root / "src/features/receipt/receipt_test.go").open("a", encoding="utf-8") as fh:
                fh.write("// appended test\n")
            append_res = run_py(VERIFY_TASK, root, ["--review-surface"])
            self.assertEqual(append_res.returncode, 0, append_res.stderr)
            self.assertIn("仕様未変更の既存テスト変更 (0): なし", append_res.stdout)
            self.assertEqual(run_git(root, ["checkout", "--", "src/features/receipt/receipt_test.go"]).returncode, 0)

            # 5. Rewrite triggers Oracle Drift + GitHub summary counts code harness-allow only
            with (root / "src/features/tasks/SPEC.md").open("a", encoding="utf-8") as fh:
                fh.write("- [ ] AC-02: edit\n")
            with (root / "src/features/tasks/api.go").open("a", encoding="utf-8") as fh:
                fh.write("// harness-allow: 移行期間中の公開口互換\n")
            with (root / "src/features/tasks/style.css").open("w", encoding="utf-8") as fh:
                fh.write("/* harness-allow: レガシーテーマの上書き */\n")
            self.assertEqual(run_git(root, ["add", "src/features/tasks/style.css"]).returncode, 0)
            with (root / "src/features/tasks/tasks_test.go").open("a", encoding="utf-8") as fh:
                fh.write("// synced\n")
            (root / "src/features/receipt/receipt_test.go").write_text("// weakened!\n", encoding="utf-8")
            with (root / "manifest.toml").open("a", encoding="utf-8") as fh:
                fh.write("# dep update\n")
            with (root / "docs/NOTES.md").open("a", encoding="utf-8") as fh:
                fh.write("- mention harness-allow: in markdown\n")

            summary_file = root / ".step-summary.md"
            surf = run_py(
                VERIFY_TASK,
                root,
                ["--review-surface", "--github-summary"],
                {"GITHUB_STEP_SUMMARY": str(summary_file)},
            )
            self.assertEqual(surf.returncode, 0, surf.stderr)
            self.assertIn("仕様・Why (1): src/features/tasks/SPEC.md", surf.stdout)
            self.assertIn("公開契約・DB変更 (1): src/features/tasks/api.go", surf.stdout)
            self.assertIn("認可・設定・ガード (1): manifest.toml", surf.stdout)
            self.assertIn("仕様未変更の既存テスト変更 (1): [要確認] src/features/receipt/receipt_test.go", surf.stdout)
            self.assertIn("::warning file=src/features/receipt/receipt_test.go::", surf.stdout)
            self.assertIn("New `harness-allow` lines: 2)", summary_file.read_text(encoding="utf-8"))

            # 6. Deleting tracked test without SPEC change triggers Oracle Drift
            (root / "src/features/receipt/receipt_test.go").unlink()
            del_res = run_py(VERIFY_TASK, root, ["--review-surface"])
            self.assertIn("仕様未変更の既存テスト変更 (1): [要確認] src/features/receipt/receipt_test.go", del_res.stdout)

            # 7. Fail-Fast & exitCode telemetry
            write_json(
                root / "harness.config.json",
                base_config(
                    {
                        "verify": {
                            "task": [{"name": "t-fail", "cmd": py_cmd("import sys; sys.exit(3)")}],
                            "full": [
                                {"name": "first", "cmd": py_cmd("print('step-1')")},
                                {"name": "second", "cmd": py_cmd("import sys; sys.exit(2)")},
                                {"name": "third", "cmd": py_cmd("print('step-3-no')")},
                            ],
                        }
                    }
                ),
            )
            full_fail = run_py(VERIFY_FULL, root)
            self.assertEqual(full_fail.returncode, 1)
            self.assertIn("step-1", full_fail.stdout)
            self.assertNotIn("step-3-no", full_fail.stdout)
            self.assertEqual(run_py(VERIFY_TASK, root, ["tasks"]).returncode, 1)
            metrics = read_metrics(root)
            self.assertEqual([e for e in metrics if e["tool"] == "verify-full" and not e["ok"]][-1]["exitCode"], 2)
            self.assertEqual([e for e in metrics if e["tool"] == "verify-task" and not e["ok"]][-1]["exitCode"], 3)
        finally:
            cleanup_workspace(root)

    def test_multi_slice_dirs_and_slice_path_patterns_and_telemetry_trim(self) -> None:
        root = make_workspace(
            {
                "harness.config.json": json.dumps(
                    base_config(
                        {
                            "boundary": {
                                "sliceDir": None,
                                "sliceDirs": ["apps/web/features", "apps/admin/features"],
                                "slicePathPatterns": ["templates/features/{slice}.*", "static/js/{slice}.*"],
                                "publicApiFiles": ["index.ts"],
                                "sharedDir": "src/shared",
                                "sharedUiDir": "templates/ui",
                                "sharedDomainDir": "src/shared/domain",
                                "appDir": "src/app",
                            },
                            "sdd": {
                                "unitTestRegex": r"\.test\.ts$",
                                "e2eTestRegex": r"\.e2e\.ts$",
                                "e2eExemptSlices": ["apps/admin/features/audit"],
                            },
                            "trace": {"enabled": True},
                            "fitness": {"enabled": True, "maxFileLines": 10, "maxCoChangeSlices": 2},
                            "telemetry": {"enabled": True, "maxEntries": 3},
                            "verify": {
                                "fullTriggerPaths": [],
                                "task": [
                                    {
                                        "name": "unit",
                                        "cmd": py_cmd("print('RUN:unit:{slice}')"),
                                        "cmdWhenNoSlice": py_cmd("print('RUN:unit:all')"),
                                    },
                                    {
                                        "name": "e2e-slice",
                                        "cmd": py_cmd("print('RUN:e2e:{slice}')"),
                                        "cmdWhenNoSlice": None,
                                        "skipIfE2eExempt": True,
                                    },
                                ],
                                "full": [{"name": "full", "cmd": py_cmd("print('RUN:full')")}],
                            },
                        }
                    )
                ),
                "docs/PRODUCT_SPEC.md": "# Product\n- rules\n",
                "apps/web/features/tasks/SPEC.md": "# Tasks\n- [ ] AC-01: ok\n",
                "apps/web/features/tasks/index.ts": "export const tasks = true;\n",
                "apps/web/features/tasks/tasks.test.ts": "// AC-01\n",
                "apps/web/features/tasks/tasks.e2e.ts": "// e2e\n",
                "apps/admin/features/audit/SPEC.md": "# Audit\n- [ ] AC-01: ok\n",
                "apps/admin/features/audit/index.ts": "export const audit = true;\n",
                "apps/admin/features/audit/audit.test.ts": "// AC-01\n",
                "templates/features/tasks.html": "\n".join(f"<div>{i}</div>" for i in range(12)),
                "templates/features/audit.html": "<div>audit</div>\n",
                "static/js/tasks.js": "export const x = 1; // harness-allow: legacy canvas helper\n",
                ".agents/skills/custom-flow/SKILL.md": "---\nname: custom-flow\ndescription: flow\n---\n",
            }
        )
        try:
            self.assertEqual(run_py(CHECK_HARNESS, root, ["--only=sdd,trace"]).returncode, 0)

            self.assertEqual(run_git(root, ["init", "-b", "main"]).returncode, 0)
            for i in range(1, 4):
                with (root / "templates/features/tasks.html").open("a", encoding="utf-8") as fh:
                    fh.write(f"\n<!-- c{i} -->")
                with (root / "templates/features/audit.html").open("a", encoding="utf-8") as fh:
                    fh.write(f"\n<!-- c{i} -->")
                self.assertEqual(run_git(root, ["add", "-A"]).returncode, 0)
                self.assertEqual(run_git(root, ["commit", "-m", f"tpl {i}"]).returncode, 0)

            # --dry-run and --review-surface skip telemetry
            before_metrics = read_metrics(root)
            self.assertEqual(run_py(VERIFY_TASK, root, ["--dry-run"]).returncode, 0)
            self.assertEqual(run_py(VERIFY_TASK, root, ["--review-surface"]).returncode, 0)
            self.assertEqual(read_metrics(root), before_metrics)

            # relDir entry in e2eExemptSlices skips e2e-slice when invoking verify_task by slice name
            exempt_audit = run_py(VERIFY_TASK, root, ["audit"])
            self.assertEqual(exempt_audit.returncode, 0, exempt_audit.stderr)
            self.assertIn("RUN:unit:audit", exempt_audit.stdout)
            self.assertIn("[SKIP] e2e-slice (sdd.e2eExemptSlices)", exempt_audit.stdout)
            self.assertNotIn("RUN:e2e:audit", exempt_audit.stdout)

            # Non-colocated template/JS + skill edit classify properly without escalating
            with (root / "static/js/tasks.js").open("a", encoding="utf-8") as fh:
                fh.write("// edit\n")
            with (root / ".agents/skills/custom-flow/SKILL.md").open("a", encoding="utf-8") as fh:
                fh.write("\n# updated\n")
            vt = run_py(VERIFY_TASK, root, ["--changed"])
            self.assertEqual(vt.returncode, 0, vt.stderr)
            self.assertIn("認可・設定・ガード (1): .agents/skills/custom-flow/SKILL.md", vt.stdout)
            self.assertIn("RUN:unit:tasks", vt.stdout)
            self.assertNotIn("verify:full へ昇格", vt.stdout)

            # allow & fitness include slicePathPatterns
            allow = run_py(CHECK_HARNESS, root, ["--only=allow"])
            self.assertEqual(allow.returncode, 0, allow.stderr)
            self.assertIn("static/js/tasks.js:1 - legacy canvas helper", allow.stdout)

            fit = run_py(CHECK_HARNESS, root, ["--only=fitness"])
            self.assertEqual(fit.returncode, 0, fit.stderr)
            self.assertIn("templates/features/tasks.html", fit.stdout)
            self.assertIn("ホットスポット", fit.stdout)

            # Verify maxEntries=3 trimming
            self.assertEqual(run_py(VERIFY_FULL, root).returncode, 0)
            trimmed = read_metrics(root)
            self.assertEqual(len(trimmed), 3)
            self.assertEqual([e["tool"] for e in trimmed], ["check-harness", "check-harness", "verify-full"])
        finally:
            cleanup_workspace(root)


if __name__ == "__main__":
    unittest.main()
