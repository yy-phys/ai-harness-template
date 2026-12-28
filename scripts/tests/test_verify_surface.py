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


def _escalation_workspace_files() -> dict[str, str]:
    return {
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
                            {"name": "static", "cmd": "printf 'RUN:static\\n'"},
                            {
                                "name": "unit",
                                "cmd": "printf 'RUN:unit:{slice}\\n'",
                                "cmdWhenNoSlice": "printf 'RUN:unit:default\\n'",
                            },
                            {
                                "name": "e2e-slice",
                                "cmd": "printf 'RUN:e2e:{slice}\\n'",
                                "cmdWhenNoSlice": None,
                                "skipIfE2eExempt": True,
                            },
                        ],
                        "full": [{"name": "full-1", "cmd": "printf 'RUN:full-escalated\\n'"}],
                    },
                }
            )
        ),
        "migrations/0001_init.sql": "CREATE TABLE t (id INT);\n",
        "tests/migrations/upgrade_test.go": "package migrations_test\n",
        "src/features/tasks/SPEC.md": "# tasks\n- [ ] AC-01: ok\n",
        "src/features/tasks/api.go": "package tasks\n",
        "src/features/tasks/tasks_test.go": "package tasks\n",
        "src/features/calc-core/api.go": "package calccore\n",
        "src/features/author/api.go": "package author\n",
        "src/features/author/service.go": "package author\n",
        "src/features/receipt/SPEC.md": "# receipt\n- [ ] AC-01: ok\n",
        "src/features/receipt/receipt_test.go": "package receipt\n",
    }


def _init_git_repo(root) -> None:
    assert run_git(root, ["init", "-b", "main"]).returncode == 0
    assert run_git(root, ["add", "-A"]).returncode == 0
    assert run_git(root, ["commit", "-m", "init"]).returncode == 0


class TestVerifyAndReviewSurface(unittest.TestCase):
    def test_verify_task_escalation_and_e2e_exempt(self) -> None:
        root = make_workspace(_escalation_workspace_files())
        try:
            _init_git_repo(root)

            # Exempt slice skips e2e-slice
            exempt = run_py(VERIFY_TASK, root, ["calc-core"])
            self.assertEqual(exempt.returncode, 0, exempt.stderr)
            self.assertIn("RUN:unit:calc-core", exempt.stdout)
            self.assertIn("[SKIP] e2e-slice (sdd.e2eExemptSlices)", exempt.stdout)
            self.assertNotIn("RUN:e2e:calc-core", exempt.stdout)

            # Non-auth slice name ('author') stays scoped to slice verification
            with (root / "src/features/author/service.go").open("a", encoding="utf-8") as fh:
                fh.write("// tweak\n")
            author = run_inproc(VERIFY_TASK, root, ["--changed"])
            self.assertEqual(author.returncode, 0, author.stderr)
            self.assertIn("RUN:unit:author", author.stdout)
            self.assertNotIn("verify:full へ昇格", author.stdout)
            self.assertEqual(run_git(root, ["checkout", "--", "src/features/author/service.go"]).returncode, 0)

            # Public API edits escalate to verify:full and record escalatedTo
            with (root / "src/features/author/api.go").open("a", encoding="utf-8") as fh:
                fh.write("// public api change\n")
            api_esc = run_inproc(VERIFY_TASK, root, ["--changed"])
            self.assertEqual(api_esc.returncode, 0, api_esc.stderr)
            self.assertIn("verify:full へ昇格", api_esc.stdout)
            self.assertIn("RUN:full-escalated", api_esc.stdout)
            self.assertEqual(
                [e for e in read_metrics(root) if e["tool"] == "verify-task" and e.get("escalated")][-1].get(
                    "escalatedTo"
                ),
                "verify-full",
            )
            self.assertEqual(run_git(root, ["checkout", "--", "src/features/author/api.go"]).returncode, 0)

            # fullTriggerPaths and SQL migrations escalate to verify:full
            for trigger in ("manifest.toml", "db/migrate/001_init.rb", "migrations/0001_init.sql"):
                with (root / trigger).open("a", encoding="utf-8") as fh:
                    fh.write("\n")
                esc = run_inproc(VERIFY_TASK, root, ["--changed"])
                self.assertEqual(esc.returncode, 0, esc.stderr)
                self.assertIn("verify:full へ昇格", esc.stdout)
                self.assertIn("RUN:full-escalated", esc.stdout)
                self.assertEqual(run_git(root, ["checkout", "--", trigger]).returncode, 0)

            # Non-SQL test files under migrations/ do not escalate
            with (root / "tests/migrations/upgrade_test.go").open("a", encoding="utf-8") as fh:
                fh.write("// extra migration test\n")
            mig_test_append = run_inproc(VERIFY_TASK, root, ["--changed"])
            self.assertEqual(mig_test_append.returncode, 0, mig_test_append.stderr)
            self.assertNotIn("verify:full へ昇格", mig_test_append.stdout)
            self.assertIn("公開契約・DB変更 (0): なし", mig_test_append.stdout)
        finally:
            cleanup_workspace(root)

    def test_review_surface_test_weakening_and_eval_bundle(self) -> None:
        root = make_workspace(_escalation_workspace_files())
        try:
            _init_git_repo(root)

            # Pure append to an existing test without SPEC change is not flagged
            with (root / "src/features/receipt/receipt_test.go").open("a", encoding="utf-8") as fh:
                fh.write("// appended test\n")
            append_res = run_inproc(VERIFY_TASK, root, ["--review-surface"])
            self.assertEqual(append_res.returncode, 0, append_res.stderr)
            self.assertIn("仕様未変更の既存テスト変更（弱体化がないか確認） (0): なし", append_res.stdout)
            self.assertEqual(run_git(root, ["checkout", "--", "src/features/receipt/receipt_test.go"]).returncode, 0)

            # Rewriting a non-SQL test under migrations/ is flagged as test edit, not DB contract
            (root / "tests/migrations/upgrade_test.go").write_text("// weakened migration test\n", encoding="utf-8")
            mig_test_weak = run_inproc(VERIFY_TASK, root, ["--review-surface"])
            self.assertEqual(mig_test_weak.returncode, 0, mig_test_weak.stderr)
            self.assertIn("公開契約・DB変更 (0): なし", mig_test_weak.stdout)
            self.assertIn(
                "仕様未変更の既存テスト変更（弱体化がないか確認） (1): [要確認] tests/migrations/upgrade_test.go (+1/-1)",
                mig_test_weak.stdout,
            )
            self.assertEqual(run_git(root, ["checkout", "--", "tests/migrations/upgrade_test.go"]).returncode, 0)

            # GitHub summary separates surfaces and counts harness-allow additions in code only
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
            surf = run_inproc(
                VERIFY_TASK,
                root,
                ["--review-surface", "--github-summary"],
                {"GITHUB_STEP_SUMMARY": str(summary_file)},
            )
            self.assertEqual(surf.returncode, 0, surf.stderr)
            self.assertIn("仕様・Why (1): src/features/tasks/SPEC.md", surf.stdout)
            self.assertIn("公開契約・DB変更 (1): src/features/tasks/api.go", surf.stdout)
            self.assertIn("認可・ガード・ルール (0): なし", surf.stdout)
            self.assertIn("共有領域・依存・構成 (1): manifest.toml", surf.stdout)
            self.assertIn(
                "仕様未変更の既存テスト変更（弱体化がないか確認） (1): [要確認] src/features/receipt/receipt_test.go (+1/-1)",
                surf.stdout,
            )
            self.assertIn("::warning file=src/features/receipt/receipt_test.go::", surf.stdout)
            summary_text = summary_file.read_text(encoding="utf-8")
            self.assertIn("### Human Review Surface\n", summary_text)
            self.assertNotIn("AI-Driven PR Triage", summary_text)
            self.assertIn("New `harness-allow` lines: 2)", summary_text)
            self.assertIn("#### 4. Shared Areas, Dependencies & Build Config", summary_text)
            self.assertIn("- `src/features/receipt/receipt_test.go` (+1/-1)", summary_text)

            # --eval-bundle prints review surface, diff stat, relevant specs, check_harness output without telemetry
            before_bundle = read_metrics(root)
            bundle = run_inproc(VERIFY_TASK, root, ["--eval-bundle"])
            self.assertEqual(bundle.returncode, 0, bundle.stderr)
            for marker in (
                "Review Surface",
                "[eval-bundle] git diff --stat:",
                "[eval-bundle] 関連仕様 (SPEC):",
                "docs/PRODUCT_SPEC.md",
                "src/features/tasks/SPEC.md",
                "[eval-bundle] check_harness --all:",
                "[eval-bundle] check_harness exit=",
            ):
                self.assertIn(marker, bundle.stdout)
            self.assertEqual(read_metrics(root), before_bundle)

            # Deleting a tracked test without SPEC change is flagged as (deleted)
            (root / "src/features/receipt/receipt_test.go").unlink()
            del_res = run_inproc(VERIFY_TASK, root, ["--review-surface"])
            self.assertIn(
                "仕様未変更の既存テスト変更（弱体化がないか確認） (1): [要確認] src/features/receipt/receipt_test.go (deleted)",
                del_res.stdout,
            )
        finally:
            cleanup_workspace(root)

    def test_multi_slice_dirs_patterns_and_telemetry(self) -> None:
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
                                        "cmd": "printf 'RUN:unit:{slice}\\n'",
                                        "cmdWhenNoSlice": "printf 'RUN:unit:all\\n'",
                                    },
                                    {
                                        "name": "e2e-slice",
                                        "cmd": "printf 'RUN:e2e:{slice}\\n'",
                                        "cmdWhenNoSlice": None,
                                        "skipIfE2eExempt": True,
                                    },
                                ],
                                "full": [{"name": "full", "cmd": "printf 'RUN:full\\n'"}],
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
            self.assertEqual(run_inproc(CHECK_HARNESS, root, ["--only=sdd,trace"]).returncode, 0)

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
            self.assertEqual(run_inproc(VERIFY_TASK, root, ["--dry-run"]).returncode, 0)
            self.assertEqual(run_inproc(VERIFY_TASK, root, ["--review-surface"]).returncode, 0)
            self.assertEqual(read_metrics(root), before_metrics)

            # relDir entry in e2eExemptSlices skips e2e-slice when invoking verify_task by slice name
            exempt_audit = run_inproc(VERIFY_TASK, root, ["audit"])
            self.assertEqual(exempt_audit.returncode, 0, exempt_audit.stderr)
            self.assertIn("RUN:unit:audit", exempt_audit.stdout)
            self.assertIn("[SKIP] e2e-slice (sdd.e2eExemptSlices)", exempt_audit.stdout)
            self.assertNotIn("RUN:e2e:audit", exempt_audit.stdout)

            # Non-colocated template/JS + skill edit classify properly without escalating
            with (root / "static/js/tasks.js").open("a", encoding="utf-8") as fh:
                fh.write("// edit\n")
            with (root / ".agents/skills/custom-flow/SKILL.md").open("a", encoding="utf-8") as fh:
                fh.write("\n# updated\n")
            vt = run_inproc(VERIFY_TASK, root, ["--changed"])
            self.assertEqual(vt.returncode, 0, vt.stderr)
            self.assertIn("認可・ガード・ルール (1): .agents/skills/custom-flow/SKILL.md", vt.stdout)
            self.assertIn("RUN:unit:tasks", vt.stdout)
            self.assertNotIn("verify:full へ昇格", vt.stdout)

            # allow & fitness include slicePathPatterns
            allow = run_inproc(CHECK_HARNESS, root, ["--only=allow"])
            self.assertEqual(allow.returncode, 0, allow.stderr)
            self.assertIn("static/js/tasks.js:1 - legacy canvas helper", allow.stdout)

            fit = run_inproc(CHECK_HARNESS, root, ["--only=fitness"])
            self.assertEqual(fit.returncode, 0, fit.stderr)
            self.assertIn("templates/features/tasks.html", fit.stdout)
            self.assertIn("ホットスポット", fit.stdout)

            # Verify maxEntries=3 trimming
            self.assertEqual(run_inproc(VERIFY_FULL, root).returncode, 0)
            trimmed = read_metrics(root)
            self.assertEqual(len(trimmed), 3)
            self.assertEqual([e["tool"] for e in trimmed], ["check-harness", "check-harness", "verify-full"])

            # Fail-Fast & exitCode telemetry
            write_json(
                root / "harness.config.json",
                base_config(
                    {
                        "verify": {
                            "task": [{"name": "t-fail", "cmd": "exit 3"}],
                            "full": [
                                {"name": "first", "cmd": "printf 'step-1\\n'"},
                                {"name": "second", "cmd": "exit 2"},
                                {"name": "third", "cmd": "printf 'step-3-no\\n'"},
                            ],
                        }
                    }
                ),
            )
            full_fail = run_py(VERIFY_FULL, root)
            self.assertEqual(full_fail.returncode, 1)
            self.assertIn("step-1", full_fail.stdout)
            self.assertNotIn("step-3-no", full_fail.stdout)
            self.assertEqual(run_inproc(VERIFY_TASK, root, ["tasks"]).returncode, 1)
            metrics = read_metrics(root)
            self.assertEqual([e for e in metrics if e["tool"] == "verify-full" and not e["ok"]][-1]["exitCode"], 2)
            self.assertEqual([e for e in metrics if e["tool"] == "verify-task" and not e["ok"]][-1]["exitCode"], 3)
        finally:
            cleanup_workspace(root)

    def test_env_step_skip_flags_and_probe_cmd(self) -> None:
        root = make_workspace(
            {
                "harness.config.json": json.dumps(
                    base_config(
                        {
                            "verify": {
                                "full": [
                                    {"name": "ci-only", "cmd": "printf 'RUN:ci-only\\n'", "ciOnly": True},
                                    {
                                        "name": "opt-probe-fail",
                                        "cmd": "printf 'RUN:opt-probe-fail\\n'",
                                        "optionalInLocal": True,
                                        "probeCmd": f"{sys.executable} -c \"raise SystemExit(1)\"",
                                    },
                                    {
                                        "name": "opt-missing",
                                        "cmd": "definitely-missing-harness-bin-xyz",
                                        "optionalInLocal": True,
                                    },
                                    {"name": "always", "cmd": "printf 'RUN:always\\n'"},
                                ]
                            }
                        }
                    )
                )
            }
        )
        try:
            local_res = run_inproc(VERIFY_FULL, root, [], {"CI": ""})
            self.assertEqual(local_res.returncode, 0, local_res.stderr)
            self.assertIn("[SKIP] ci-only (ciOnly)", local_res.stdout)
            self.assertIn("[SKIP] opt-missing (optionalInLocal:", local_res.stdout)
            self.assertIn("[SKIP] opt-probe-fail (optionalInLocal: probeCmd 失敗)", local_res.stdout)
            self.assertNotIn("RUN:opt-probe-fail", local_res.stdout)
            self.assertIn("RUN:always", local_res.stdout)

            ci_res = run_inproc(VERIFY_FULL, root, [], {"CI": "true"})
            self.assertEqual(ci_res.returncode, 1)
            self.assertIn("RUN:ci-only", ci_res.stdout)
            self.assertIn("RUN:opt-probe-fail", ci_res.stdout)
            self.assertIn("opt-missing", ci_res.stderr)

            # Unresolved placeholder in probeCmd fails closed
            write_json(
                root / "harness.config.json",
                base_config(
                    {
                        "verify": {
                            "full": [
                                {
                                    "name": "bad-probe",
                                    "cmd": "printf 'ok\\n'",
                                    "optionalInLocal": True,
                                    "probeCmd": "{{PROBE_CMD}}",
                                }
                            ]
                        }
                    }
                ),
            )
            ph_res = run_inproc(VERIFY_FULL, root, [], {"CI": ""})
            self.assertEqual(ph_res.returncode, 1)
            self.assertIn("probeCmd に未置換のプレースホルダ", ph_res.stderr)
        finally:
            cleanup_workspace(root)


if __name__ == "__main__":
    unittest.main()
