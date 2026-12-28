from __future__ import annotations

import json
import math
import re
from pathlib import Path
from typing import Any, Callable

from .common import PLACEHOLDER_RE, is_configured
from .models import ConfigLoadResult, Violation

VALID_PROFILES = ("web-ui", "backend-api", "cli-tool")

TOP_KEYS = frozenset(
    {
        "_initRequired",
        "profile",
        "boundary",
        "sdd",
        "trace",
        "migrationSafety",
        "fitness",
        "telemetry",
        "customChecks",
        "verify",
    }
)


def is_bool(v: object) -> bool:
    return isinstance(v, bool)


def is_str(v: object) -> bool:
    return isinstance(v, str)


def is_str_or_none(v: object) -> bool:
    return v is None or isinstance(v, str)


def is_str_list(v: object) -> bool:
    return isinstance(v, list) and all(isinstance(item, str) for item in v)


def is_number(v: object) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(float(v))


def is_positive_number(v: object) -> bool:
    return is_number(v) and float(v) > 0


def is_unit_interval(v: object) -> bool:
    return is_number(v) and 0 < float(v) <= 1


def is_number_ge(minimum: float) -> Callable[[object], bool]:
    return lambda v: is_number(v) and float(v) >= minimum


def is_slice_path_patterns(v: object) -> bool:
    return is_str_list(v) and all((not is_configured(p)) or ("{slice}" in p) for p in v)  # type: ignore[union-attr]


def is_valid_regex_str(v: object) -> bool:
    if not isinstance(v, str):
        return False
    if not v or PLACEHOLDER_RE.search(v) is not None:
        return True
    try:
        re.compile(v)
    except re.error:
        return False
    return True


def is_list(v: object) -> bool:
    return isinstance(v, list)


SECTIONS: dict[str, dict[str, tuple[str, Callable[[object], bool]]]] = {
    "boundary": {
        "sliceDir": ("string|null", is_str_or_none),
        "sliceDirs": ("string[]", is_str_list),
        "slicePathPatterns": ("string[] (each containing {slice})", is_slice_path_patterns),
        "publicApiFiles": ("string[]", is_str_list),
        "sharedDir": ("string|null", is_str_or_none),
        "sharedUiDir": ("string|null", is_str_or_none),
        "sharedDomainDir": ("string|null", is_str_or_none),
        "appDir": ("string|null", is_str_or_none),
    },
    "sdd": {
        "productSpecPath": ("string|null", is_str_or_none),
        "specFileName": ("string", is_str),
        "maxSpecLines": ("number", is_positive_number),
        "unitTestDir": ("string|null", is_str_or_none),
        "e2eTestDir": ("string|null", is_str_or_none),
        "unitTestRegex": ("valid regex string", is_valid_regex_str),
        "e2eTestRegex": ("valid regex string", is_valid_regex_str),
        "requireUnitTest": ("boolean", is_bool),
        "requireE2eTest": ("boolean", is_bool),
        "e2eExemptSlices": ("string[]", is_str_list),
    },
    "trace": {
        "enabled": ("boolean", is_bool),
        "acPattern": ("valid regex string", is_valid_regex_str),
        "extraTestDirs": ("string[]", is_str_list),
    },
    "migrationSafety": {
        "enabled": ("boolean", is_bool),
        "dirs": ("string[]", is_str_list),
        "checkImmutability": ("boolean", is_bool),
    },
    "fitness": {
        "enabled": ("boolean", is_bool),
        "failOnWarn": ("boolean", is_bool),
        "maxSlices": ("number", is_positive_number),
        "maxFilesPerSlice": ("number", is_positive_number),
        "maxFileLines": ("number", is_positive_number),
        "maxSharedRatio": ("number (0-1]", is_unit_interval),
        "maxVerifyTaskSec": ("number", is_positive_number),
        "maxVerifyFullSec": ("number", is_positive_number),
        "maxFullEscalationRate": ("number (0-1]", is_unit_interval),
        "maxDirectFullRate": ("number (0-1]", is_unit_interval),
        "minTelemetryRuns": ("number (>=1)", is_number_ge(1)),
        "repeatedFailureThreshold": ("number (>=2)", is_number_ge(2)),
        "failureRecoveryPasses": ("number (>=1)", is_number_ge(1)),
        "maxCoChangeSlices": ("number (>=2)", is_number_ge(2)),
        "maxMutableLines": ("number", is_positive_number),
        "maxSkills": ("number", is_positive_number),
        "extraDirs": ("string[]", is_str_list),
    },
    "telemetry": {
        "enabled": ("boolean", is_bool),
        "path": ("string|null", is_str_or_none),
        "maxEntries": ("number", is_positive_number),
    },
    "verify": {
        "fullTriggerPaths": ("string[]", is_str_list),
        "task": ("array", is_list),
        "full": ("array", is_list),
    },
}

BOOL_SHORTHAND_SECTIONS = frozenset({"trace", "fitness", "telemetry"})

CUSTOM_CHECK_FIELDS: dict[str, tuple[str, Callable[[object], bool]]] = {
    "name": ("string", is_str),
    "cmd": ("string|null", is_str_or_none),
}

VERIFY_FULL_STEP_FIELDS: dict[str, tuple[str, Callable[[object], bool]]] = {
    "name": ("string", is_str),
    "cmd": ("string|null", is_str_or_none),
    "optionalInLocal": ("boolean", is_bool),
    "ciOnly": ("boolean", is_bool),
    "probeCmd": ("string|null", is_str_or_none),
}

VERIFY_TASK_STEP_FIELDS: dict[str, tuple[str, Callable[[object], bool]]] = {
    **VERIFY_FULL_STEP_FIELDS,
    "cmdWhenNoSlice": ("string|null", is_str_or_none),
    "skipIfE2eExempt": ("boolean", is_bool),
}


def _validate_step_list(
    items: list[object],
    label: str,
    field_spec: dict[str, tuple[str, Callable[[object], bool]]],
    violations: list[Violation],
) -> None:
    allowed_keys = ", ".join(field_spec.keys())
    for idx, item in enumerate(items):
        if isinstance(item, str):
            continue
        if not isinstance(item, dict):
            violations.append(
                {
                    "msg": f"harness.config.json の '{label}[{idx}]' は string またはオブジェクトである必要があります",
                    "fix": f"harness.config.json の '{label}[{idx}]' をコマンド文字列またはステップオブジェクトで記述してください",
                }
            )
            continue
        for k, v in item.items():
            if k not in field_spec:
                violations.append(
                    {
                        "msg": f"harness.config.json の '{label}[{idx}]' に未知のキー '{k}' があります",
                        "fix": f"タイポを確認してください（{label} の有効キー: {allowed_keys}）",
                    }
                )
                continue
            expected, check_fn = field_spec[k]
            if not check_fn(v):
                violations.append(
                    {
                        "msg": f"harness.config.json の '{label}[{idx}].{k}' は {expected} である必要があります",
                        "fix": f"harness.config.json の '{label}[{idx}].{k}' を {expected} 形式で設定してください",
                    }
                )


def validate_profile_value(profile_val: object, is_init_required: bool = False) -> str | None:
    allowed = " | ".join(VALID_PROFILES)
    if isinstance(profile_val, str):
        if is_init_required and PLACEHOLDER_RE.fullmatch(profile_val.strip()) is not None:
            return None
        if profile_val in VALID_PROFILES:
            return None
        return f"harness.config.json の 'profile' は {allowed} のいずれか、またはそれらの非空配列である必要があります (現在値: {profile_val!r})"
    if isinstance(profile_val, list):
        if not profile_val:
            return f"harness.config.json の 'profile' 配列は空にできません ({allowed} のいずれかを指定してください)"
        seen: set[str] = set()
        for item in profile_val:
            if not isinstance(item, str) or item not in VALID_PROFILES:
                return f"harness.config.json の 'profile' 配列要素は {allowed} のいずれかである必要があります (不正値: {item!r})"
            if item in seen:
                return f"harness.config.json の 'profile' 配列に重複があります: {item!r}"
            seen.add(item)
        return None
    return f"harness.config.json の 'profile' は {allowed} のいずれか、またはそれらの非空配列である必要があります (現在値: {profile_val!r})"


def get_profiles(config: dict[str, Any]) -> tuple[str, ...]:
    raw = config.get("profile")
    if isinstance(raw, str) and raw in VALID_PROFILES:
        return (raw,)
    if isinstance(raw, list) and raw:
        out: list[str] = []
        for item in raw:
            if not isinstance(item, str) or item not in VALID_PROFILES:
                return ("web-ui",)
            if item not in out:
                out.append(item)
        return tuple(out)
    return ("web-ui",)


def has_profile(config: dict[str, Any], name: str) -> bool:
    return name in get_profiles(config)


def get_profile(config: dict[str, Any]) -> str:
    return get_profiles(config)[0]


def validate_config(config: object) -> list[Violation]:
    violations: list[Violation] = []
    if not isinstance(config, dict):
        return [
            {
                "msg": "harness.config.json のルートは JSON オブジェクトである必要があります",
                "fix": "harness.config.json をオブジェクト形式で記述してください",
            }
        ]

    for key in config.keys():
        if key not in TOP_KEYS:
            valid = ", ".join(sorted(TOP_KEYS))
            violations.append(
                {
                    "msg": f"harness.config.json に未知のキー '{key}' があります",
                    "fix": f"タイポを確認し、有効なキーのみ記述してください（有効なトップレベルキー: {valid}）",
                }
            )

    if "_initRequired" in config and not isinstance(config["_initRequired"], bool):
        violations.append(
            {
                "msg": "harness.config.json の '_initRequired' は boolean である必要があります",
                "fix": "初期化完了時は '_initRequired' を削除してください",
            }
        )

    if "profile" in config and config["profile"] is not None:
        profile_err = validate_profile_value(config["profile"], config.get("_initRequired") is True)
        if profile_err is not None:
            allowed = " | ".join(VALID_PROFILES)
            violations.append(
                {
                    "msg": profile_err,
                    "fix": f"harness.config.json の 'profile' を {allowed} のいずれか（複合構成時は配列）に設定してください",
                }
            )

    if "customChecks" in config:
        if not isinstance(config["customChecks"], list):
            violations.append(
                {
                    "msg": "harness.config.json の 'customChecks' は array である必要があります",
                    "fix": "harness.config.json の 'customChecks' を配列形式で設定してください",
                }
            )
        else:
            _validate_step_list(config["customChecks"], "customChecks", CUSTOM_CHECK_FIELDS, violations)

    for section, field_spec in SECTIONS.items():
        if section not in config or config[section] is None:
            continue
        val = config[section]
        if section in BOOL_SHORTHAND_SECTIONS and isinstance(val, bool):
            continue
        if not isinstance(val, dict):
            violations.append(
                {
                    "msg": f"harness.config.json の '{section}' はオブジェクトである必要があります",
                    "fix": f"harness.config.json の '{section}' をオブジェクト形式で記述してください",
                }
            )
            continue
        allowed_keys = ", ".join(field_spec.keys())
        for k, item in val.items():
            if k not in field_spec:
                violations.append(
                    {
                        "msg": f"harness.config.json の '{section}' に未知のキー '{k}' があります",
                        "fix": f"タイポを確認してください（{section} の有効キー: {allowed_keys}）",
                    }
                )
                continue
            expected, check_fn = field_spec[k]
            if not check_fn(item):
                violations.append(
                    {
                        "msg": f"harness.config.json の '{section}.{k}' は {expected} である必要があります",
                        "fix": f"harness.config.json の '{section}.{k}' を {expected} 形式で設定してください",
                    }
                )

    verify = config.get("verify")
    if isinstance(verify, dict):
        if isinstance(verify.get("task"), list):
            _validate_step_list(verify["task"], "verify.task", VERIFY_TASK_STEP_FIELDS, violations)
        if isinstance(verify.get("full"), list):
            _validate_step_list(verify["full"], "verify.full", VERIFY_FULL_STEP_FIELDS, violations)

    return violations


def load_config(root: Path) -> ConfigLoadResult:
    config_path = root / "harness.config.json"
    if not config_path.exists():
        return {
            "ok": False,
            "violations": [
                {
                    "msg": "harness.config.json が存在しません",
                    "fix": "テンプレートから harness.config.json を配置し、ブートストラップ手順で確定値を記入してください",
                }
            ],
        }
    try:
        parsed = json.loads(config_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as err:
        return {
            "ok": False,
            "violations": [
                {
                    "msg": f"harness.config.json のJSON構文エラー: {err}",
                    "fix": "harness.config.json の構文を修正してください",
                }
            ],
        }
    config_violations = validate_config(parsed)
    if config_violations:
        return {"ok": False, "violations": config_violations}
    return {"ok": True, "config": parsed}
