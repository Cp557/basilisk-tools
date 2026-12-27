from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from basilisk_tools.inspection import inspect_scenario, inspect_simulation
from basilisk_tools.instrumentation import load_contract

FIXTURE_DIR = Path(__file__).parent / "fixtures" / "scenarios"
SCRIPT_START = """
from Basilisk.simulation import simpleNav
from Basilisk.utilities import SimulationBaseClass, macros
from Basilisk.utilities.MonteCarlo.Controller import Controller

simulation = SimulationBaseClass.SimBaseClass()
process = simulation.CreateNewProcess("process")
process.addTask(simulation.CreateNewTask("task", macros.sec2nano(1.0)))
"""


def test_inspection_reads_basilisk_runtime_graph() -> None:
    contract = load_contract(FIXTURE_DIR / "instrumented.py")
    case = contract.build_cases()[0]

    report = inspect_simulation(case.simulation)

    assert report["supported"] is True
    assert report["source"] == "Basilisk SimBaseClass.GetMessageConnectionGraph"
    assert report["execution_order"] == ["testSpacecraft", "Rec:SCStatesMsg"]
    assert report["processes"][0]["name"] == "testProcess"
    assert report["processes"][0]["tasks"][0]["name"] == "testTask"
    assert report["message_connections"][0]["payload_type"] == "SCStatesMsgPayload"


def test_inspection_reports_missing_runtime_api() -> None:
    report = inspect_simulation(SimpleNamespace())

    assert report == {
        "supported": False,
        "reason": "Basilisk runtime does not expose GetMessageConnectionGraph.",
    }


def test_scenario_inspection_runs_in_child_process() -> None:
    report = inspect_scenario(FIXTURE_DIR / "instrumented.py")

    assert report["supported"] is True
    assert report["scenario"] == "instrumented_test"
    assert report["cases"][0]["telemetry"][0]["frame"] == "inertial N"


def inspect_script(tmp_path: Path, *lines: str) -> dict[str, Any]:
    """Inspect a script that holds an unrun simulation named `simulation`."""
    script = tmp_path / "script.py"
    script.write_text("\n".join([SCRIPT_START, *lines]), encoding="utf-8")
    return inspect_scenario(script)


def test_an_ordinary_script_stops_at_its_first_run() -> None:
    report = inspect_scenario(FIXTURE_DIR / "ordinary.py")

    assert report["error"] is None
    assert report["scenario"] == "ordinary"
    case = report["cases"][0]
    assert case["metadata"] == {"stop_time_s": pytest.approx(100.0)}
    assert [
        (item["tag"], item["type"], item["task_period_s"])
        for item in case["runtime"]["modules"]
    ] == [
        ("force", "ExtForceTorque", 0.5),
        ("craft", "Spacecraft", 0.5),
        ("Rec:SCStatesMsg", "SCStatesMsgRecorder", 0.5),
        ("", "PythonVariableLogger", 0.5),
    ]
    assert case["runtime"]["unscheduled_modules"] == [
        {"tag": "forgotten", "type": "ExtForceTorque"},
        {"tag": "Rec:SCStatesMsg", "type": "SCStatesMsgRecorder"},
    ]


def test_a_script_that_fails_shows_what_it_had_built(tmp_path: Path) -> None:
    report = inspect_script(
        tmp_path,
        "simulation.AddModelToTask('task', simpleNav.SimpleNav())",
        "simulation.InitializeSimulation()",
    )

    assert report["error"]["type"] == "BasiliskError"
    runtime = report["cases"][0]["runtime"]
    assert "scStateInMsg" in [item["name"] for item in runtime["unlinked_inputs"]]


def test_a_monte_carlo_is_built_once_and_its_archive_is_kept(tmp_path: Path) -> None:
    archive = tmp_path / "archive"
    archive.mkdir()
    (archive / "run0.data").write_text("the last campaign")
    report = inspect_script(
        tmp_path,
        "def execute(built):",
        "    built.ConfigureStopTime(macros.sec2nano(7))",
        "    built.ExecuteSimulation()",
        "campaign = Controller()",
        "campaign.setSimulationFunction(lambda: simulation)",
        "campaign.setExecutionFunction(execute)",
        "campaign.setExecutionCount(50)",
        "campaign.setThreadCount(4)",
        f"campaign.setArchiveDir({str(archive)!r})",
        "campaign.executeSimulations()",
    )

    assert report["cases"][0]["metadata"]["stop_time_s"] == pytest.approx(7.0)
    assert (archive / "run0.data").read_text() == "the last campaign"


@pytest.mark.parametrize(
    ("run", "missed"),
    [
        ("executeSimulations()", ["initial states", "sensors the same noise"]),
        ("setShouldDisperseSeeds(True); executeSimulations()", ["initial states"]),
        ("runInitialConditions([3])", []),
    ],
)
def test_a_campaign_is_read_for_what_it_leaves_the_same(
    tmp_path: Path, run: str, missed: list[str]
) -> None:
    report = inspect_script(
        tmp_path,
        "from Basilisk.simulation import spacecraft",
        "from Basilisk.utilities.MonteCarlo.Dispersions import UniformDispersion",
        "craft = spacecraft.Spacecraft()",
        "simulation.AddModelToTask('task', craft)",
        "navigator = simpleNav.SimpleNav()",
        "navigator.PMatrix = [[1e-3 * (i == j) for i in range(18)] for j in range(18)]",
        "navigator.walkBounds = [1.0] * 18",
        "navigator.scStateInMsg.subscribeTo(craft.scStateOutMsg)",
        "simulation.AddModelToTask('task', navigator)",
        "simulation.InitializeSimulation()",
        "campaign = Controller()",
        "campaign.setSimulationFunction(lambda: simulation)",
        "campaign.setExecutionFunction(lambda built: built.ExecuteSimulation())",
        "campaign.addDispersion(UniformDispersion('craft.hub.mHub', [1.0, 2.0]))",
        *(f"campaign.{call}" for call in run.split("; ")),
    )

    messages = [
        trap["message"]
        for trap in report["cases"][0]["runtime"]["traps"]
        if trap["trap"] == "wasted_campaign"
    ]
    assert len(messages) == len(missed)
    assert all(part in text for part, text in zip(missed, messages, strict=True))


def test_a_script_that_uses_other_processes_is_unsupported(tmp_path: Path) -> None:
    report = inspect_script(
        tmp_path, "import multiprocessing", "multiprocessing.Process().start()"
    )

    assert report["supported"] is False
    assert "another process" in report["reason"]


def test_inspection_timeout_is_structured(monkeypatch: pytest.MonkeyPatch) -> None:
    def time_out(*args, **kwargs):
        raise __import__("subprocess").TimeoutExpired("inspect", 0.01)

    monkeypatch.setattr("basilisk_tools.child.subprocess.run", time_out)

    report = inspect_scenario(FIXTURE_DIR / "instrumented.py", timeout_seconds=0.01)

    assert report["error"]["type"] == "TimeoutError"
