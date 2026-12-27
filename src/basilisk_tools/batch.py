"""Run a scenario's cases in parallel and compare them with saved values."""

from __future__ import annotations

import json
import os
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from pathlib import Path
from typing import Any

import numpy as np

from basilisk_tools.artifacts import ARTIFACTS_DIRECTORY_ENV
from basilisk_tools.child import call_tool_worker
from basilisk_tools.instrumentation import error_payload
from basilisk_tools.results import ErrorSummary, basilisk_warnings
from basilisk_tools.runner import new_run_id

DEFAULT_BATCH_DIRECTORY = Path(".bsk/batches")
DEFAULT_CASE_TIMEOUT_SECONDS = 300.0


def _same(saved: Any, now: Any, tolerance: float) -> bool:
    """Compare numbers against the largest entry of the array they belong to."""
    if saved == now:
        return True
    try:
        one, other = np.asarray(saved, dtype=float), np.asarray(now, dtype=float)
    except (TypeError, ValueError):
        return False
    if one.shape != other.shape:
        return False
    scale = max(np.abs(one).max(), np.abs(other).max())
    return bool(np.abs(one - other).max() <= tolerance * scale)


def find_changes(
    saved: Any, now: Any, tolerance: float, name: str = ""
) -> Iterator[dict[str, Any]]:
    """Yield every named value that differs; a missing one is None."""
    if isinstance(saved, dict) and isinstance(now, dict):
        for key in sorted({*saved, *now}):
            path = f"{name}.{key}" if name else key
            yield from find_changes(saved.get(key), now.get(key), tolerance, path)
    elif not _same(saved, now, tolerance):
        yield {"name": name, "saved": saved, "now": now}


def _run_case(
    scenario_path: Path, name: str, directory: Path, timeout_seconds: float
) -> dict[str, Any]:
    case_directory = directory / name
    case_directory.mkdir()
    started = time.monotonic()
    report = call_tool_worker(
        "batch",
        scenario_path,
        "--case",
        name,
        timeout_seconds=timeout_seconds,
        environment={ARTIFACTS_DIRECTORY_ENV: str(case_directory)},
    )
    (case_directory / "stdout.log").write_text(report.stdout, encoding="utf-8")
    (case_directory / "stderr.log").write_text(report.stderr, encoding="utf-8")
    return {
        "elapsed_seconds": time.monotonic() - started,
        "error": report.payload["error"],
        "warnings": basilisk_warnings(report.stdout, report.stderr),
        "values": report.payload.get("values"),
    }


def run_batch(
    scenario_path: Path,
    *,
    only: list[str] | None = None,
    against: Path | None = None,
    tolerance: float = 0.0,
    jobs: int | None = None,
    batch_directory: Path = DEFAULT_BATCH_DIRECTORY,
    timeout_seconds: float = DEFAULT_CASE_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    """Run each case in its own process and report values, errors and changes."""
    scenario_path = scenario_path.resolve(strict=True)
    try:
        saved = json.loads(against.read_text(encoding="utf-8")) if against else None
    except ValueError as error:
        return error_payload(scenario_path, ValueError(f"{against}: {error}"))

    listing = call_tool_worker("batch", scenario_path, timeout_seconds=timeout_seconds)
    if listing.payload["error"] or not listing.payload["supported"]:
        return listing.payload
    declared = listing.payload["cases"]
    unknown = sorted(set(only or ()) - set(declared))
    if unknown:
        message = f"No case named {', '.join(unknown)}; found {', '.join(declared)}."
        return error_payload(scenario_path, ValueError(message))
    names = [name for name in declared if not only or name in only]

    directory = batch_directory.resolve() / new_run_id()
    directory.mkdir(parents=True)
    with ThreadPoolExecutor(jobs or os.cpu_count()) as pool:
        futures = {
            name: pool.submit(
                _run_case, scenario_path, name, directory, timeout_seconds
            )
            for name in names
        }
        try:
            cases = {name: future.result() for name, future in futures.items()}
        except KeyboardInterrupt:
            pool.shutdown(wait=False, cancel_futures=True)
            raise

    values = {name: case["values"] for name, case in cases.items() if not case["error"]}
    values_path = directory / "values.json"
    values_path.write_text(
        json.dumps(values, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    failed = [name for name, case in cases.items() if case["error"]]
    changes = None
    if saved is not None:
        without_values = set(declared) - set(values)
        expected = {name: saved[name] for name in saved if name not in without_values}
        changes = list(find_changes(expected, values, tolerance))
    error = None
    if failed:
        message = f"{len(failed)} of {len(cases)} cases failed: {', '.join(failed)}."
        error = asdict(ErrorSummary(type="CaseError", message=message))
    return {
        **listing.payload,
        "cases": cases,
        "changes": changes,
        "artifacts": {"batch_directory": str(directory), "values": str(values_path)},
        "error": error,
    }
