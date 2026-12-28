from __future__ import annotations

from pathlib import Path
from typing import Any, TypedDict


class Violation(TypedDict, total=False):
    msg: str
    fix: str


class AllowEntry(TypedDict):
    stage: str
    file: str
    line: int
    reason: str


class StageResult(TypedDict, total=False):
    violations: list[Violation]
    warnings: list[Violation]
    infos: list[str]
    allows: list[AllowEntry]
    skipped: str


class SliceInfo(TypedDict):
    name: str
    rootRel: str
    relDir: str
    absDir: Path


class SlicePatternFile(TypedDict):
    absPath: Path
    relPath: str
    sliceName: str


class AllowDirectiveResult(TypedDict):
    allowed: bool
    invalidReason: bool
    reason: str


class StepResult(TypedDict):
    name: str
    ok: bool
    sec: float


class ConfigLoadResult(TypedDict, total=False):
    ok: bool
    config: dict[str, Any]
    violations: list[Violation]
