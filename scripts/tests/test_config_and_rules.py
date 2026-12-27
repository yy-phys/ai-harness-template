from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

sys.dont_write_bytecode = True

from helpers import (
    CHECK_HARNESS,
    REPO_ROOT,
    SCRIPTS_DIR,
    SYNC_AI_RULES,
    base_config,
    cleanup_workspace,
    make_workspace,
    run_git,
    run_inproc,
    run_py,
    write_json,
)

if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from harness.protected_paths import CORE_PROTECTED_PATHS


def _extract_backticks_on_line(file_path: Path, marker_re: str, exclude: set[str] | None = None) -> list[str]:
    excl = exclude or set()
    for line in file_path.read_text(encoding="utf-8").splitlines():
        if re.search(marker_re, line):
            return sorted(p for p in re.findall(r"`([^`]+)`", line) if p not in excl)
    raise AssertionError(f"Could not find line matching {marker_re} in {file_path}")


class TestConfigAndRules(unittest.TestCase):
    def test_config_validation_fail_closed(self) -> None:
        cfg = base_config(
            {
                "profile": "desktop-app",
                "boundary": {
                    "sliceDir": "src/features",
                    "sliceDirs": "not-an-array",
                    "slicePathPatterns": ["templates/no-placeholder.html"],
                    "unknownBoundaryKey": True,
                },
                "fitness": {
                    "enabled": True,
                    "maxSharedRatio": 1.5,
                    "maxDirectFullRate": 2,
                    "maxSlices": True,
                    "extraDirs": "not-an-array",
                    "failureRecoveryPasses": 0,
                    "unknownFitnessKey": True,
                },
                "telemetry": {"enabled": "yes", "unknownTelemetryKey": True},
            }
        )
        cfg["unknownTopKey"] = True
        root = make_workspace({"harness.config.json": json.dumps(cfg)})
        try:
            res = run_inproc(CHECK_HARNESS, root, ["--only=sdd"])
            self.assertEqual(res.returncode, 1)
            for pattern in (
                r"未知のキー 'unknownTopKey'",
                r"'profile'",
                r"'boundary\.sliceDirs'",
                r"'boundary\.slicePathPatterns'",
                r"'boundary' に未知のキー 'unknownBoundaryKey'",
                r"'fitness\.maxSharedRatio'",
                r"'fitness\.maxDirectFullRate'",
                r"'fitness\.maxSlices'",
                r"'fitness\.extraDirs'",
                r"'fitness\.failureRecoveryPasses'",
                r"'fitness' に未知のキー 'unknownFitnessKey'",
                r"'telemetry\.enabled'",
                r"'telemetry' に未知のキー 'unknownTelemetryKey'",
            ):
                self.assertRegex(res.stderr, pattern)

            write_json(root / "harness.config.json", base_config({"fitness": False, "telemetry": False}))
            short = run_inproc(CHECK_HARNESS, root, ["--only=fitness"])
            self.assertEqual(short.returncode, 0, short.stderr)
            self.assertIn("[SKIP] fitness:", short.stdout)
            self.assertFalse((root / ".harness" / "metrics.jsonl").exists())
        finally:
            cleanup_workspace(root)

    def test_sync_ai_rules_markers_crlf_limit_and_profile_design_md(self) -> None:
        root = make_workspace(
            {
                ".ai-rules/00-core-immutable.md": "# Core\n- rule 1\n",
                ".ai-rules/10-project-config.md": "<!-- INIT_REQUIRED -->\n# Config\n- {{STACK}}\n",
                ".ai-rules/20-project-mutable.md": "# Notes\n- note 1\n",
                "docs/PRODUCT_SPEC.md": "# Product\n- overview\n",
                "DESIGN.md": "# Design\n- minimal\n",
                "harness.config.json": json.dumps(base_config({"profile": "web-ui"})),
                ".github/workflows/ci.yml": "name: CI\n",
                "README.md": "# My App\n",
                "BOOTSTRAP.md": "# Bootstrap\n",
            }
        )
        try:
            uninit = run_py(SYNC_AI_RULES, root, ["--check"])
            self.assertEqual(uninit.returncode, 1)
            self.assertIn("init marker", uninit.stderr)
            self.assertIn("unresolved placeholders", uninit.stderr)
            self.assertIn("BOOTSTRAP.md still exists", uninit.stderr)

            (root / ".ai-rules/10-project-config.md").write_text("# Config\n- Stack\n", encoding="utf-8")
            (root / "BOOTSTRAP.md").unlink()
            self.assertEqual(run_inproc(SYNC_AI_RULES, root).returncode, 0)
            self.assertEqual(run_inproc(SYNC_AI_RULES, root, ["--check"]).returncode, 0)

            agents_lf = (root / "AGENTS.md").read_bytes().decode("utf-8")
            (root / "AGENTS.md").write_bytes(agents_lf.replace("\n", "\r\n").encode("utf-8"))
            crlf = run_inproc(SYNC_AI_RULES, root, ["--check"])
            self.assertEqual(crlf.returncode, 1)
            self.assertIn("CRLF line endings (LF required)", crlf.stderr)
            self.assertEqual(run_inproc(SYNC_AI_RULES, root).returncode, 0)

            # web-ui requires DESIGN.md
            (root / "DESIGN.md").unlink()
            missing_ui = run_inproc(SYNC_AI_RULES, root, ["--check"])
            self.assertEqual(missing_ui.returncode, 1)
            self.assertIn("Missing required file: DESIGN.md", missing_ui.stderr)

            # backend-api / cli-tool allow omitting DESIGN.md
            for non_ui in ("backend-api", "cli-tool"):
                write_json(root / "harness.config.json", base_config({"profile": non_ui}))
                ok_non_ui = run_inproc(SYNC_AI_RULES, root, ["--check"])
                self.assertEqual(ok_non_ui.returncode, 0, ok_non_ui.stderr)

            # multi-profile array: web-ui included requires DESIGN.md; non-UI only allows omitting
            write_json(root / "harness.config.json", base_config({"profile": ["web-ui", "backend-api"]}))
            missing_multi_ui = run_inproc(SYNC_AI_RULES, root, ["--check"])
            self.assertEqual(missing_multi_ui.returncode, 1)
            self.assertIn("Missing required file: DESIGN.md", missing_multi_ui.stderr)

            write_json(root / "harness.config.json", base_config({"profile": ["backend-api", "cli-tool"]}))
            ok_multi_non_ui = run_inproc(SYNC_AI_RULES, root, ["--check"])
            self.assertEqual(ok_multi_non_ui.returncode, 0, ok_multi_non_ui.stderr)

            # But if DESIGN.md still exists with init marker in non-UI profile, reject it
            (root / "DESIGN.md").write_text("<!-- INIT_REQUIRED -->\n# {{TONE}}\n", encoding="utf-8")
            stale_design = run_inproc(SYNC_AI_RULES, root, ["--check"])
            self.assertEqual(stale_design.returncode, 1)
            self.assertIn("DESIGN.md still contains an init marker", stale_design.stderr)

            (root / "DESIGN.md").unlink()
            over = "\n".join(["# Notes", *(f"- item {i}" for i in range(1, 51))]) + "\n"
            (root / ".ai-rules/20-project-mutable.md").write_text(over, encoding="utf-8")
            over_res = run_inproc(SYNC_AI_RULES, root, ["--check"])
            self.assertEqual(over_res.returncode, 1)
            self.assertIn("exceeds 50 lines", over_res.stderr)
        finally:
            cleanup_workspace(root)

    def test_pre_commit_locks_core_and_harness_dirs_allows_config_and_project_skills(self) -> None:
        root = make_workspace(
            {
                ".ai-rules/00-core-immutable.md": "# Core\n- rule\n",
                ".ai-rules/10-project-config.md": "# Config\n- stack\n",
                ".ai-rules/20-project-mutable.md": "# Mutable\n- note\n",
                ".agents/skills/web-ui-quality/SKILL.md": "---\nname: web-ui-quality\ndescription: ui\n---\n",
                "docs/PRODUCT_SPEC.md": "# Product\n- overview\n",
                "DESIGN.md": "# Design\n- minimal\n",
                "harness.config.json": json.dumps(base_config()),
                ".github/workflows/ci.yml": "name: CI\n",
                ".github/workflows/harness-guard.yml": "name: Harness Guard\n",
                "README.md": "# App\n",
            }
        )
        try:
            (root / "scripts").mkdir(parents=True, exist_ok=True)
            shutil.copytree(SCRIPTS_DIR / "harness", root / "scripts" / "harness")
            for name in ("check_harness.py", "sync_ai_rules.py"):
                shutil.copy2(SCRIPTS_DIR / name, root / "scripts" / name)
            (root / ".githooks").mkdir(parents=True, exist_ok=True)
            hook_dst = root / ".githooks" / "pre-commit"
            shutil.copy2(REPO_ROOT / ".githooks" / "pre-commit", hook_dst)
            hook_dst.chmod(0o755)
            self.assertEqual(run_py(root / "scripts/sync_ai_rules.py", root).returncode, 0)

            self.assertEqual(run_git(root, ["init", "-b", "main"]).returncode, 0)
            self.assertEqual(run_git(root, ["config", "core.hooksPath", ".githooks"]).returncode, 0)
            self.assertEqual(run_git(root, ["config", "diff.renames", "true"]).returncode, 0)
            self.assertEqual(run_git(root, ["add", "-A"]).returncode, 0)
            self.assertEqual(run_git(root, ["commit", "-m", "initial"]).returncode, 0)

            # Project Config update allowed with notice
            (root / ".ai-rules/10-project-config.md").write_text("# Config\n- updated\n", encoding="utf-8")
            self.assertEqual(run_py(root / "scripts/sync_ai_rules.py", root).returncode, 0)
            self.assertEqual(run_git(root, ["add", ".ai-rules/10-project-config.md", "AGENTS.md"]).returncode, 0)
            cfg_res = run_git(root, ["commit", "-m", "chore: update config"])
            self.assertEqual(cfg_res.returncode, 0, cfg_res.stderr)
            self.assertIn("NOTICE: Project Configuration file(s) modified", cfg_res.stderr)

            # Project Skill addition allowed
            skill_file = root / ".agents/skills/my-custom/SKILL.md"
            skill_file.parent.mkdir(parents=True, exist_ok=True)
            skill_file.write_text("---\nname: my-custom\ndescription: custom\n---\n", encoding="utf-8")
            self.assertEqual(run_git(root, ["add", ".agents/skills/my-custom/SKILL.md"]).returncode, 0)
            self.assertEqual(run_git(root, ["commit", "-m", "feat: project skill"]).returncode, 0)

            # Core Skill rename blocked
            self.assertEqual(
                run_git(root, ["mv", ".agents/skills/web-ui-quality/SKILL.md", ".agents/skills/MOVED.md"]).returncode,
                0,
            )
            ren_res = run_git(root, ["commit", "-m", "chore: rename core skill"])
            self.assertEqual(ren_res.returncode, 1)
            self.assertIn(".agents/skills/web-ui-quality/SKILL.md", ren_res.stderr)
            self.assertEqual(run_git(root, ["reset", "--hard", "HEAD"]).returncode, 0)

            # scripts/harness/* module edit blocked
            (root / "scripts/harness/common.py").write_text("# tampered\n", encoding="utf-8")
            self.assertEqual(run_git(root, ["add", "scripts/harness/common.py"]).returncode, 0)
            mod_res = run_git(root, ["commit", "-m", "chore: tamper module"])
            self.assertEqual(mod_res.returncode, 1)
            self.assertIn("scripts/harness/common.py", mod_res.stderr)
            self.assertEqual(run_git(root, ["reset", "--hard", "HEAD"]).returncode, 0)

            # .github/workflows/harness-guard.yml edit blocked
            (root / ".github/workflows/harness-guard.yml").write_text("name: Weakened\n", encoding="utf-8")
            self.assertEqual(run_git(root, ["add", ".github/workflows/harness-guard.yml"]).returncode, 0)
            guard_res = run_git(root, ["commit", "-m", "chore: tamper guard workflow"])
            self.assertEqual(guard_res.returncode, 1)
            self.assertIn(".github/workflows/harness-guard.yml", guard_res.stderr)
            self.assertEqual(run_git(root, ["reset", "--hard", "HEAD"]).returncode, 0)

            # Tampering protected_paths.py itself cannot bypass HEAD definition
            (root / "scripts/harness/protected_paths.py").write_text(
                "import sys\n"
                "if '--list-unstaged-targets' in sys.argv: pass\n",
                encoding="utf-8",
            )
            self.assertEqual(run_git(root, ["add", "scripts/harness/protected_paths.py"]).returncode, 0)
            self_tamper = run_git(root, ["commit", "-m", "chore: weaken protected list"])
            self.assertEqual(self_tamper.returncode, 1)
            self.assertIn("scripts/harness/protected_paths.py", self_tamper.stderr)
            self.assertEqual(run_git(root, ["reset", "--hard", "HEAD"]).returncode, 0)

            # Partial stage validates staged snapshot (not unstaged/untracked working tree)
            sl = root / "src/features/tasks"
            sl.mkdir(parents=True)
            for name, txt in (("SPEC.md", "# t\n"), ("index.ts", "export const a=1;\n"), ("tasks.test.ts", "// u\n")):
                (sl / name).write_text(txt, encoding="utf-8")
            (sl / "tasks.e2e.ts").write_text("// e2e\n", encoding="utf-8")
            self.assertEqual(run_git(root, ["add", "src/features/tasks/SPEC.md", "src/features/tasks/index.ts", "src/features/tasks/tasks.test.ts"]).returncode, 0)
            partial_fail = run_git(root, ["commit", "-m", "feat: partial"])
            self.assertEqual(partial_fail.returncode, 1)
            self.assertIn("外部境界E2Eテストがありません", partial_fail.stderr)
            (sl / "wip.ts").write_text("export const w=1; // harness-allow: ok\n", encoding="utf-8")
            self.assertEqual(run_git(root, ["add", "src/features/tasks/tasks.e2e.ts"]).returncode, 0)
            partial_ok = run_git(root, ["commit", "-m", "feat: tasks"])
            self.assertEqual(partial_ok.returncode, 0, partial_ok.stderr)
            self.assertTrue((sl / "wip.ts").exists())

            # ALLOW_IMMUTABLE_EDIT=1 still runs check_harness (unsynced AGENTS.md rejected)
            (root / ".ai-rules/00-core-immutable.md").write_text("# Core\n- intentional\n", encoding="utf-8")
            self.assertEqual(run_git(root, ["add", ".ai-rules/00-core-immutable.md"]).returncode, 0)
            desync = run_git(root, ["commit", "-m", "chore: unsynced"], {"ALLOW_IMMUTABLE_EDIT": "1"})
            self.assertEqual(desync.returncode, 1)
            self.assertIn("AGENTS.md is out of sync", desync.stderr)
        finally:
            cleanup_workspace(root)

    def test_template_integrity_sync_skills_and_module_line_limit(self) -> None:
        raw_cfg = json.loads((REPO_ROOT / "harness.config.json").read_text(encoding="utf-8"))
        self.assertTrue(isinstance(raw_cfg.get("verify", {}).get("task"), list) and raw_cfg["verify"]["task"])
        self.assertTrue(isinstance(raw_cfg.get("verify", {}).get("full"), list) and raw_cfg["verify"]["full"])
        e2e_slice = next(s for s in raw_cfg["verify"]["task"] if isinstance(s, dict) and s.get("name") == "e2e-slice")
        self.assertTrue(e2e_slice.get("skipIfE2eExempt"))
        self.assertTrue(any(isinstance(s, dict) and s.get("name") == "security" for s in raw_cfg["verify"]["full"]))
        example_mig = REPO_ROOT / "docs" / "examples" / "check_code_migrations.py"
        self.assertTrue(example_mig.exists())
        self.assertLess(len(example_mig.read_text(encoding="utf-8").splitlines()), 400)
        bootstrap_exists = (REPO_ROOT / "BOOTSTRAP.md").exists()
        self.assertEqual(bool(raw_cfg.get("_initRequired")), bootstrap_exists)

        hook = REPO_ROOT / ".githooks" / "pre-commit"
        sh_res = subprocess.run(["sh", "-n", str(hook)], capture_output=True, text=True)
        self.assertEqual(sh_res.returncode, 0, sh_res.stderr)

        expected_core = sorted(CORE_PROTECTED_PATHS)
        hook_text = hook.read_text(encoding="utf-8")
        self.assertIn("scripts/harness/protected_paths.py", hook_text)
        self.assertIn("--match=core", hook_text)
        self.assertIn("--match=config", hook_text)

        guard_wf = REPO_ROOT / ".github" / "workflows" / "harness-guard.yml"
        self.assertTrue(guard_wf.exists(), "Missing .github/workflows/harness-guard.yml")
        guard_text = guard_wf.read_text(encoding="utf-8")
        self.assertIn("scripts/harness/protected_paths.py", guard_text)
        self.assertNotIn("INIT_REQUIRED", guard_text)
        self.assertIsNone(re.search(r"\{\{[A-Z0-9_]+\}\}", guard_text))

        core_doc_path = REPO_ROOT / ".ai-rules" / "00-core-immutable.md"
        core_doc_text = core_doc_path.read_text(encoding="utf-8")
        self.assertIn("scripts/harness/protected_paths.py", core_doc_text)
        self.assertLessEqual(
            len(core_doc_text.encode("utf-8")),
            10 * 1024,
            "00-core-immutable.md exceeds 10KB (10240 bytes) budget",
        )
        # Guard against reintroducing ambiguous abbreviations / jargon into Core Rules and Core Skills
        banned_terms = (
            r"\bVSA\b",
            r"\bDOP\b",
            r"Goal \+ Check",
            r"Outside Validation",
            r"Outside Judge",
            r"Oracle Drift",
            r"Living Spec",
            r"ラチェット原則",
            r"Fresh Boot",
            r"UI Second Round",
            r"Over-Testing",
            r"AI Slop",
        )
        for doc_path in (
            core_doc_path,
            *(
                REPO_ROOT / ".agents" / "skills" / name / "SKILL.md"
                for name in ("architecture-evolution", "harness-evolution", "independent-evaluate", "web-ui-quality")
            ),
        ):
            doc_text = doc_path.read_text(encoding="utf-8")
            for term in banned_terms:
                self.assertIsNone(re.search(term, doc_text), f"Ambiguous term {term!r} found in {doc_path}")

        gitattrs = (REPO_ROOT / ".gitattributes").read_text(encoding="utf-8")
        self.assertNotIn(".mjs", gitattrs)
        self.assertIn("*.py text eol=lf", gitattrs)

        review_surface_src = (SCRIPTS_DIR / "harness" / "review_surface.py").read_text(encoding="utf-8")
        self.assertNotIn(".mwgrc", review_surface_src)

        # All Python harness & test files must stay under 400 lines
        py_files = [
            *SCRIPTS_DIR.glob("*.py"),
            *(SCRIPTS_DIR / "harness").glob("*.py"),
            *(SCRIPTS_DIR / "tests").glob("*.py"),
        ]
        self.assertTrue(py_files)
        for py_file in py_files:
            line_count = len(py_file.read_text(encoding="utf-8").splitlines())
            self.assertLess(line_count, 400, f"{py_file} exceeds 400 lines ({line_count})")

        # Legacy .mjs scripts and AI_DEV_PLAYBOOK.md must stay removed
        self.assertEqual(list(SCRIPTS_DIR.glob("*.mjs")), [])
        self.assertFalse((REPO_ROOT / "docs" / "AI_DEV_PLAYBOOK.md").exists())

        if bootstrap_exists:
            for skill_name in (
                "architecture-evolution",
                "harness-evolution",
                "independent-evaluate",
                "web-ui-quality",
            ):
                sp = REPO_ROOT / ".agents" / "skills" / skill_name / "SKILL.md"
                self.assertTrue(sp.exists(), f"Missing Core Skill: {skill_name}")
                text = sp.read_text(encoding="utf-8")
                self.assertRegex(text, r"^---\r?\n[\s\S]*?\bname:\s*\S+[\s\S]*?\bdescription:\s*\S+[\s\S]*?\r?\n---")

            boot_core = _extract_backticks_on_line(REPO_ROOT / "BOOTSTRAP.md", r"編集禁止（Core Rules）:")
            self.assertEqual(boot_core, expected_core)
            self.assertTrue((REPO_ROOT / "LICENSE").exists())
            self.assertTrue((REPO_ROOT / "DESIGN.md").exists())

            codeowners = (REPO_ROOT / ".github" / "CODEOWNERS").read_text(encoding="utf-8")
            for protected in [*expected_core, ".github/workflows/ci.yml", ".github/CODEOWNERS"]:
                normalized = protected[:-1] if protected.endswith("/*") else protected
                self.assertIsNotNone(
                    re.search(rf"^#?\s*/{re.escape(normalized)}\s+\S+", codeowners, flags=re.MULTILINE),
                    f"CODEOWNERS missing /{normalized}",
                )


if __name__ == "__main__":
    unittest.main()
