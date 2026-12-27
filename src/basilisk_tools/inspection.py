"""Basilisk runtime inspection."""

from __future__ import annotations

import gc
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from unittest.mock import patch

from basilisk_tools.child import call_tool_worker
from basilisk_tools.traps import Campaign, Module, Structure, class_names, find_traps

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
    """Yield every live Python object whose class or base class has this name."""
    for item in gc.get_objects():
        if class_name in class_names(item):
            yield item


def _scheduled_modules(simulation: Any) -> list[Any]:
    """List each module's Python object, in execution order."""
    tasks = {task.Name: task for task in simulation.TaskList}
    return [
        model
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


def _unscheduled_modules() -> list[Any]:
    """List live modules that no task of any live simulation updates."""
    scheduled = {
        id(model)
        for simulation in live_objects("SimBaseClass")
        for task in simulation.TaskList
        for model in task.TaskModels
    }
    modules = [
        module for module in live_objects("SysModel") if id(module) not in scheduled
    ]
    return sorted(modules, key=lambda module: (type(module).__name__, module.ModelTag))


def _structure(
    simulation: Any,
    graph: dict[str, Any],
    unscheduled: list[Any],
    campaign: Campaign | None,
) -> Structure:
    """Pair the graph with the live modules it describes."""
    modules = [
        Module(place, item, record)
        for place, (item, record) in enumerate(
            zip(_scheduled_modules(simulation), graph["modules"], strict=True)
        )
    ]
    by_id = {module.record["id"]: module for module in modules}
    return Structure(
        modules=modules,
        links=[
            (by_id[edge["sourceOwner"]], by_id[edge["targetOwner"]])
            for edge in graph["edges"]
        ],
        unresolved_inputs=graph["unresolvedInputs"],
        unscheduled=unscheduled,
        stop_time_s=simulation.StopTime * 1e-9,
        campaign=campaign,
    )


def _connection_graph(simulation: Any) -> dict[str, Any]:
    from Basilisk.utilities.pythonVariableLogger import PythonVariableLogger

    # Basilisk 2.13.0 iterates over a logger, whose lookup by number is a KeyError.
    with patch.object(PythonVariableLogger, "__iter__", None, create=True):
        return simulation.GetMessageConnectionGraph(
            includeUnlinked=True, includeRecorders=True
        )


def inspect_simulation(
    simulation: Any, campaign: Campaign | None = None
) -> dict[str, Any]:
    """Extract the structure in Basilisk's runtime graph, and the traps in it."""
    if not hasattr(simulation, "GetMessageConnectionGraph"):
        return {
            "supported": False,
            "reason": "Basilisk runtime does not expose GetMessageConnectionGraph.",
        }

    graph = _connection_graph(simulation)
    unscheduled = _unscheduled_modules()
    structure = _structure(simulation, graph, unscheduled, campaign)
    modules = []
    processes: dict[str, dict[str, Any]] = {}
    for scheduled in structure.modules:
        module = scheduled.record
        module_record = {
            "tag": module["tag"],
            "type": scheduled.kind,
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
        "unscheduled_modules": [
            {"tag": module.ModelTag, "type": type(module).__name__}
            for module in unscheduled
        ],
        "traps": find_traps(structure),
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
