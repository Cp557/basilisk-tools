"""Run an ordinary script as far as its first simulation run, and stop there."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from multiprocessing.process import BaseProcess
from pathlib import Path
from typing import Any
from unittest.mock import patch

from basilisk_tools.traps import Campaign
from basilisk_tools.worker import run_as_main


class FirstRun(BaseException):
    """Leave the script; as a BaseException it passes the script's own handlers."""

    def __init__(self, simulation: Any) -> None:
        super().__init__("The script reached its first run.")
        self.simulation = simulation
        self.campaign: Campaign | None = None


class OtherProcess(BaseException):
    """The script was about to work in another process, out of sight."""


def _stop_at_run(simulation: Any) -> None:
    raise FirstRun(simulation)


def _stop_at_process(process: BaseProcess) -> None:
    raise OtherProcess


def _run_base_case(controller: Any) -> None:
    """Build and run a Monte Carlo's simulation, with only its seeds dispersed.

    Basilisk itself would first delete the archive of the last Monte Carlo.
    """
    from Basilisk.utilities.MonteCarlo.Controller import SimulationExecutor

    parameters = controller.simParams
    simulation = _build_case(parameters)
    if parameters.shouldDisperseSeeds:
        seeds = SimulationExecutor.disperseSeeds(simulation)
        SimulationExecutor.populateSeeds(simulation, seeds)
    campaign = Campaign(
        disperses_built=bool(parameters.dispersions)
        and simulation.simulationInitialized,
        disperses_noise=parameters.shouldDisperseSeeds,
    )
    try:
        _run_case(parameters, simulation)
    except FirstRun as first_run:
        first_run.campaign = campaign
        raise


def _run_saved_case(controller: Any, _cases: Any) -> None:
    """Build and run a simulation whose dispersions and seeds a file holds."""
    _run_case(controller.simParams, _build_case(controller.simParams))


def _build_case(parameters: Any) -> Any:
    simulation = parameters.creationFunction()
    if parameters.configureFunction is not None:
        parameters.configureFunction(simulation)
    return simulation


def _run_case(parameters: Any, simulation: Any) -> None:
    try:
        parameters.executionFunction(simulation)
    except TypeError:
        parameters.executionFunction(simulation, parameters.filename)


@contextmanager
def _stopping() -> Iterator[None]:
    from Basilisk.utilities.MonteCarlo.Controller import Controller
    from Basilisk.utilities.SimulationBaseClass import SimBaseClass

    with (
        patch.object(SimBaseClass, "ExecuteSimulation", _stop_at_run),
        patch.object(Controller, "executeSimulations", _run_base_case),
        patch.object(Controller, "runInitialConditions", _run_saved_case),
        patch.object(BaseProcess, "start", _stop_at_process),
    ):
        yield


def run_to_first_run(path: Path) -> None:
    """Raise `FirstRun` where the script first runs a simulation.

    The exception's traceback keeps the script's modules alive, so read the
    simulation while handling it.
    """
    with _stopping():
        run_as_main(path)
