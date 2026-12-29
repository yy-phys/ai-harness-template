from __future__ import annotations

import json
import sys
import unittest

sys.dont_write_bytecode = True

from helpers import (
    CHECK_HARNESS,
    REPO_ROOT,
    base_config,
    cleanup_workspace,
    make_workspace,
    read_metrics,
    run_git,
    run_inproc,
    run_py,
    write_json,
)


class TestSddTraceAudit(unittest.TestCase):
    def test_sdd_validates_specs_regexes_exempt_and_skip(self) -> None:
        root = make_workspace(
            {
                "harness.config.json": json.dumps(
                    base_config(
                        {
                            "sdd": {
                                "unitTestRegex": r"_test\.rs$",
                                "e2eTestRegex": r"\.e2e\.ts$",
                                "e2eExemptSlices": ["calc-core"],
                            }
                        }
                    )
                ),
                "docs/PRODUCT_SPEC.md": "# Product\n- Cross-cutting invariants\n",
                "src/features/tasks/SPEC.md": "# Feature: tasks\n- ok\n",
                "src/features/tasks/tasks_test.rs": "// unit\n",
                "src/features/tasks/tasks.e2e.ts": "// e2e\n",
                "src/features/calc-core/SPEC.md": "# Feature: calc-core\n- pure\n",
                "src/features/calc-core/calc_test.rs": "// unit\n",
            }
        )
        try:
            ok = run_py(CHECK_HARNESS, root, ["--only=sdd"])
            self.assertEqual(ok.returncode, 0, ok.stderr)

            (root / "src/features/tasks/tasks.e2e.ts").unlink()
            fail_e2e = run_inproc(CHECK_HARNESS, root, ["--only=sdd"])
            self.assertEqual(fail_e2e.returncode, 1)
            self.assertIn("src/features/tasks に外部境界E2Eテストがありません", fail_e2e.stderr)

            # requireE2eTest: false (e.g. pure library / cli-tool option) passes without E2E files
            write_json(
                root / "harness.config.json",
                base_config(
                    {
                        "profile": "cli-tool",
                        "sdd": {"unitTestRegex": r"_test\.rs$", "requireE2eTest": False},
                    }
                ),
            )
            self.assertEqual(run_inproc(CHECK_HARNESS, root, ["--only=sdd"]).returncode, 0)

            (root / "docs/PRODUCT_SPEC.md").unlink()
            miss_spec = run_inproc(CHECK_HARNESS, root, ["--only=sdd"])
            self.assertEqual(miss_spec.returncode, 1)
            self.assertIn("docs/PRODUCT_SPEC.md が存在しません", miss_spec.stderr)

            (root / "docs/PRODUCT_SPEC.md").write_text("# Product\n- ok\n", encoding="utf-8")
            cleanup_workspace(root / "src/features/tasks")
            cleanup_workspace(root / "src/features/calc-core")
            skip_res = run_inproc(CHECK_HARNESS, root, ["--only=sdd"])
            self.assertEqual(skip_res.returncode, 0, skip_res.stderr)
            self.assertIn("[SKIP] sdd:", skip_res.stdout)
        finally:
            cleanup_workspace(root)

    def test_sdd_and_trace_support_separated_test_dirs_and_ignore_dotfiles(self) -> None:
        root = make_workspace(
            {
                "harness.config.json": json.dumps(
                    base_config(
                        {
                            "boundary": {"sliceDir": "lib/features", "publicApiFiles": ["feature.dart"]},
                            "sdd": {
                                "unitTestDir": "test/features",
                                "e2eTestDir": "e2e/features",
                                "unitTestRegex": r"_test\.dart$",
                                "e2eTestRegex": r"_e2e\.py$",
                            },
                            "trace": {"enabled": True},
                        }
                    )
                ),
                "docs/PRODUCT_SPEC.md": "# Product\n- rules\n",
                "lib/features/player/SPEC.md": "# Player\n- [ ] AC-01: move\n- [ ] AC-02: render\n",
                "lib/features/player/feature.dart": "void move() {}\n",
                "lib/features/player/.dart_tool/fake_test.dart": "// AC-99 must be ignored\n",
                "test/features/player/player_test.dart": "// AC-01\nvoid main() {}\n",
                "e2e/features/player/player_e2e.py": "# AC-02\ndef test_render(): pass\n",
            }
        )
        try:
            ok = run_inproc(CHECK_HARNESS, root, ["--only=sdd,trace"])
            self.assertEqual(ok.returncode, 0, ok.stderr)

            (root / "test/features/player/player_test.dart").write_text("// AC-99 orphan\n", encoding="utf-8")
            fail = run_inproc(CHECK_HARNESS, root, ["--only=trace"])
            self.assertEqual(fail.returncode, 1)
            self.assertIn("受け入れ基準 'AC-01' を検証するテストがありません", fail.stderr)
            self.assertIn("存在しない受け入れ基準 ID 'AC-99'", fail.stderr)
        finally:
            cleanup_workspace(root)

    def test_migration_safety_blocks_destructive_ddl_and_audits_allows(self) -> None:
        root = make_workspace({"harness.config.json": json.dumps(base_config())})
        try:
            skip = run_inproc(CHECK_HARNESS, root, ["--only=migration-safety"])
            self.assertEqual(skip.returncode, 0, skip.stderr)
            self.assertIn("[SKIP] migration-safety:", skip.stdout)

            mig = root / "migrations/0002_update.sql"
            mig.parent.mkdir(parents=True, exist_ok=True)
            mig.write_text(
                "\n".join(
                    [
                        "-- DROP TABLE ignored_comment;",
                        "CREATE TABLE tasks (id TEXT PRIMARY KEY, title TEXT NOT NULL);",
                        "INSERT INTO audit_log (note) VALUES ('DROP TABLE users; TRUNCATE tasks;');",
                        "ALTER TABLE tasks ADD COLUMN status TEXT NOT NULL DEFAULT 'todo';",
                        "-- harness-allow: 参照削除リリース完了後の旧カラム削除フェーズ2",
                        "ALTER TABLE tasks DROP COLUMN legacy_flag;",
                    ]
                ),
                encoding="utf-8",
            )
            ok = run_inproc(CHECK_HARNESS, root, ["--only=migration-safety"])
            self.assertEqual(ok.returncode, 0, ok.stderr)
            self.assertIn("[INFO] harness-allow 検出 (1件)", ok.stdout)

            mig.write_text(
                "\n".join(
                    [
                        "ALTER TABLE tasks\n  ADD COLUMN tenant_id TEXT NOT NULL;",
                        "ALTER TABLE tasks DROP COLUMN title;",
                        "TRUNCATE TABLE tasks;",
                        "DROP TABLE tasks;",
                    ]
                ),
                encoding="utf-8",
            )
            fail = run_inproc(CHECK_HARNESS, root, ["--only=migration-safety"])
            self.assertEqual(fail.returncode, 1)
            self.assertIn("後方互換性のない NOT NULL カラム追加（DEFAULT 未指定）", fail.stderr)
            self.assertIn("破壊的DDL (DROP COLUMN)", fail.stderr)
            self.assertIn("データ全削除DDL (TRUNCATE)", fail.stderr)
            self.assertIn("破壊的DDL (DROP TABLE)", fail.stderr)

            # Custom directory is ignored under defaults and checked when configured in migrationSafety.dirs
            mig.unlink()
            custom_mig = root / "db/custom_migrations/0001_bad.sql"
            custom_mig.parent.mkdir(parents=True, exist_ok=True)
            custom_mig.write_text("DROP TABLE x;\n", encoding="utf-8")
            default_skip = run_inproc(CHECK_HARNESS, root, ["--only=migration-safety"])
            self.assertEqual(default_skip.returncode, 0, default_skip.stderr)
            self.assertIn("[SKIP] migration-safety:", default_skip.stdout)

            write_json(
                root / "harness.config.json",
                base_config({"migrationSafety": {"enabled": True, "dirs": ["db/custom_migrations"]}}),
            )
            custom_fail = run_inproc(CHECK_HARNESS, root, ["--only=migration-safety"])
            self.assertEqual(custom_fail.returncode, 1)
            self.assertIn("db/custom_migrations/0001_bad.sql:1: 破壊的DDL (DROP TABLE)", custom_fail.stderr)
        finally:
            cleanup_workspace(root)

    def test_allow_stage_scans_source_files_across_languages(self) -> None:
        root = make_workspace(
            {
                "harness.config.json": json.dumps(
                    base_config({"fitness": {"enabled": True, "extraDirs": ["src/server"]}})
                ),
                "docs/PRODUCT_SPEC.md": "# Product\n",
                "src/features/tasks/SPEC.md": "# harness-allow: markdown must be ignored\n",
                "src/features/tasks/tasks.ts": "\n".join(
                    [
                        "// Note: avoid harness-allow in docs",
                        'const url = "https://harness-allow:foo";',
                        "export const stub = 1; // harness-allow: 外部決済APIの境界スタブ",
                    ]
                ),
                "src/shared/helper.py": "# harness-allow: legacy api fallback\n",
                "src/app/theme.css": "/* harness-allow: token override */\n",
                "src/server/db.sql": "-- harness-allow: sql handled by migration-safety\n",
            }
        )
        try:
            ok = run_inproc(CHECK_HARNESS, root, ["--only=allow"])
            self.assertEqual(ok.returncode, 0, ok.stderr)
            self.assertIn("[INFO] harness-allow 検出 (3件)", ok.stdout)
            self.assertIn("src/features/tasks/tasks.ts:3 - 外部決済APIの境界スタブ", ok.stdout)
            self.assertIn("src/shared/helper.py:1 - legacy api fallback", ok.stdout)
            self.assertIn("src/app/theme.css:1 - token override", ok.stdout)
            self.assertEqual(read_metrics(root)[-1]["allowCount"], 3)

            (root / "src/server/short.ts").write_text("export const x = 1; // harness-allow: ok\n", encoding="utf-8")
            short = run_inproc(CHECK_HARNESS, root, ["--only=allow"])
            self.assertEqual(short.returncode, 1)
            self.assertIn("src/server/short.ts:1: harness-allow の理由が不足しています", short.stderr)

            (root / "src/server/short.ts").write_text("export const x = 1; // harness-allow\n", encoding="utf-8")
            empty = run_inproc(CHECK_HARNESS, root, ["--only=allow"])
            self.assertEqual(empty.returncode, 1)
            self.assertIn("src/server/short.ts:1: harness-allow の理由が不足しています", empty.stderr)
        finally:
            cleanup_workspace(root)

    def test_custom_stage_skips_passes_and_fails(self) -> None:
        root = make_workspace({"harness.config.json": json.dumps(base_config({"customChecks": []}))})
        try:
            skip = run_inproc(CHECK_HARNESS, root, ["--only=custom"])
            self.assertEqual(skip.returncode, 0, skip.stderr)
            self.assertIn("[SKIP] custom", skip.stdout)

            write_json(
                root / "harness.config.json",
                base_config(
                    {
                        "customChecks": [
                            {
                                "name": "fail-check",
                                "cmd": "printf 'raw button\\n' >&2; exit 1",
                            }
                        ]
                    }
                ),
            )
            fail = run_inproc(CHECK_HARNESS, root, ["--only=custom"])
            self.assertEqual(fail.returncode, 1)
            self.assertIn("customCheck 'fail-check' が失敗しました", fail.stderr)
            self.assertIn("raw button", fail.stderr)
        finally:
            cleanup_workspace(root)

    def test_example_code_migrations_custom_check(self) -> None:
        example_script = REPO_ROOT / "docs" / "examples" / "check_code_migrations.py"
        root = make_workspace(
            {
                "harness.config.json": json.dumps(
                    base_config(
                        {
                            "customChecks": [
                                {
                                    "name": "code-migrations",
                                    "cmd": f"{sys.executable} -B {example_script}",
                                }
                            ]
                        }
                    )
                )
            }
        )
        try:
            skip = run_py(example_script, root)
            self.assertEqual(skip.returncode, 0, skip.stderr)
            self.assertIn("[SKIP] code-migrations", skip.stdout)

            mig = root / "db/migrations/0001_init.py"
            mig.parent.mkdir(parents=True, exist_ok=True)
            mig.write_text(
                "\n".join(
                    [
                        "# op.drop_table('ignored_comment')",
                        "op.add_column('tasks', sa.Column('note', sa.Text()))",
                        "# harness-allow: 旧カラム参照廃止完了後の削除フェーズ",
                        "op.drop_column('tasks', 'legacy')",
                    ]
                ),
                encoding="utf-8",
            )
            ok = run_inproc(CHECK_HARNESS, root, ["--only=custom"])
            self.assertEqual(ok.returncode, 0, ok.stderr)

            mig.write_text("op.drop_table('users')\n", encoding="utf-8")
            fail = run_inproc(CHECK_HARNESS, root, ["--only=custom"])
            self.assertEqual(fail.returncode, 1)
            self.assertIn("破壊的ORM操作 (テーブル削除)", fail.stderr)

            mig.write_text("op.drop_column('users', 'old')  # harness-allow: ok\n", encoding="utf-8")
            short_allow = run_inproc(CHECK_HARNESS, root, ["--only=custom"])
            self.assertEqual(short_allow.returncode, 1)
            self.assertIn("harness-allow の理由が不足しています", short_allow.stderr)

            # --dirs selects a custom migration output directory
            mig.unlink()
            custom_orm = root / "db/custom_orm/0001_bad.py"
            custom_orm.parent.mkdir(parents=True, exist_ok=True)
            custom_orm.write_text("op.drop_table('legacy')\n", encoding="utf-8")
            custom_dir_fail = run_py(example_script, root, ["--dirs=db/custom_orm"])
            self.assertEqual(custom_dir_fail.returncode, 1)
            self.assertIn("db/custom_orm/0001_bad.py:1: 破壊的ORM操作 (テーブル削除)", custom_dir_fail.stderr)
        finally:
            cleanup_workspace(root)

    def test_migration_immutability_blocks_modify_and_delete(self) -> None:
        root = make_workspace(
            {
                "harness.config.json": json.dumps(base_config()),
                "migrations/0001_init.sql": "CREATE TABLE items (id INT PRIMARY KEY);\n",
            }
        )
        try:
            self.assertEqual(run_git(root, ["init", "-b", "main"]).returncode, 0)
            self.assertEqual(run_git(root, ["add", "-A"]).returncode, 0)
            self.assertEqual(run_git(root, ["commit", "-m", "init"]).returncode, 0)

            mig = root / "migrations/0001_init.sql"
            mig.write_text("CREATE TABLE items (id INT PRIMARY KEY, name TEXT);\n", encoding="utf-8")
            mod_fail = run_inproc(CHECK_HARNESS, root, ["--only=migration-safety"])
            self.assertEqual(mod_fail.returncode, 1)
            self.assertIn("確定済みマイグレーションファイルが改変されています", mod_fail.stderr)

            mig.write_text("-- harness-allow: ok\nCREATE TABLE items (id INT PRIMARY KEY, name TEXT);\n", encoding="utf-8")
            short_fail = run_inproc(CHECK_HARNESS, root, ["--only=migration-safety"])
            self.assertEqual(short_fail.returncode, 1)
            self.assertIn("harness-allow の理由が不足しています", short_fail.stderr)

            mig.write_text(
                "-- harness-allow: 人間承認済みの初期スキーマ修正\nCREATE TABLE items (id INT PRIMARY KEY, name TEXT);\n",
                encoding="utf-8",
            )
            allow_ok = run_inproc(CHECK_HARNESS, root, ["--only=migration-safety"])
            self.assertEqual(allow_ok.returncode, 0, allow_ok.stderr)
            self.assertIn("[INFO] harness-allow 検出 (1件)", allow_ok.stdout)

            mig.unlink()
            del_fail = run_inproc(CHECK_HARNESS, root, ["--only=migration-safety"])
            self.assertEqual(del_fail.returncode, 1)
            self.assertIn("確定済みマイグレーションファイルが削除されています", del_fail.stderr)

            write_json(
                root / "harness.config.json",
                base_config({"migrationSafety": {"enabled": True, "checkImmutability": False}}),
            )
            opt_out = run_inproc(CHECK_HARNESS, root, ["--only=migration-safety"])
            self.assertEqual(opt_out.returncode, 0, opt_out.stderr)
            self.assertIn("[SKIP] migration-safety:", opt_out.stdout)
        finally:
            cleanup_workspace(root)

    def test_trace_extra_test_dirs_qualified_unique_ambiguous_and_orphan(self) -> None:
        root = make_workspace(
            {
                "harness.config.json": json.dumps(
                    base_config(
                        {
                            "trace": {"enabled": True, "extraTestDirs": ["tests/integration"]},
                            "sdd": {"unitTestRegex": r"_test\.py$", "e2eTestRegex": r"_e2e_test\.py$"},
                        }
                    )
                ),
                "docs/PRODUCT_SPEC.md": "# Product\n",
                "src/features/alpha/SPEC.md": "# Alpha\n- AC-01: shared id\n- AC-02: unique alpha\n",
                "src/features/beta/SPEC.md": "# Beta\n- AC-01: shared id\n- AC-03: unique beta\n",
                "tests/integration/cross_e2e_test.py": (
                    "# alpha:AC-01 and beta/AC-01 and AC-02\n"
                    "# ambiguous bare AC-01 must not double-count alone\n"
                ),
            }
        )
        try:
            miss_beta = run_inproc(CHECK_HARNESS, root, ["--only=trace"])
            self.assertEqual(miss_beta.returncode, 1)
            self.assertIn("src/features/beta/SPEC.md の受け入れ基準 'AC-03'", miss_beta.stderr)
            self.assertNotIn("'AC-01'", miss_beta.stderr)
            self.assertNotIn("'AC-02'", miss_beta.stderr)

            # Ambiguous unqualified AC-01 alone does NOT cover alpha or beta
            (root / "tests/integration/cross_e2e_test.py").write_text("# AC-01 AC-02 AC-03\n", encoding="utf-8")
            ambig = run_inproc(CHECK_HARNESS, root, ["--only=trace"])
            self.assertEqual(ambig.returncode, 1)
            self.assertIn("src/features/alpha/SPEC.md の受け入れ基準 'AC-01'", ambig.stderr)
            self.assertIn("src/features/beta/SPEC.md の受け入れ基準 'AC-01'", ambig.stderr)

            # Qualified + unique orphan checks
            (root / "tests/integration/cross_e2e_test.py").write_text(
                "# alpha:AC-01 beta/AC-01 AC-02 AC-03 alpha:AC-99 AC-88\n", encoding="utf-8"
            )
            orphan = run_inproc(CHECK_HARNESS, root, ["--only=trace"])
            self.assertEqual(orphan.returncode, 1)
            self.assertIn("存在しない受け入れ基準 ID 'AC-99'", orphan.stderr)
            self.assertIn("存在しない受け入れ基準 ID 'AC-88'", orphan.stderr)
        finally:
            cleanup_workspace(root)


    def test_sdd_ignores_leftover_empty_or_ignored_only_slice_dirs(self) -> None:
        root = make_workspace(
            {
                "harness.config.json": json.dumps(base_config()),
                "docs/PRODUCT_SPEC.md": "# Product\n",
                "src/features/tasks/SPEC.md": "# Tasks\n",
                "src/features/tasks/index.ts": "export const ok = 1;\n",
                "src/features/tasks/tasks.test.ts": "// unit\n",
                "src/features/tasks/tasks.e2e.ts": "// e2e\n",
                "src/features/stale_cache/__pycache__/mod.cpython-312.pyc": "bin",
                "src/features/stale_dot/.DS_Store": "meta",
            }
        )
        try:
            (root / "src/features/stale_empty/nested").mkdir(parents=True, exist_ok=True)
            ok_res = run_inproc(CHECK_HARNESS, root, ["--only=sdd"])
            self.assertEqual(ok_res.returncode, 0, ok_res.stderr)

            # Adding a real file activates SDD validation immediately
            (root / "src/features/stale_cache/service.py").write_text("x = 1\n", encoding="utf-8")
            fail_res = run_inproc(CHECK_HARNESS, root, ["--only=sdd"])
            self.assertEqual(fail_res.returncode, 1)
            self.assertIn("src/features/stale_cache/SPEC.md が存在しません", fail_res.stderr)
        finally:
            cleanup_workspace(root)


if __name__ == "__main__":
    unittest.main()
