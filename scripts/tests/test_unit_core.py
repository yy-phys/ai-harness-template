from __future__ import annotations

from unittest.mock import patch
import os
import sys
import unittest

sys.dont_write_bytecode = True

from helpers import SCRIPTS_DIR, base_config, cleanup_workspace, make_workspace

if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import re
from harness.common import (
    DEFAULT_E2E_TEST_REGEX,
    DEFAULT_UNIT_TEST_REGEX,
    check_allow_directive,
    is_harness_meta_path,
    should_skip_step_for_env,
)
from harness.config import get_profile, get_profiles, has_profile, validate_config, validate_profile_value
from harness.protected_paths import CORE_PROTECTED_PATHS, PROJECT_CONFIG_PATHS, filter_protected, matches_pattern
from harness.review_surface import ALLOW_ADD_RE, classify_changes
from harness.stages_audit import strip_sql_comments_and_strings


class TestUnitCore(unittest.TestCase):
    def test_profile_validation_and_helpers(self) -> None:
        self.assertIsNone(validate_profile_value("web-ui"))
        self.assertIsNone(validate_profile_value("{{PROJECT_PROFILE}}", is_init_required=True))
        self.assertIsNotNone(validate_profile_value("{{PROJECT_PROFILE}}", is_init_required=False))
        self.assertIsNone(validate_profile_value(["web-ui", "backend-api"]))
        self.assertIsNotNone(validate_profile_value([]))
        self.assertIsNotNone(validate_profile_value(["web-ui", "web-ui"]))
        self.assertIsNotNone(validate_profile_value(["web-ui", "desktop"]))
        self.assertIsNotNone(validate_profile_value(123))

        cfg_multi = {"profile": ["backend-api", "cli-tool"]}
        self.assertEqual(get_profiles(cfg_multi), ("backend-api", "cli-tool"))
        self.assertEqual(get_profile(cfg_multi), "backend-api")
        self.assertTrue(has_profile(cfg_multi, "cli-tool"))
        self.assertFalse(has_profile(cfg_multi, "web-ui"))

        cfg_single = {"profile": "cli-tool"}
        self.assertEqual(get_profiles(cfg_single), ("cli-tool",))
        self.assertEqual(get_profile(cfg_single), "cli-tool")

    def test_config_regex_validation_fail_closed(self) -> None:
        bad = base_config(
            {
                "sdd": {"unitTestRegex": r"[unclosed", "e2eTestRegex": r"(bad"},
                "trace": {"enabled": True, "acPattern": r"*invalid"},
            }
        )
        violations = validate_config(bad)
        msgs = "\n".join(v["msg"] for v in violations)
        self.assertIn("sdd.unitTestRegex", msgs)
        self.assertIn("sdd.e2eTestRegex", msgs)
        self.assertIn("trace.acPattern", msgs)

        placeholders = base_config(
            {
                "sdd": {"unitTestRegex": "{{UNIT_TEST_REGEX}}", "e2eTestRegex": "{{E2E_TEST_REGEX}}"},
                "trace": {"enabled": True, "acPattern": "AC-\\d{2,}"},
            }
        )
        self.assertEqual(validate_config(placeholders), [])

    def test_protected_paths_matching_and_filtering(self) -> None:
        self.assertTrue(matches_pattern("./scripts/harness/sub/mod.py", "scripts/harness/*"))
        self.assertTrue(matches_pattern("scripts\\tests\\test_a.py", "scripts/tests/*"))
        self.assertFalse(matches_pattern("scripts/project-checks/custom.py", "scripts/harness/*"))
        self.assertFalse(matches_pattern(".agents/skills/my-project-skill/SKILL.md", CORE_PROTECTED_PATHS[1]))

        sample = [
            ".ai-rules/00-core-immutable.md",
            ".agents/skills/my-project/SKILL.md",
            "scripts/harness/protected_paths.py",
            ".github/workflows/harness-guard.yml",
            ".github/workflows/ci.yml",
            "scripts/project-checks/check_ui.py",
            "src/features/tasks/index.ts",
        ]
        self.assertEqual(
            filter_protected(sample, "core"),
            [
                ".ai-rules/00-core-immutable.md",
                "scripts/harness/protected_paths.py",
                ".github/workflows/harness-guard.yml",
            ],
        )
        self.assertEqual(
            filter_protected(sample, "config"),
            [
                ".github/workflows/ci.yml",
                "scripts/project-checks/check_ui.py",
            ],
        )
        self.assertIn(".github/workflows/ci.yml", PROJECT_CONFIG_PATHS)
        with self.assertRaises(ValueError):
            filter_protected(sample, "unknown")

    def test_classify_changes_edge_cases(self) -> None:
        root = make_workspace(
            {
                "apps/web/features/tasks/SPEC.md": "# tasks\n",
                "apps/admin/features/audit/SPEC.md": "# audit\n",
            }
        )
        try:
            cfg = base_config(
                {
                    "boundary": {
                        "sliceDir": None,
                        "sliceDirs": ["apps/web/features", "apps/admin/features"],
                        "slicePathPatterns": ["templates/{slice}.html"],
                    },
                    "verify": {"fullTriggerPaths": ["security/rbac"], "task": [], "full": []},
                }
            )
            full_reasons, slices = classify_changes(
                root,
                [
                    "apps/web/features/deleted-slice/internal.ts",
                    "apps/web/features/tasks/internal.ts",
                    "apps/web/features/tasks/index.ts",
                    "templates/audit.html",
                    "templates/unregistered.html",
                    "security/rbac/policy.py",
                    ".github/workflows/harness-guard.yml",
                    "docs/random.md",
                ],
                cfg,
            )
            self.assertEqual(slices, ["audit", "tasks"])
            self.assertEqual(
                full_reasons,
                ["apps/web/features/tasks/index.ts", "security/rbac/policy.py", ".github/workflows/harness-guard.yml"],
            )

            # Updating only 20-project-mutable.md + synced AGENTS.md does not escalate to verify:full
            mut_reasons, _ = classify_changes(root, [".ai-rules/20-project-mutable.md", "AGENTS.md"], cfg)
            self.assertEqual(mut_reasons, [])
            # Updating 10-project-config.md + AGENTS.md or AGENTS.md alone still escalates
            cfg_reasons, _ = classify_changes(root, [".ai-rules/10-project-config.md", "AGENTS.md"], cfg)
            self.assertEqual(cfg_reasons, [".ai-rules/10-project-config.md", "AGENTS.md"])
            direct_agents, _ = classify_changes(root, ["AGENTS.md"], cfg)
            self.assertEqual(direct_agents, ["AGENTS.md"])

            # Language-agnostic default test regexes
            u_re = re.compile(DEFAULT_UNIT_TEST_REGEX)
            e_re = re.compile(DEFAULT_E2E_TEST_REGEX)
            for name in ("tasks_test.py", "tasks_test.go", "tasks.test.ts", "tasks.spec.tsx", "tasks_spec.rb", "TasksTest.java", "TasksTests.cs"):
                self.assertIsNotNone(u_re.search(name), name)
                self.assertIsNone(e_re.search(name), name)
            for name in ("tasks_e2e_test.py", "tasks.e2e.ts", "tasks_e2e.go", "TasksE2eTest.java"):
                self.assertIsNotNone(e_re.search(name), name)
            for non_test in ("index.ts", "service.py", "contest.go", "latest.ts", "SPEC.md"):
                self.assertIsNone(u_re.search(non_test), non_test)
                self.assertIsNone(e_re.search(non_test), non_test)
        finally:
            cleanup_workspace(root)

    def test_sql_strip_allow_directive_and_diff_allow_regex(self) -> None:
        sql = "-- DROP TABLE a;\n/* TRUNCATE b; */\nINSERT INTO t VALUES ('DROP TABLE ''c'';');\nDROP TABLE real;"
        stripped = strip_sql_comments_and_strings(sql)
        self.assertNotIn("a;", stripped)
        self.assertNotIn("TRUNCATE", stripped)
        self.assertNotIn("c", stripped)
        self.assertIn("DROP TABLE real;", stripped)

        self.assertTrue(
            check_allow_directive(["-- harness-allow: approved drop", "DROP TABLE old;"], [1])["allowed"]
        )
        self.assertTrue(check_allow_directive(["// harness-allow: ok", "x()"], [1])["invalidReason"])
        self.assertFalse(check_allow_directive(["// harness-allow: ok", "x()"], [1])["allowed"])

        self.assertIsNotNone(ALLOW_ADD_RE.search("+// harness-allow: stubbed api"))
        self.assertIsNotNone(ALLOW_ADD_RE.search("+/* harness-allow: css override */"))
        self.assertIsNotNone(ALLOW_ADD_RE.search("+# harness-allow: legacy path"))
        self.assertIsNotNone(ALLOW_ADD_RE.search("+-- harness-allow: backfill done"))
        self.assertIsNone(ALLOW_ADD_RE.search("+++ b/src/file.ts"))
        self.assertIsNone(ALLOW_ADD_RE.search("-// harness-allow: removed"))

    def test_harness_meta_path_and_env_step_skip_flags(self) -> None:
        self.assertTrue(is_harness_meta_path("harness.config.json"))
        self.assertTrue(is_harness_meta_path("AGENTS.md"))
        self.assertTrue(is_harness_meta_path(".ai-rules/10-project-config.md"))
        self.assertTrue(is_harness_meta_path("scripts/project-checks/check_x.py"))
        self.assertTrue(is_harness_meta_path(".github/workflows/ci.yml"))
        self.assertFalse(is_harness_meta_path("src/shared/util.ts"))
        self.assertFalse(is_harness_meta_path("manifest.toml"))

        with patch.dict(os.environ, {"CI": ""}, clear=False):
            self.assertEqual(should_skip_step_for_env({"ciOnly": True}, "echo hi"), "ciOnly")
            skip_missing = should_skip_step_for_env(
                {"optionalInLocal": True}, "FOO=1 env definitely-missing-harness-bin-xyz --flag"
            )
            self.assertIsNotNone(skip_missing)
            self.assertIn("definitely-missing-harness-bin-xyz", skip_missing or "")
            self.assertIsNone(should_skip_step_for_env({"optionalInLocal": True}, "python3 --version"))
            self.assertIsNone(should_skip_step_for_env({"optionalInLocal": True}, "test -z ''"))
            probe_fail = should_skip_step_for_env(
                {
                    "optionalInLocal": True,
                    "probeCmd": f"{sys.executable} -c \"raise SystemExit(1)\"",
                },
                "python3 --version",
            )
            self.assertEqual(probe_fail, "optionalInLocal: probeCmd 失敗")
            probe_ok = should_skip_step_for_env(
                {
                    "optionalInLocal": True,
                    "probeCmd": f"{sys.executable} -c \"raise SystemExit(0)\"",
                },
                "definitely-missing-harness-bin-xyz",
            )
            self.assertIsNone(probe_ok)

        with patch.dict(os.environ, {"CI": "true"}, clear=False):
            self.assertIsNone(should_skip_step_for_env({"ciOnly": True}, "echo hi"))
            self.assertIsNone(
                should_skip_step_for_env({"optionalInLocal": True}, "definitely-missing-harness-bin-xyz")
            )
            self.assertIsNone(
                should_skip_step_for_env(
                    {
                        "optionalInLocal": True,
                        "probeCmd": f"{sys.executable} -c \"raise SystemExit(1)\"",
                    },
                    "python3 --version",
                )
            )


if __name__ == "__main__":
    unittest.main()
