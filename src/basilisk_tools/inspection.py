"""Basilisk runtime inspection."""

from __future__ import annotations

import gc
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from unittest.mock import patch

from basilisk_tools.child import call_tool_worker

DEFAULT_INSPECTION_TIMEOUT_SECONDS = 60.0


def _endpoint(endpoint: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": endpoint["id"],
        "module": endpoint.get("moduleTag"),
        "name": endpoint["name"],
        "direction": endpoint["direction"],
        "payload_type": endpoint["payloadType"],
        "is_linked": endpoint["isLinked"],
    }


def live_objects(class_name: str) -> Iterator[Any]:
    """Yield every live Python object whose class or base class has this name.

    Each Basilisk module wraps its own SysModel class, so isinstance cannot be used.
    """
    for item in gc.get_objects():
        if any(base.__name__ == class_name for base in type(item).__mro__):
            yield item


def _module_types(simulation: Any) -> list[str]:
    """Name each module's Python class, in execution order."""
    tasks = {task.Name: task for task in simulation.TaskList}
    return [
        type(model).__name__
        for process in simulation.TotalSim.processList
        for record in process.processTasks
        for model, _ in sorted(
            zip(
                tasks[record.TaskPtr.TaskName].TaskModels,
                tasks[record.TaskPtr.TaskName].TaskModelPriorities,
                strict=True,
            ),
            key=lambda pair: -pair[1],
        )
    ]


def _unscheduled_modules() -> list[dict[str, str]]:
    """List live modules that no task of any live simulation updates."""
    scheduled = {
        id(model)
        for simulation in live_objects("SimBaseClass")
        for task in simulation.TaskList
        for model in task.TaskModels
    }
    modules = [
        {"tag": module.ModelTag, "type": type(module).__name__}
        for module in live_objects("SysModel")
        if id(module) not in scheduled
    ]
    return sorted(modules, key=lambda module: (module["type"], module["tag"]))


def _connection_graph(simulation: Any) -> dict[str, Any]:
    from Basilisk.utilities.pythonVariableLogger import PythonVariableLogger

    # Basilisk 2.13.0 iterates over a logger, whose lookup by number is a KeyError.
    with patch.object(PythonVariableLogger, "__iter__", None, create=True):
        return simulation.GetMessageConnectionGraph(
            includeUnlinked=True, includeRecorders=True
        )


def inspect_simulation(simulation: Any) -> dict[str, Any]:
    """Extract only structure provided by Basilisk's runtime graph."""
    if not hasattr(simulation, "GetMessageConnectionGraph"):
        return {
            "supported": False,
            "reason": "Basilisk runtime does not expose GetMessageConnectionGraph.",
        }

    graph = _connection_graph(simulation)
    modules = []
    processes: dict[str, dict[str, Any]] = {}
    for module, module_type in zip(
        graph["modules"], _module_types(simulation), strict=True
    ):
        module_record = {
            "tag": module["tag"],
            "type": module_type,
            "process": module["processName"],
            "process_priority": module["processPriority"],
            "task": module["taskName"],
            "task_priority": module["taskPriority"],
            "task_period_s": module["taskPeriod"],
            "model_priority": module["modelPriority"],
            "execution_index": module["executionIndex"],
            "inputs": [_endpoint(item) for item in module["inputs"]],
            "outputs": [_endpoint(item) for item in module["outputs"]],
        }
        modules.append(module_record)

        process = processes.setdefault(
            module["processName"],
            {
                "name": module["processName"],
                "priority": module["processPriority"],
                "tasks": {},
            },
        )
        task = process["tasks"].setdefault(
            module["taskName"],
            {
                "name": module["taskName"],
                "priority": module["taskPriority"],
                "period_s": module["taskPeriod"],
                "modules": [],
            },
        )
        task["modules"].append(module["tag"])

    process_records = []
    for process in processes.values():
        process["tasks"] = list(process["tasks"].values())
        process_records.append(process)

    return {
        "supported": True,
        "source": "Basilisk SimBaseClass.GetMessageConnectionGraph",
        "processes": process_records,
        "modules": modules,
        "execution_order": [module["tag"] for module in modules],
        "message_connections": [
            {
                "source": edge["source"],
                "source_name": edge["sourceName"],
                "target": edge["target"],
                "target_name": edge["targetName"],
                "payload_type": edge["payloadType"],
            }
            for edge in graph["edges"]
        ],
        "unlinked_inputs": [_endpoint(item) for item in graph["unlinkedInputs"]],
        "unresolved_inputs": [_endpoint(item) for item in graph["unresolvedInputs"]],
        "unscheduled_modules": _unscheduled_modules(),
    }


def inspect_scenario(
    scenario_path: Path,
    *,
    timeout_seconds: float = DEFAULT_INSPECTION_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    """Inspect a scenario in a disposable child process."""
    return call_tool_worker(
        "inspect", scenario_path.resolve(strict=True), timeout_seconds=timeout_seconds
    ).payload
