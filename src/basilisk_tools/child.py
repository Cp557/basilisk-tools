"""Launch the Basilisk-aware tool worker in a child process."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from basilisk_tools.instrumentation import error_payload


@dataclass(frozen=True)
class ChildReport:
    """A worker's structured payload and everything the scenario printed."""

    payload: dict[str, Any]
    stdout: str
    stderr: str


def _text(value: str | bytes | None) -> str:
    if value is None:
        return ""
    return value.decode(errors="replace") if isinstance(value, bytes) else value


def call_tool_worker(
    operation: str,
    scenario_path: Path,
    *options: str,
    timeout_seconds: float,
    environment: dict[str, str] | None = None,
) -> ChildReport:
    """Run one worker operation; a crash or timeout becomes an error payload."""
    with tempfile.TemporaryDirectory(prefix="bsk-") as temporary_directory:
        response_path = Path(temporary_directory) / "response.json"
        command = [
            sys.executable,
            "-m",
            "basilisk_tools.tool_worker",
            operation,
            "--response",
            str(response_path),
            *options,
            str(scenario_path),
        ]
        try:
            completed = subprocess.run(
                command,
                capture_output=True,
                text=True,
                timeout=timeout_seconds,
                check=False,
                env={**os.environ, **(environment or {})},
            )
        except subprocess.TimeoutExpired as error:
            message = (
                f"bsk {operation} exceeded the {timeout_seconds:g} second timeout."
            )
            payload = error_payload(scenario_path, TimeoutError(message))
            return ChildReport(payload, _text(error.stdout), _text(error.stderr))

        try:
            payload = json.loads(response_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            message = (
                f"bsk {operation} worker exited with code {completed.returncode}. "
                f"{completed.stderr}"
            ).strip()
            payload = error_payload(scenario_path, RuntimeError(message))
        return ChildReport(payload, completed.stdout, completed.stderr)
