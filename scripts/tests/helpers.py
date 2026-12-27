from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

SCRIPTS_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = SCRIPTS_DIR.parent
CHECK_HARNESS = SCRIPTS_DIR / "check_harness.py"
SYNC_AI_RULES = SCRIPTS_DIR / "sync_ai_rules.py"
VERIFY_TASK = SCRIPTS_DIR / "verify_task.py"
VERIFY_FULL = SCRIPTS_DIR / "verify_full.py"


def make_workspace(files: dict[str, str]) -> Path:
    root = Path(tempfile.mkdtemp(prefix="ai-app-harness-test-"))
    for rel, content in files.items():
        target = root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    return root


def cleanup_workspace(root: Path) -> None:
    shutil.rmtree(root, ignore_errors=True)


def run_py(
    script_path: Path,
    root_dir: Path,
    extra_args: list[str] | None = None,
    env_extra: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    env["HARNESS_ROOT"] = str(root_dir)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    if env_extra:
        env.update(env_extra)
    args = [sys.executable, str(script_path), f"--root={root_dir}", *(extra_args or [])]
    return subprocess.run(args, capture_output=True, text=True, env=env)


def run_git(
    cwd: Path,
    git_args: list[str],
    env_extra: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    env.pop("HARNESS_ROOT", None)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    if env_extra:
        env.update(env_extra)
    return subprocess.run(
        ["git", "-c", "user.name=Test", "-c", "user.email=test@example.com", *git_args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        env=env,
    )


def py_cmd(code: str) -> str:
    escaped = code.replace('"', '\\"')
    return f'{sys.executable} -c "{escaped}"'


def base_config(overrides: dict[str, Any] | None = None) -> dict[str, Any]:
    ov = overrides or {}
    boundary = {
        "sliceDir": "src/features",
        "publicApiFiles": ["index.ts", "server.ts"],
        "sharedDir": "src/shared",
        "sharedUiDir": "src/shared/ui",
        "sharedDomainDir": "src/shared/domain",
        "appDir": "src/app",
        **(ov.get("boundary") or {}),
    }
    sdd = {
        "productSpecPath": "docs/PRODUCT_SPEC.md",
        "specFileName": "SPEC.md",
        "maxSpecLines": 50,
        "unitTestRegex": r"\.(test|spec)\.(ts|tsx|js|jsx)$",
        "e2eTestRegex": r"\.e2e\.(ts|tsx|js|jsx)$",
        "requireUnitTest": True,
        "requireE2eTest": True,
        "e2eExemptSlices": [],
        **(ov.get("sdd") or {}),
    }
    verify = ov.get("verify") or {
        "fullTriggerPaths": [],
        "task": [
            {
                "name": "unit",
                "cmd": py_cmd("print('unit:{slice}')"),
                "cmdWhenNoSlice": py_cmd("print('unit:all')"),
            }
        ],
        "full": [{"name": "all", "cmd": py_cmd("print('full:ok')")}],
    }
    cfg: dict[str, Any] = {
        "profile": ov.get("profile", "web-ui"),
        "boundary": boundary,
        "sdd": sdd,
        "customChecks": ov.get("customChecks", []),
        "verify": verify,
    }
    for key in ("trace", "migrationSafety", "fitness", "telemetry"):
        if key in ov:
            cfg[key] = ov[key]
    return cfg


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def read_metrics(root: Path) -> list[dict[str, Any]]:
    metrics_path = root / ".harness" / "metrics.jsonl"
    if not metrics_path.exists():
        return []
    return [json.loads(line) for line in metrics_path.read_text(encoding="utf-8").splitlines() if line.strip()]
