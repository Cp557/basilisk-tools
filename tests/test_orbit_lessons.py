"""Run the skill's claims about orbits, deprecated names and errors on Basilisk."""

import pickle
import warnings
from functools import cache

import numpy as np
import pytest
from Basilisk.architecture import bskLogging
from Basilisk.simulation import fuelTank, planetEphemeris, spacecraft
from Basilisk.utilities import (
    SimulationBaseClass,
    deprecated,
    macros,
    orbitalMotion,
    simIncludeGravBody,
)

DAY_S = 86_400.0


def turning_earth(rate_rad_s):
    earth = planetEphemeris.PlanetEphemeris()
    earth.setPlanetNames(planetEphemeris.StringVector(["earth"]))
    orbit = planetEphemeris.ClassicElements()
    orbit.a = orbitalMotion.AU * 1000.0
    orbit.e = orbit.i = orbit.Omega = orbit.omega = orbit.f = 0.0
    earth.planetElements = planetEphemeris.classicElementVector([orbit])
    earth.rightAscension = planetEphemeris.DoubleVector([0.0])
    earth.declination = planetEphemeris.DoubleVector([np.pi / 2])
    earth.lst0 = planetEphemeris.DoubleVector([0.0])
    earth.rotRate = planetEphemeris.DoubleVector([rate_rad_s])
    return earth


@cache
def position_after_a_day(step_s, rate_rad_s=orbitalMotion.OMEGA_EARTH):
    """Fly a low orbit about a point-mass Earth; return its place from Earth."""
    simulation = SimulationBaseClass.SimBaseClass()
    process = simulation.CreateNewProcess("process")
    process.addTask(simulation.CreateNewTask("task", macros.sec2nano(step_s)))
    ephemeris = turning_earth(rate_rad_s)
    factory = simIncludeGravBody.gravBodyFactory()
    earth = factory.createEarth()
    earth.isCentralBody = True
    earth.planetBodyInMsg.subscribeTo(ephemeris.planetOutMsgs[0])
    craft = spacecraft.Spacecraft()
    factory.addBodiesTo(craft)
    elements = orbitalMotion.ClassicElements()
    elements.a, elements.e, elements.i = 7.0e6, 0.001, np.radians(55.0)
    elements.Omega, elements.omega, elements.f = 0.7, 0.5, 0.0
    craft.hub.r_CN_NInit, craft.hub.v_CN_NInit = orbitalMotion.elem2rv(
        earth.mu, elements
    )
    simulation.AddModelToTask("task", ephemeris, 2)
    simulation.AddModelToTask("task", craft, 1)
    simulation.InitializeSimulation()
    simulation.ConfigureStopTime(macros.sec2nano(DAY_S))
    simulation.ExecuteSimulation()
    return np.subtract(
        craft.scStateOutMsg.read().r_BN_N,
        ephemeris.planetOutMsgs[0].read().PositionVector,
    )


def test_a_turning_planet_shifts_an_orbit_by_the_square_of_the_step() -> None:
    settled = position_after_a_day(0.5)
    errors_m = [
        np.linalg.norm(position_after_a_day(step_s) - settled) for step_s in (5.0, 2.5)
    ]
    assert errors_m[0] == pytest.approx(28.0, rel=0.05)
    assert errors_m[0] / errors_m[1] == pytest.approx(4.0, rel=0.05)


def test_the_shift_comes_from_the_turning() -> None:
    still = np.linalg.norm(
        position_after_a_day(5.0, 0.0) - position_after_a_day(2.5, 0.0)
    )
    assert still < 0.05


def test_a_tank_is_placed_through_its_setter() -> None:
    assert vars(fuelTank.FuelTank)["r_TB_B"].removalDate == "2027/06/22"
    tank = fuelTank.FuelTank()
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        tank.setR_TB_B([[1.0], [2.0], [3.0]])
    assert tank.getR_TB_B() == [[1.0], [2.0], [3.0]]
    with pytest.warns(
        (deprecated.BSKDeprecationWarning, deprecated.BSKUrgentDeprecationWarning),
        match="r_TB_B will be removed",
    ):
        tank.r_TB_B = [[4.0], [5.0], [6.0]]


def test_a_basilisk_error_cannot_leave_a_worker_process() -> None:
    with pytest.raises(bskLogging.BasiliskError) as caught:
        bskLogging.BSKLogger().bskError("intentional")
    with pytest.raises(pickle.PicklingError):
        pickle.dumps(caught.value)
