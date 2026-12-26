import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from basilisk_tools.batch import find_changes, run_batch
from basilisk_tools.cli import app
from basilisk_tools.instrumentation import load_batch

ROOT = Path(__file__).parents[1]
FIXTURE = ROOT / "tests/fixtures/scenarios/batch.py"
REFERENCE = ROOT / "examples/orbit_propagation/scenario.py"


def test_parallel_cases_give_the_same_numbers_as_one_at_a_time(tmp_path) -> None:
    alone = run_batch(REFERENCE, jobs=1, batch_directory=tmp_path)
    assert alone["error"] is None
    together = run_batch(
        REFERENCE,
        jobs=2,
        against=Path(alone["artifacts"]["values"]),
        batch_directory=tmp_path,
    )

    assert set(together["cases"]) == {"point-mass", "j2"}
    assert together["error"] is None
    assert together["changes"] == []


def test_one_failed_case_leaves_the_others_and_their_files(tmp_path) -> None:
    report = run_batch(FIXTURE, batch_directory=tmp_path, timeout_seconds=5)

    errors = {name: case["error"] for name, case in report["cases"].items()}
    assert errors["steady"] is None
    assert errors["broken"]["message"] == "intentional case failure"
    assert errors["not-a-number"]["type"] == "ValueError"
    assert errors["slow"]["type"] == "TimeoutError"
    assert errors["logged-error"] == {
        "type": "BasiliskError",
        "message": "intentional Basilisk error",
    }
    assert report["cases"]["logged-error"]["warnings"] == ["intentional warning"]
    assert "code -6" in errors["crash"]["message"]
    assert "last words" in errors["crash"]["message"]
    assert errors["no-values"]["type"] == "TypeError"
    assert report["error"]["message"].startswith("6 of 7 cases failed")

    directory = Path(report["artifacts"]["batch_directory"])
    assert (directory / "steady/notes.txt").read_text() == "kept\n"
    assert (directory / "steady/stdout.log").read_text() == "steady case\n"
    values = json.loads(Path(report["artifacts"]["values"]).read_text())
    assert list(values) == ["steady"]


def invoke(*options: str):
    return CliRunner().invoke(app, ["batch", str(FIXTURE), *options])


def test_batch_reports_a_change_against_saved_values(tmp_path, monkeypatch) -> None:
    saved = tmp_path / "saved.json"
    kept = {"steady": {"position_m": [7.0e6, 0.0], "samples": 3}, "slow": {"x": 1}}
    saved.write_text(json.dumps(kept))
    options = ("--case", "steady", "--output-dir", str(tmp_path / "batches"))
    against = (*options, "--against", str(saved))

    assert invoke(*against).exit_code == 0

    monkeypatch.setenv("BATCH_TEST_SHIFT", "0.5")
    changed = invoke(*against, "--json")
    assert changed.exit_code == 3
    assert json.loads(changed.stdout)["changes"] == [
        {
            "name": "steady.position_m",
            "saved": [7.0e6, 0.0],
            "now": [7.0e6, 0.5],
        }
    ]
    assert "steady.position_m" in invoke(*against).stdout
    assert invoke(*against, "--tolerance", "1e-6").exit_code == 0


def test_batch_explains_what_it_cannot_run(tmp_path) -> None:
    unknown = invoke("--case", "missing")
    assert unknown.exit_code == 1
    assert "No case named missing" in unknown.stdout

    damaged = tmp_path / "saved.json"
    damaged.write_text("{")
    assert invoke("--against", str(damaged)).exit_code == 1

    standard = str(FIXTURE.with_name("success.py"))
    unsupported = CliRunner().invoke(app, ["batch", standard])
    assert unsupported.exit_code == 2
    assert "basilisk_tools_batch" in unsupported.stdout


@pytest.mark.parametrize(
    ("saved", "now", "names"),
    [
        ({"a": 1.0}, {"a": 1.0 + 1e-9}, []),
        ({"a": 1.0}, {"a": 1.0 + 1e-3}, ["a"]),
        ({"a": 1.0}, {}, ["a"]),
        ({}, {"a": {"b": 1.0}}, ["a"]),
        ({"a": {"b": "x"}}, {"a": {"b": "y"}}, ["a.b"]),
        ({"a": [1.0, 2.0]}, {"a": [1.0]}, ["a"]),
        ({"a": [1.0, 0.0]}, {"a": [1.0, 1e-9]}, []),
        ({"a": []}, {"a": []}, []),
    ],
)
def test_changes_are_named_and_relative(saved, now, names) -> None:
    assert [change["name"] for change in find_changes(saved, now, 1e-6)] == names


def test_case_names_must_be_usable_as_directories(tmp_path) -> None:
    scenario = tmp_path / "scenario.py"
    scenario.write_text('def basilisk_tools_batch():\n    return {"../up": dict}\n')

    with pytest.raises(ValueError, match="../up"):
        load_batch(scenario)
