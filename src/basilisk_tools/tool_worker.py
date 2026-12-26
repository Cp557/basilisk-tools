"""Child-process worker for commands that load a scenario."""

from __future__ import annotations

import argparse
import json
import traceback
from dataclasses import asdict
from pathlib import Path
from typing import Any

from basilisk_tools.inspection import inspect_simulation
from basilisk_tools.instrumentation import (
    BATCH_FACTORY_NAME,
    CONTRACT_FACTORY_NAME,
    declares,
    error_payload,
    load_batch,
    load_contract,
    unsupported_payload,
)
from basilisk_tools.results import SCHEMA_VERSION


def _inspect(path: Path) -> dict[str, Any]:
    contract = load_contract(path)
    cases = []
    for case in contract.build_cases():
        runtime = inspect_simulation(case.simulation)
        cases.append(
            {
                "name": case.name,
                "metadata": case.metadata,
                "runtime": runtime,
                "telemetry": [asdict(item) for item in case.telemetry],
            }
        )
    return {
        "schema_version": SCHEMA_VERSION,
        "supported": True,
        "scenario_path": str(path),
        "scenario": contract.name,
        "description": contract.description,
        "cases": cases,
        "limitations": [
            "Telemetry units and frames are declared by the scenario contract.",
            "Runtime structure is reported before simulation initialization.",
        ],
        "error": None,
    }


def _verify(path: Path, output_dir: Path) -> dict[str, Any]:
    return {
        "supported": True,
        "scenario_path": str(path),
        "error": None,
        **load_contract(path).verify(output_dir).to_dict(),
    }


def _plain(values: Any) -> Any:
    """Turn a case's arrays into lists, and refuse NaN and infinity."""
    if not isinstance(values, dict):
        raise TypeError(f"A case must return a dictionary, not {values!r}")
    text = json.dumps(values, allow_nan=False, default=lambda item: item.tolist())
    return json.loads(text)


def _batch(path: Path, case: str | None) -> dict[str, Any]:
    """List a scenario's cases, or run one of them."""
    batch = load_batch(path)
    result = (
        {"cases": list(batch)} if case is None else {"values": _plain(batch[case]())}
    )
    return {
        "schema_version": SCHEMA_VERSION,
        "supported": True,
        "scenario_path": str(path),
        "error": None,
        **result,
    }


def execute(
    operation: str,
    path: Path,
    *,
    output_dir: Path | None = None,
    case: str | None = None,
) -> dict[str, Any]:
    """Execute one Basilisk-aware operation and always return JSON-safe data."""
    path = path.resolve(strict=True)
    factory_name = BATCH_FACTORY_NAME if operation == "batch" else CONTRACT_FACTORY_NAME
    try:
        if not declares(path, factory_name):
            return unsupported_payload(path, factory_name)
        if operation == "inspect":
            return _inspect(path)
        if operation == "verify":
            if output_dir is None:
                raise ValueError("Verification requires an output directory.")
            return _verify(path, output_dir)
        return _batch(path, case)
    except BaseException as error:
        traceback.print_exception(error)
        return error_payload(path, error)


def main() -> None:
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("operation", choices=("inspect", "verify", "batch"))
    parser.add_argument("--response", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument("--case")
    parser.add_argument("scenario", type=Path)
    arguments = parser.parse_args()
    payload = execute(
        arguments.operation,
        arguments.scenario,
        output_dir=arguments.output_dir,
        case=arguments.case,
    )
    arguments.response.write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()
