"""Command-line entry point for Basilisk Tools."""

import json
from itertools import groupby
from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console
from rich.table import Table

from basilisk_tools import __version__
from basilisk_tools.batch import (
    DEFAULT_BATCH_DIRECTORY,
    DEFAULT_CASE_TIMEOUT_SECONDS,
    run_batch,
)
from basilisk_tools.doctor import collect_doctor_report
from basilisk_tools.inspection import (
    DEFAULT_INSPECTION_TIMEOUT_SECONDS,
    inspect_scenario,
)
from basilisk_tools.results import RunResult, RunStatus
from basilisk_tools.runner import (
    DEFAULT_RUNS_DIRECTORY,
    DEFAULT_TIMEOUT_SECONDS,
    run_scenario,
)
from basilisk_tools.verification import (
    DEFAULT_VERIFICATION_DIRECTORY,
    DEFAULT_VERIFICATION_TIMEOUT_SECONDS,
    verify_target,
)

app = typer.Typer(
    add_completion=False,
    help="Inspect, run, verify, and batch AVS Basilisk simulations.",
)
console = Console(soft_wrap=True)


@app.callback(invoke_without_command=True)
def main(
    ctx: typer.Context,
    version: Annotated[
        bool,
        typer.Option("--version", help="Show the installed version and exit."),
    ] = False,
) -> None:
    """Inspect, run, verify, and batch AVS Basilisk simulations."""
    if version:
        typer.echo(__version__)
        raise typer.Exit()

    if ctx.invoked_subcommand is None:
        typer.echo("Run 'bsk --help' to get started.")


def _render_dependency_table(title: str, dependencies: list[dict[str, object]]) -> None:
    table = Table(title=title)
    table.add_column("Dependency")
    table.add_column("Installed")
    table.add_column("Version")
    for dependency in dependencies:
        table.add_row(
            str(dependency["name"]),
            "yes" if dependency["installed"] else "no",
            str(dependency["version"] or "—"),
        )
    console.print(table)


@app.command()
def doctor(
    json_output: Annotated[
        bool,
        typer.Option("--json", help="Emit machine-readable JSON."),
    ] = False,
) -> None:
    """Check the Python and Basilisk environment."""
    report = collect_doctor_report()
    if json_output:
        typer.echo(json.dumps(report, indent=2, sort_keys=True))
    else:
        state = "ready" if report["ok"] else "not ready"
        console.print(f"Basilisk Tools environment: {state}")
        python = report["python"]
        basilisk = report["basilisk"]
        tools = report["basilisk_tools"]
        console.print(f"Python: {python['version']} ({python['executable']})")
        console.print(f"Basilisk: {basilisk['version'] or 'not installed'}")
        console.print(f"Basilisk Tools: {tools['version']}")
        _render_dependency_table(
            "Required dependencies", report["required_dependencies"]
        )
        _render_dependency_table(
            "Optional development dependencies", report["optional_dependencies"]
        )
        for message in report["errors"]:
            console.print(f"Error: {message}")

    if not report["ok"]:
        raise typer.Exit(code=1)


def _render_warnings(warnings: list[str]) -> None:
    for warning in warnings:
        console.print(f"Basilisk warning: {warning}", markup=False)


def _run_exit_code(result: RunResult) -> int:
    if result.status == RunStatus.SUCCESS:
        return 0
    if result.status == RunStatus.TIMEOUT:
        return 124
    if result.status == RunStatus.INTERRUPTED:
        return 130
    return result.exit_code if result.exit_code and result.exit_code > 0 else 1


@app.command("run")
def run_command(
    scenario: Annotated[
        Path,
        typer.Argument(
            exists=True,
            file_okay=True,
            dir_okay=False,
            readable=True,
            resolve_path=True,
            help="Trusted Python scenario to execute.",
        ),
    ],
    timeout: Annotated[
        float,
        typer.Option(
            "--timeout",
            min=0.01,
            help="Maximum execution time in seconds.",
        ),
    ] = DEFAULT_TIMEOUT_SECONDS,
    runs_dir: Annotated[
        Path,
        typer.Option(
            "--runs-dir",
            file_okay=False,
            help="Directory in which run artifacts are stored.",
        ),
    ] = DEFAULT_RUNS_DIRECTORY,
    json_output: Annotated[
        bool,
        typer.Option("--json", help="Emit machine-readable JSON."),
    ] = False,
) -> None:
    """Execute a trusted Python scenario in an isolated child process."""
    result = run_scenario(
        scenario,
        runs_directory=runs_dir,
        timeout_seconds=timeout,
    )
    if json_output:
        typer.echo(result.to_json())
    else:
        console.print(f"Run {result.run_id}: {result.status.value}")
        console.print(f"Elapsed: {result.elapsed_seconds:.3f} s")
        console.print(f"Artifacts: {result.artifacts['run_directory']}")
        if result.error:
            console.print(f"Error: {result.error.type}: {result.error.message}")
        _render_warnings(result.warnings)

    exit_code = _run_exit_code(result)
    if exit_code:
        raise typer.Exit(code=exit_code)


def _tool_result_exit_code(payload: dict[str, object]) -> int:
    if payload.get("error"):
        return 1
    if not payload.get("supported", True):
        return 2
    if payload.get("changes") or not payload.get("passed", True):
        return 3
    return 0


def _render_inspection(report: dict[str, object]) -> None:
    if report["error"]:
        error = report["error"]
        console.print(
            f"Inspection error: {error['type']}: {error['message']}", markup=False
        )
    elif not report["supported"]:
        console.print(f"Inspection unsupported: {report['reason']}")
    if report.get("cases"):
        console.print(f"Scenario: {report['scenario']}", markup=False)
    for case in report.get("cases", []):
        console.print(f"Case: {case['name']}", markup=False)
        if "stop_time_s" in case["metadata"]:
            console.print(f"  First run stops at {case['metadata']['stop_time_s']:g} s")
        _render_structure(case["runtime"])
        console.print(f"  Declared telemetry: {len(case['telemetry'])}")
    for limitation in report.get("limitations", []):
        console.print(f"Note: {limitation}")


def _module_name(module: dict[str, object]) -> str:
    return f"{module['tag'] or 'untagged'} ({module['type']})"


def _render_structure(runtime: dict[str, object]) -> None:
    if not runtime["supported"]:
        console.print(f"  Runtime inspection unavailable: {runtime['reason']}")
        return
    for (process, task, period), modules in groupby(
        runtime["modules"],
        key=lambda item: (item["process"], item["task"], item["task_period_s"]),
    ):
        console.print(f"  {process} / {task}, every {period:g} s", markup=False)
        for module in modules:
            console.print(
                f"  {module['execution_index']:>4}  {_module_name(module)}",
                markup=False,
            )
    console.print(f"  Message connections: {len(runtime['message_connections'])}")
    for title, inputs in (
        ("Unlinked inputs", runtime["unlinked_inputs"]),
        ("Unresolved inputs", runtime["unresolved_inputs"]),
    ):
        names = [f"{item['module']}.{item['name']}" for item in inputs]
        console.print(f"  {title}: {', '.join(names) or 'none'}", markup=False)
    names = [_module_name(module) for module in runtime["unscheduled_modules"]]
    console.print(f"  Unscheduled modules: {', '.join(names) or 'none'}", markup=False)
    for trap in runtime["traps"]:
        console.print(f"  Trap: {trap['message']}", markup=False)


@app.command("inspect")
def inspect_command(
    scenario: Annotated[
        Path,
        typer.Argument(
            exists=True,
            file_okay=True,
            dir_okay=False,
            readable=True,
            resolve_path=True,
            help="Trusted Python scenario to inspect.",
        ),
    ],
    timeout: Annotated[
        float,
        typer.Option("--timeout", min=0.01, help="Inspection timeout in seconds."),
    ] = DEFAULT_INSPECTION_TIMEOUT_SECONDS,
    json_output: Annotated[
        bool,
        typer.Option("--json", help="Emit machine-readable JSON."),
    ] = False,
) -> None:
    """Show the Basilisk structure a script builds, without running its simulation."""
    report = inspect_scenario(scenario, timeout_seconds=timeout)
    if json_output:
        typer.echo(json.dumps(report, indent=2, sort_keys=True))
    else:
        _render_inspection(report)

    exit_code = _tool_result_exit_code(report)
    if exit_code:
        raise typer.Exit(code=exit_code)


@app.command("verify")
def verify_command(
    target: Annotated[
        Path,
        typer.Argument(
            exists=True,
            readable=True,
            resolve_path=True,
            help="Instrumented scenario, run directory, or result JSON.",
        ),
    ],
    timeout: Annotated[
        float,
        typer.Option("--timeout", min=0.01, help="Verification timeout in seconds."),
    ] = DEFAULT_VERIFICATION_TIMEOUT_SECONDS,
    output_dir: Annotated[
        Path,
        typer.Option(
            "--output-dir",
            file_okay=False,
            help="Directory for new verification executions.",
        ),
    ] = DEFAULT_VERIFICATION_DIRECTORY,
    json_output: Annotated[
        bool,
        typer.Option("--json", help="Emit machine-readable JSON."),
    ] = False,
) -> None:
    """Run declared checks or read them from an existing run."""
    try:
        report = verify_target(
            target,
            verification_directory=output_dir,
            timeout_seconds=timeout,
        )
    except (OSError, ValueError, json.JSONDecodeError) as error:
        report = {
            "schema_version": 1,
            "supported": False,
            "scenario_path": str(target),
            "reason": str(error),
            "error": None,
        }

    if json_output:
        typer.echo(json.dumps(report, indent=2, sort_keys=True))
    elif report.get("error"):
        error = report["error"]
        console.print(f"Verification error: {error['type']}: {error['message']}")
    elif not report.get("supported", True):
        console.print(f"Verification unsupported: {report['reason']}")
    else:
        state = "PASS" if report["passed"] else "FAIL"
        console.print(f"Verification: {state} ({report['scenario']})")
        table = Table("Check", "Status", "Actual", "Expected", "Tolerance", "Units")
        for check in report["checks"]:
            table.add_row(
                str(check["name"]),
                "PASS" if check["passed"] else "FAIL",
                str(check["actual"]),
                str(check["expected"]),
                str(check["tolerance"]),
                str(check["units"] or "—"),
            )
        console.print(table)
        _render_warnings(report.get("warnings", []))
        if report.get("artifacts", {}).get("verification"):
            console.print(f"Report: {report['artifacts']['verification']}")

    exit_code = _tool_result_exit_code(report)
    if exit_code:
        raise typer.Exit(code=exit_code)


@app.command("batch")
def batch_command(
    scenario: Annotated[
        Path,
        typer.Argument(
            exists=True,
            dir_okay=False,
            readable=True,
            help="Python scenario that declares basilisk_tools_batch().",
        ),
    ],
    case: Annotated[
        list[str] | None,
        typer.Option("--case", help="Run only this case; repeat for more."),
    ] = None,
    against: Annotated[
        Path | None,
        typer.Option(
            "--against",
            exists=True,
            dir_okay=False,
            help="Saved values.json to compare with.",
        ),
    ] = None,
    tolerance: Annotated[
        float,
        typer.Option("--tolerance", min=0.0, help="Relative change to accept."),
    ] = 0.0,
    jobs: Annotated[
        int | None,
        typer.Option("--jobs", min=1, help="Cases at once; default one per CPU."),
    ] = None,
    timeout: Annotated[
        float,
        typer.Option("--timeout", min=0.01, help="Timeout per case in seconds."),
    ] = DEFAULT_CASE_TIMEOUT_SECONDS,
    output_dir: Annotated[
        Path,
        typer.Option("--output-dir", file_okay=False, help="Directory for batches."),
    ] = DEFAULT_BATCH_DIRECTORY,
    json_output: Annotated[
        bool,
        typer.Option("--json", help="Emit machine-readable JSON."),
    ] = False,
) -> None:
    """Run a scenario's cases in parallel and compare them with saved values."""
    report = run_batch(
        scenario,
        only=case,
        against=against,
        tolerance=tolerance,
        jobs=jobs,
        batch_directory=output_dir,
        timeout_seconds=timeout,
    )
    if json_output:
        typer.echo(json.dumps(report, indent=2, sort_keys=True))
    elif not report["supported"]:
        console.print(f"Batch unsupported: {report['reason']}")
    else:
        _render_batch(report)

    exit_code = _tool_result_exit_code(report)
    if exit_code:
        raise typer.Exit(code=exit_code)


def _render_batch(report: dict[str, object]) -> None:
    if report.get("cases"):
        table = Table("Case", "Seconds", "Result", "Basilisk warnings")
        for name, case in report["cases"].items():
            error = case["error"]
            table.add_row(
                name,
                f"{case['elapsed_seconds']:.1f}",
                f"{error['type']}: {error['message']}" if error else "ok",
                "\n".join(case["warnings"]),
            )
        console.print(table)
        console.print(f"Values: {report['artifacts']['values']}")
    if report["error"]:
        console.print(f"Error: {report['error']['message']}")
    if report.get("changes") is not None:
        console.print(f"Changes: {len(report['changes'])}")
        for change in report["changes"]:
            console.print(
                f"  {change['name']}: {change['saved']} -> {change['now']}",
                markup=False,
            )


if __name__ == "__main__":
    app()
