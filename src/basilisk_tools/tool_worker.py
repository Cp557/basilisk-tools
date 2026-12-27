"""Child-process worker for commands that load a scenario."""

from __future__ import annotations

import argparse
import json
import traceback
from dataclasses import asdict
from pathlib import Path
from typing import Any

from basilisk_tools.capture import FirstRun, OtherProcess, run_to_first_run
from basilisk_tools.inspection import inspect_simulation, live_objects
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
from basilisk_tools.traps import Campaign

STRUCTURE_LIMITATIONS = [
    "Traps are only the ones that can be told from the structure. No trap does not "
    "mean that the script is right, and you may have meant one that is listed.",
    "An unlinked input may be optional; Basilisk does not say which are.",
    "An unresolved input is linked, but Basilisk cannot name its source: a message "
    "made by the script, or one inside another object, such as a single wheel's.",
    "An unscheduled module is one that the script still holds and no task updates. "
    "Another module may update it, as a MuJoCo scene or a CSSConstellation does.",
]
SCRIPT_LIMITATIONS = [
    "The script ran only to its first ExecuteSimulation(), or to an earlier error. "
    "What it changes, builds, or runs later is not shown. A Monte Carlo is shown "
    "without its dispersions.",
    *STRUCTURE_LIMITATIONS,
    "Units, frames, and whether the values are right cannot be read from a script.",
]
CONTRACT_LIMITATIONS = [
    "Telemetry units and frames are declared by the scenario contract.",
    "Runtime structure is reported before simulation initialization.",
    *STRUCTURE_LIMITATIONS,
]


def _inspect(path: Path) -> dict[str, Any]:
    """Read the cases a contract declares, or an ordinary script's first run."""
    if declares(path, CONTRACT_FACTORY_NAME):
        return _inspect_contract(path)
    try:
        run_to_first_run(path)
    except FirstRun as first_run:
        return _script_payload(path, [first_run.simulation], first_run.campaign)
    except OtherProcess:
        reason = "The script starts another process, which inspection cannot follow."
    except BaseException as error:
        traceback.print_exception(error)
        simulations = list(live_objects("SimBaseClass"))
        return _script_payload(path, simulations) | error_payload(path, error)
    else:
        reason = "The script ended without running a simulation."
    return unsupported_payload(path, reason)


def _script_payload(
    path: Path, simulations: list[Any], campaign: Campaign | None = None
) -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "supported": True,
        "scenario_path": str(path),
        "scenario": path.stem,
        "description": None,
        "cases": [
            {
                "name": f"simulation {number}",
                "metadata": {"stop_time_s": simulation.StopTime * 1e-9},
                "runtime": inspect_simulation(simulation, campaign),
                "telemetry": [],
            }
            for number, simulation in enumerate(simulations, start=1)
        ],
        "limitations": SCRIPT_LIMITATIONS,
        "error": None,
    }


def _inspect_contract(path: Path) -> dict[str, Any]:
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
        "limitations": CONTRACT_LIMITATIONS,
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
        if operation == "inspect":
            return _inspect(path)
        if not declares(path, factory_name):
            return unsupported_payload(
                path, f"Scenario does not declare {factory_name}()."
            )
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
