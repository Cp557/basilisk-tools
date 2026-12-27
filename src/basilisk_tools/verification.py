"""Deterministic verification for instrumented scenarios and saved runs."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from basilisk_tools.child import call_tool_worker
from basilisk_tools.results import basilisk_warnings
from basilisk_tools.runner import new_run_id

DEFAULT_VERIFICATION_DIRECTORY = Path(".bsk/verifications")
DEFAULT_VERIFICATION_TIMEOUT_SECONDS = 300.0


def _read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _validate_report(payload: dict[str, Any]) -> dict[str, Any]:
    if payload.get("schema_version") != 1:
        raise ValueError("Verification report must use schema_version 1.")
    if not isinstance(payload.get("passed"), bool):
        raise ValueError("Verification report must contain a boolean 'passed'.")
    if not isinstance(payload.get("checks"), list):
        raise ValueError("Verification report must contain a 'checks' list.")
    return payload


def _load_saved_verification(target: Path) -> dict[str, Any]:
    if target.is_dir():
        direct_report = target / "verification.json"
        if direct_report.is_file():
            return _validate_report(_read_json(direct_report))
        result_path = target / "result.json"
    else:
        result_path = target

    payload = _read_json(result_path)
    if "checks" in payload and "passed" in payload:
        return _validate_report(payload)

    if payload.get("schema_version") != 1:
        raise ValueError("Run result must use schema_version 1.")

    verification_path = payload.get("artifacts", {}).get("verification")
    if not verification_path:
        raise ValueError(
            "Run does not contain a registered semantic verification artifact."
        )
    return _validate_report(_read_json(Path(verification_path)))


def _verify_scenario(
    scenario_path: Path,
    *,
    verification_directory: Path,
    timeout_seconds: float,
) -> dict[str, Any]:
    operation_directory = verification_directory.resolve() / new_run_id()
    artifacts_directory = operation_directory / "artifacts"
    operation_directory.mkdir(parents=True)
    artifacts_directory.mkdir()
    stdout_path = operation_directory / "stdout.log"
    stderr_path = operation_directory / "stderr.log"
    report_path = operation_directory / "verification.json"

    child = call_tool_worker(
        "verify",
        scenario_path,
        "--output-dir",
        str(artifacts_directory),
        timeout_seconds=timeout_seconds,
    )
    stdout_path.write_text(child.stdout, encoding="utf-8")
    stderr_path.write_text(child.stderr, encoding="utf-8")

    report = child.payload
    report["warnings"] = basilisk_warnings(child.stdout, child.stderr)
    artifacts = dict(report.get("artifacts", {}))
    artifacts.update(
        {
            "verification": str(report_path),
            "verification_directory": str(operation_directory),
            "stdout": str(stdout_path),
            "stderr": str(stderr_path),
        }
    )
    report["artifacts"] = artifacts
    report_path.write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return report


def verify_target(
    target: Path,
    *,
    verification_directory: Path = DEFAULT_VERIFICATION_DIRECTORY,
    timeout_seconds: float = DEFAULT_VERIFICATION_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    """Verify an instrumented scenario or load a saved verification result."""
    target = target.resolve(strict=True)
    if target.is_file() and target.suffix == ".py":
        return _verify_scenario(
            target,
            verification_directory=verification_directory,
            timeout_seconds=timeout_seconds,
        )
    return _load_saved_verification(target)
