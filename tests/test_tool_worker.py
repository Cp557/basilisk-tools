import json
import sys
from pathlib import Path

import pytest
from Basilisk.utilities import SimulationBaseClass

from basilisk_tools import tool_worker
from basilisk_tools.instrumentation import load_batch

FIXTURE_DIR = Path(__file__).parent / "fixtures" / "scenarios"


def test_tool_worker_inspects_contract() -> None:
    payload = tool_worker.execute("inspect", FIXTURE_DIR / "instrumented.py")

    assert payload["supported"] is True
    assert payload["cases"][0]["runtime"]["modules"][0]["tag"] == "testSpacecraft"


def test_tool_worker_verifies_contract(tmp_path: Path) -> None:
    payload = tool_worker.execute(
        "verify", FIXTURE_DIR / "instrumented.py", output_dir=tmp_path
    )

    assert payload["passed"] is True
    assert payload["checks"][0]["actual"] == 42.0
    assert Path(payload["artifacts"]["evidence"]).is_file()


def test_tool_worker_inspects_an_ordinary_script(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("sys.argv", [])
    monkeypatch.setattr("sys.path", sys.path.copy())
    run = SimulationBaseClass.SimBaseClass.ExecuteSimulation

    payload = tool_worker.execute("inspect", FIXTURE_DIR / "ordinary.py")

    assert payload["cases"][0]["runtime"]["modules"][0]["tag"] == "force"
    assert SimulationBaseClass.SimBaseClass.ExecuteSimulation is run


@pytest.mark.parametrize("operation", ["verify", "batch"])
def test_tool_worker_reports_unsupported_standard_scenario(operation: str) -> None:
    payload = tool_worker.execute(operation, FIXTURE_DIR / "success.py")

    assert payload["supported"] is False
    assert "does not declare" in payload["reason"]
    assert payload["error"] is None


def test_tool_worker_lists_and_runs_batch_cases(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("BSK_ARTIFACTS_DIR", str(tmp_path))
    scenario = FIXTURE_DIR / "batch.py"

    listing = tool_worker.execute("batch", scenario)
    case = tool_worker.execute("batch", scenario, case="steady")

    assert listing["cases"] == list(load_batch(scenario))
    assert case["values"] == {"position_m": [7.0e6, 0.0], "samples": 3}


def test_tool_worker_structures_operation_errors() -> None:
    payload = tool_worker.execute("verify", FIXTURE_DIR / "instrumented.py")

    assert payload["error"]["type"] == "ValueError"


def test_tool_worker_main_writes_response(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    response = tmp_path / "response.json"
    monkeypatch.setattr(
        "sys.argv",
        [
            "tool_worker",
            "inspect",
            "--response",
            str(response),
            str(FIXTURE_DIR / "instrumented.py"),
        ],
    )

    tool_worker.main()

    assert json.loads(response.read_text())["supported"] is True
