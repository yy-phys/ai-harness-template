from __future__ import annotations

import contextlib
import importlib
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


def run_inproc(
    script_path: Path,
    root_dir: Path,
    extra_args: list[str] | None = None,
    env_extra: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    if script_path.resolve().parent != SCRIPTS_DIR.resolve():
        return run_py(script_path, root_dir, extra_args, env_extra)
    if str(SCRIPTS_DIR) not in sys.path:
        sys.path.insert(0, str(SCRIPTS_DIR))
    mod = importlib.import_module(script_path.stem)
    args = [str(script_path), f"--root={root_dir}", *(extra_args or [])]
    saved_argv = sys.argv
    saved_env = dict(os.environ)
    saved_out_fd = os.dup(1)
    saved_err_fd = os.dup(2)
    rc = 0
    with tempfile.TemporaryFile(mode="w+t", encoding="utf-8") as out_f, tempfile.TemporaryFile(
        mode="w+t", encoding="utf-8"
    ) as err_f:
        sys.stdout.flush()
        sys.stderr.flush()
        os.dup2(out_f.fileno(), 1)
        os.dup2(err_f.fileno(), 2)
        try:
            sys.argv = args
            os.environ["HARNESS_ROOT"] = str(root_dir)
            os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
            if env_extra:
                os.environ.update(env_extra)
            with contextlib.redirect_stdout(out_f), contextlib.redirect_stderr(err_f):
                try:
                    rc = int(mod.main())
                except SystemExit as exc:
                    rc = exc.code if isinstance(exc.code, int) else (0 if exc.code is None else 1)
        finally:
            out_f.flush()
            err_f.flush()
            os.dup2(saved_out_fd, 1)
            os.dup2(saved_err_fd, 2)
            os.close(saved_out_fd)
            os.close(saved_err_fd)
            sys.argv = saved_argv
            os.environ.clear()
            os.environ.update(saved_env)
        out_f.seek(0)
        err_f.seek(0)
        return subprocess.CompletedProcess(args, rc, out_f.read(), err_f.read())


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
                "cmd": "printf 'unit:{slice}\\n'",
                "cmdWhenNoSlice": "printf 'unit:all\\n'",
            }
        ],
        "full": [{"name": "all", "cmd": "printf 'full:ok\\n'"}],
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
