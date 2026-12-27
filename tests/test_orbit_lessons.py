"""Run the skill's claims about orbits, deprecated names and errors on Basilisk."""

import pickle
import subprocess
import sys
import warnings
from functools import cache
from types import SimpleNamespace

import numpy as np
import pytest
from Basilisk.architecture import bskLogging, messaging
from Basilisk.simulation import (
    dragDynamicEffector,
    exponentialAtmosphere,
    fuelTank,
    groundLocation,
    msisAtmosphere,
    planetEphemeris,
    spacecraft,
    spiceInterface,
    svIntegrators,
    zeroWindModel,
)
from Basilisk.utilities import (
    SimulationBaseClass,
    deprecated,
    macros,
    orbitalMotion,
    simIncludeGravBody,
    simSetPlanetEnvironment,
)
from Basilisk.utilities.supportDataTools.dataFetcher import DataFile, get_path
from flights import fly, make_craft, make_simulation

DAY_S = 86_400.0
RADIUS_M = 6_778_136.6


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
def position_after_a_day(
    step_s, rate_rad_s=orbitalMotion.OMEGA_EARTH, *, degree=0, precise=False
):
    """Fly a low orbit in Earth's field; return its place from Earth."""
    simulation = SimulationBaseClass.SimBaseClass()
    process = simulation.CreateNewProcess("process")
    process.addTask(simulation.CreateNewTask("task", macros.sec2nano(step_s)))
    ephemeris = turning_earth(rate_rad_s)
    factory = simIncludeGravBody.gravBodyFactory()
    earth = factory.createEarth()
    earth.isCentralBody = True
    if degree:
        earth.useSphericalHarmonicsGravityModel(
            str(get_path(DataFile.LocalGravData.GGM03S)), degree
        )
    earth.planetBodyInMsg.subscribeTo(ephemeris.planetOutMsgs[0])
    craft = spacecraft.Spacecraft()
    factory.addBodiesTo(craft)
    if precise:
        craft.setIntegrator(svIntegrators.svIntegratorRKF78(craft))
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


def test_a_turning_planet_does_not_disturb_an_orbit() -> None:
    turning, still = position_after_a_day(5.0), position_after_a_day(5.0, 0.0)
    assert np.linalg.norm(turning - still) < 0.05
    assert np.linalg.norm(turning - position_after_a_day(0.5)) < 0.05


@pytest.mark.parametrize("degree", [0, 8])
def test_the_integrator_sets_the_error_of_gravity(degree) -> None:
    def error_m(step_s, precise):
        flown = position_after_a_day(step_s, degree=degree, precise=precise)
        reference = position_after_a_day(5.0, degree=degree, precise=True)
        return np.linalg.norm(flown - reference)

    assert 5.0 < error_m(20.0, precise=False) < 15.0
    assert error_m(60.0, precise=False) > 1000.0
    assert error_m(20.0, precise=True) < 0.01
    assert error_m(60.0, precise=True) < 0.1


# Several bodies


def fly_low(
    *modules,
    earth=None,
    sun=None,
    drag=False,
    central=True,
    seconds=3600.0,
    step_s=10.0,
    boost=1.0,
    drag_arm_m=0.0,
) -> SimpleNamespace:
    """Start 400 km up, running modules that read the craft before it.

    The orbit is a circle unless the starting speed is boosted.
    """
    simulation = SimulationBaseClass.SimBaseClass()
    process = simulation.CreateNewProcess("process")
    process.addTask(simulation.CreateNewTask("task", macros.sec2nano(step_s)))
    factory = simIncludeGravBody.gravBodyFactory()
    planet = factory.createEarth()
    planet.isCentralBody = central
    if earth:
        planet.planetBodyInMsg.subscribeTo(earth.planetOutMsgs[0])
        simulation.AddModelToTask("task", earth, 3)
    if sun:
        factory.createSun().planetBodyInMsg.subscribeTo(sun)
    craft = spacecraft.Spacecraft()
    factory.addBodiesTo(craft)
    craft.setIntegrator(svIntegrators.svIntegratorRKF78(craft))
    craft.hub.r_CN_NInit = [RADIUS_M, 0.0, 0.0]
    craft.hub.v_CN_NInit = [0.0, boost * np.sqrt(planet.mu / RADIUS_M), 0.0]
    for module in modules:
        module.addSpacecraftToModel(craft.scStateOutMsg)
        simulation.AddModelToTask("task", module, 2)
    if drag:
        effector = dragDynamicEffector.DragDynamicEffector()
        effector.coreParams.projectedArea, effector.coreParams.dragCoeff = 1.0, 2.0
        effector.coreParams.comOffset = [drag_arm_m, 0.0, 0.0]
        for reader, module in zip(
            (effector.atmoDensInMsg, effector.windVelInMsg), modules, strict=False
        ):
            reader.subscribeTo(module.envOutMsgs[0])
        craft.addDynamicEffector(effector)
        simulation.AddModelToTask("task", effector, 1)
    simulation.AddModelToTask("task", craft, 0)
    simulation.InitializeSimulation()
    simulation.ConfigureStopTime(macros.sec2nano(seconds))
    simulation.ExecuteSimulation()
    state = craft.scStateOutMsg.read()
    return SimpleNamespace(
        position=np.array(state.r_BN_N),
        attitude=np.array(state.sigma_BN),
        speed=np.linalg.norm(state.v_BN_N),
        acceleration=np.array(state.nonConservativeAccelpntB_B),
    )


def test_the_sun_pulls_an_orbit_away_without_a_central_body() -> None:
    sun = messaging.SpicePlanetStateMsg().write(
        messaging.SpicePlanetStateMsgPayload(
            PositionVector=[orbitalMotion.AU * 1000.0, 0.0, 0.0]
        )
    )

    def pull_m(central):
        return np.linalg.norm(
            fly_low(sun=sun, central=central, seconds=10_800.0).position
            - fly_low(seconds=10_800.0).position
        )

    assert pull_m(central=True) < 100.0
    assert pull_m(central=False) > 100_000.0


def air(density=1e-11, scale_height_m=60_000.0):
    """Make an atmosphere with a given density 400 km up."""
    atmosphere = exponentialAtmosphere.ExponentialAtmosphere()
    atmosphere.planetRadius = RADIUS_M - 400e3
    atmosphere.scaleHeight = scale_height_m
    atmosphere.baseDensity = density * np.exp(400e3 / scale_height_m)
    return atmosphere


def test_a_moving_planet_is_read_a_step_ahead_of_the_spacecraft() -> None:
    def density(midpoint):
        earth, atmosphere = turning_earth(orbitalMotion.OMEGA_EARTH), air()
        atmosphere.planetPosInMsg.subscribeTo(earth.planetOutMsgs[0])
        atmosphere.setExtrapolateScStateToStepMidpoint(midpoint)
        fly_low(atmosphere, earth=earth)
        return atmosphere.envOutMsgs[0].read().neutralDensity

    # The orbit is circular, so the density should stay at 1e-11 kg/m^3.
    assert density(midpoint=False) < 0.02e-11
    assert density(midpoint=True) == pytest.approx(1e-11, rel=0.01)


def test_spice_puts_the_origin_at_the_barycenter() -> None:
    assert spiceInterface.SpiceInterface().zeroBase == "SSB"


# Air and ground


def measured_air(craft_messages, *, polar_radius=None):
    """Make the NRLMSISE-00 air of a quiet Sun; return it with its inputs."""
    model = msisAtmosphere.MsisAtmosphere()
    quiet = [4.0] * 21 + [70.0] * 2  # 21 Ap values, then two F10.7 values
    inputs = [
        messaging.SwDataMsg().write(messaging.SwDataMsgPayload(dataValue=value))
        for value in quiet
    ]
    for place, message in enumerate(inputs):
        model.swDataInMsgs[place].subscribeTo(message)
    if polar_radius:
        inputs.append(turning_at_origin())
        model.planetPosInMsg.subscribeTo(inputs[-1])
        model.setPlanetPolarRadius(polar_radius)
    for message in craft_messages:
        model.addSpacecraftToModel(message)
    return model, inputs


def densities(places, **how):
    """Return the air's density at each height (m) and latitude (degrees)."""
    crafts = []
    for height_m, latitude_deg in places:
        angle, radius = np.radians(latitude_deg), 6_378_136.6 + height_m
        crafts.append(
            make_craft(r_CN_NInit=[radius * np.cos(angle), 0.0, radius * np.sin(angle)])
        )
    model, inputs = measured_air([craft.scStateOutMsg for craft in crafts], **how)
    fly(make_simulation(1.0, *crafts, model), 0.0)
    assert inputs
    return np.array([message.read().neutralDensity for message in model.envOutMsgs])


def test_msis_air_is_too_thick_away_from_the_equator_until_flattened() -> None:
    places = [(400e3, latitude) for latitude in (0.0, 45.0, 90.0)]
    ratio = densities(places) / densities(places, polar_radius=6_356_752.3)
    assert ratio[0] == pytest.approx(1.0)
    assert 1.2 < ratio[1] < 1.4
    assert 1.4 < ratio[2] < 1.8


def test_msis_density_jumps_at_500_km() -> None:
    lower, below, above = densities(
        [(499_990.0, 45.0), (499_999.0, 45.0), (500_001.0, 45.0)]
    )
    assert 0.999 < below / lower < 1.0
    assert 1.001 < above / below < 1.03


@pytest.mark.parametrize("step_s", [20.0, 10.0])
def test_the_midpoint_setting_reads_air_too_high_in_a_circular_orbit(step_s) -> None:
    def density(midpoint):
        atmosphere = air()
        atmosphere.setExtrapolateScStateToStepMidpoint(midpoint)
        fly_low(atmosphere, step_s=step_s)
        return atmosphere.envOutMsgs[0].read().neutralDensity

    speed_squared = orbitalMotion.MU_EARTH * 1e9 / RADIUS_M
    raised_m = speed_squared * step_s**2 / (8 * RADIUS_M)
    assert raised_m == pytest.approx(400.0 * (step_s / 20.0) ** 2, rel=0.1)
    assert density(False) == pytest.approx(1e-11, rel=1e-4)
    assert density(True) == pytest.approx(
        1e-11 * np.exp(-raised_m / 60_000.0), rel=1e-4
    )


def test_the_ready_made_atmosphere_only_fits_near_the_ground() -> None:
    ready_made = exponentialAtmosphere.ExponentialAtmosphere()
    simSetPlanetEnvironment.exponentialAtmosphere(ready_made, "earth")
    measured, _inputs = measured_air([])
    fly_low(ready_made, measured, seconds=0.0)
    thin, real = (
        module.envOutMsgs[0].read().neutralDensity for module in (ready_made, measured)
    )
    assert 1e-13 < real < 1e-12
    assert thin < 1e-7 * real


@pytest.mark.parametrize(
    ("boost", "smallest", "largest"), [(1.0, 50.0, np.inf), (1.3, 0.0, 0.5)]
)
def test_over_whole_orbits_the_midpoint_setting_helps_drag_only_if_eccentric(
    boost, smallest, largest
) -> None:
    def position(step_s, midpoint):
        atmosphere = air(density=4e-14)  # for a spacecraft of 1 kg
        atmosphere.setExtrapolateScStateToStepMidpoint(midpoint)
        return fly_low(
            atmosphere, drag=True, step_s=step_s, boost=boost, seconds=DAY_S
        ).position

    truth = position(1.0, True)
    held_m, midpoint_m = (
        np.linalg.norm(position(20.0, midpoint) - truth) for midpoint in (False, True)
    )
    assert smallest < midpoint_m / held_m < largest


def test_the_midpoint_setting_helps_drag_in_a_short_attitude_run() -> None:
    def attitude(step_s, midpoint):
        atmosphere = air(density=4e-14)  # for a spacecraft of 1 kg
        atmosphere.setExtrapolateScStateToStepMidpoint(midpoint)
        # From 400 km up, the orbit climbs to 440 km.
        return fly_low(
            atmosphere,
            drag=True,
            drag_arm_m=0.1,
            step_s=step_s,
            boost=1.0015,
            seconds=1200.0,
        ).attitude

    truth = attitude(0.05, True)
    assert np.linalg.norm(truth) > 0.01
    held, midpoint = (
        np.linalg.norm(attitude(0.5, setting) - truth) for setting in (False, True)
    )
    assert midpoint < held / 5


def turning_at_origin():
    """Hold an Earth at the origin that turns about its z axis."""
    rate = orbitalMotion.OMEGA_EARTH
    return messaging.SpicePlanetStateMsg().write(
        messaging.SpicePlanetStateMsgPayload(
            J20002Pfix=np.eye(3).tolist(),
            J20002Pfix_dot=[[0.0, rate, 0.0], [-rate, 0.0, 0.0], [0.0, 0.0, 0.0]],
        )
    )


def test_air_turns_with_the_planet_only_through_a_wind_message() -> None:
    wind = zeroWindModel.ZeroWindModel()
    wind.planetPosInMsg.subscribeTo(turning_at_origin())
    still = fly_low(air(), drag=True, seconds=10.0)
    turning = fly_low(air(), wind, drag=True, seconds=10.0)
    air_speed = orbitalMotion.OMEGA_EARTH * RADIUS_M
    ratio = np.linalg.norm(turning.acceleration) / np.linalg.norm(still.acceleration)
    assert ratio == pytest.approx((1 - air_speed / still.speed) ** 2, rel=1e-3)


def test_air_stands_still_on_a_message_without_a_turning_rate() -> None:
    wind = zeroWindModel.ZeroWindModel()
    wind.planetPosInMsg.subscribeTo(
        messaging.SpicePlanetStateMsg().write(
            messaging.SpicePlanetStateMsgPayload(J20002Pfix=np.eye(3).tolist())
        )
    )
    fly_low(wind, seconds=10.0)
    assert not np.any(wind.envOutMsgs[0].read().v_air_N)


def test_a_ground_station_turns_only_with_a_planet_message() -> None:
    def moved_deg(earth):
        station = groundLocation.GroundLocation()
        station.specifyLocation(0.0, 0.0, 0.0)
        if earth:
            station.planetInMsg.subscribeTo(earth.planetOutMsgs[0])
        fly_low(station, earth=earth)
        place = station.currentGroundStateOutMsg.read().rHat_LP_N
        return np.degrees(np.arctan2(place[1], place[0]))

    assert moved_deg(None) == 0.0
    assert moved_deg(turning_earth(orbitalMotion.OMEGA_EARTH)) == pytest.approx(
        np.degrees(orbitalMotion.OMEGA_EARTH * 3600.0)
    )


# Time


def test_a_run_stops_at_the_last_step_before_its_stop_time() -> None:
    simulation = SimulationBaseClass.SimBaseClass()
    process = simulation.CreateNewProcess("process")
    process.addTask(simulation.CreateNewTask("task", macros.sec2nano(1.0)))
    simulation.InitializeSimulation()
    simulation.ConfigureStopTime(macros.sec2nano(2.5))
    simulation.ExecuteSimulation()
    assert simulation.TotalSim.CurrentNanos == macros.sec2nano(2.0)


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


@pytest.mark.parametrize(
    ("bodies", "survives"),
    [
        ("craft.gravField.gravBodies", False),
        ("list(craft.gravField.gravBodies)", True),
    ],
)
def test_a_loop_straight_over_a_vector_can_abort_python(bodies, survives) -> None:
    # Whether it does depends on the order of the imports.
    script = f"""
from Basilisk.simulation import spacecraft
from Basilisk.utilities import SimulationBaseClass
craft = spacecraft.Spacecraft()
for body in {bodies}:
    pass
"""
    finished = subprocess.run(
        [sys.executable, "-c", script], capture_output=True, text=True, check=False
    )
    assert (finished.returncode == 0) is survives, finished.stderr
    assert ("the GIL is released" in finished.stderr) is not survives
