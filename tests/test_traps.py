"""Check that each trap is named where it does harm on Basilisk, and only there."""

import gc
from itertools import permutations
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from Basilisk.architecture import messaging, sysModel
from Basilisk.simulation import (
    coarseSunSensor,
    constraintDynamicEffector,
    exponentialAtmosphere,
    extForceTorque,
    groundLocation,
    imuSensor,
    magneticFieldWMM,
    magnetometer,
    msisAtmosphere,
    partitionedStorageUnit,
    planetNav,
    simpleBattery,
    simpleInstrument,
    simpleNav,
    simplePowerSink,
    simpleSolarPanel,
    simpleVoltEstimator,
    spaceToGroundTransmitter,
    spiceInterface,
    starTracker,
    tempMeasurement,
    thrusterStateEffector,
    zeroWindModel,
)
from Basilisk.utilities import (
    orbitalMotion,
    simIncludeGravBody,
    simSetPlanetEnvironment,
)
from Basilisk.utilities.supportDataTools.dataFetcher import DataFile, get_path
from flights import INERTIA, fly, make_craft, make_simulation

from basilisk_tools.inspection import inspect_scenario, inspect_simulation
from basilisk_tools.traps import NOISE_SIZES, SAME_DRAWS, Campaign

STEP_S = 0.1


def traps_in(simulation: Any, campaign: Campaign | None = None) -> list[str]:
    gc.collect()
    return [trap["trap"] for trap in inspect_simulation(simulation, campaign)["traps"]]


def traps(*modules: Any) -> list[str]:
    return traps_in(make_simulation(STEP_S, *modules))


def orbiting_craft(height_m: float = 400e3, body: str = "Earth") -> Any:
    bodies = simIncludeGravBody.gravBodyFactory()
    planet = getattr(bodies, f"create{body}")()
    planet.isCentralBody = True
    radius = planet.radEquator + height_m
    craft = make_craft(
        r_CN_NInit=[radius, 0.0, 0.0],
        v_CN_NInit=[0.0, np.sqrt(planet.mu / radius), 0.0],
    )
    bodies.addBodiesTo(craft)
    return craft


# Schedule


class Ramp(sysModel.SysModel):
    """Send a torque equal to the number of this module's updates so far."""

    def __init__(self) -> None:
        super().__init__()
        self.torqueOutMsg = messaging.CmdTorqueBodyMsg()
        self.count = -1

    def UpdateState(self, now_ns: int) -> None:
        self.count += 1
        torque = messaging.CmdTorqueBodyMsgPayload(
            torqueRequestBody=[0.0, 0.0, self.count]
        )
        self.torqueOutMsg.write(torque, now_ns, self.moduleID)


@pytest.mark.parametrize("order", list(permutations(("producer", "effector", "craft"))))
def test_an_effector_is_late_only_where_the_order_delays_it(order) -> None:
    craft, producer = make_craft(), Ramp()
    effector = extForceTorque.ExtForceTorque()
    effector.cmdTorqueInMsg.subscribeTo(producer.torqueOutMsg)
    craft.addDynamicEffector(effector)
    modules = {"producer": producer, "effector": effector, "craft": craft}
    simulation = make_simulation(STEP_S, *(modules[name] for name in order))
    named = traps_in(simulation)
    fly(simulation, 10 * STEP_S)
    turned = craft.scStateOutMsg.read().omega_BN_B[2] * INERTIA[2, 2] / STEP_S
    # Each of the ten steps should use the newest torque sent before it.
    leads = order.index("producer") < order.index("craft")
    newest = np.arange(1, 11) if leads else np.arange(10)
    late = np.maximum(newest - 1, 0)
    assert turned == pytest.approx(sum(late if named else newest))
    assert named in ([], ["late_effector"])


def test_modules_left_off_every_task_are_named(tmp_path: Path) -> None:
    script = tmp_path / "script.py"
    script.write_text(
        """
from Basilisk.architecture import messaging
from Basilisk.simulation import extForceTorque, simpleNav, spacecraft
from Basilisk.utilities import SimulationBaseClass, macros

simulation = SimulationBaseClass.SimBaseClass()
simulation.CreateNewProcess("process").addTask(
    simulation.CreateNewTask("task", macros.sec2nano(1.0))
)
craft = spacecraft.Spacecraft()
simulation.AddModelToTask("task", craft)
command = messaging.CmdTorqueBodyMsg()
twist = extForceTorque.ExtForceTorque()
twist.ModelTag = "twist"
twist.cmdTorqueInMsg.subscribeTo(command)
craft.addDynamicEffector(twist)
first, second = simpleNav.SimpleNav(), simpleNav.SimpleNav()
first.ModelTag, second.ModelTag = "first", "second"
first.scStateInMsg.subscribeTo(craft.scStateOutMsg)
unread = first.transOutMsg.recorder()
read = first.attOutMsg.recorder()
simulation.AddModelToTask("task", read)
written = second.attOutMsg.recorder()
simulation.AddModelToTask("task", written)
second.attOutMsg.write(messaging.NavAttMsgPayload())
simulation.InitializeSimulation()
simulation.ConfigureStopTime(100)
simulation.ExecuteSimulation()
""",
        encoding="utf-8",
    )
    report = inspect_scenario(script)
    messages = [trap["message"] for trap in report["cases"][0]["runtime"]["traps"]]
    assert [message.split(",")[0] for message in messages] == [
        "The run stops at 1e-07 s",
        "twist (ExtForceTorque) is on no task",
        "Rec:NavTransMsg (NavTransMsgRecorder) is on no task",
        "first (SimpleNav) is on no task",
    ]


# Dynamics


def test_an_effector_on_no_spacecraft_does_nothing() -> None:
    craft, twist = make_craft(), extForceTorque.ExtForceTorque()
    twist.extTorquePntB_B = [0.0, 0.0, 1.0]
    simulation = make_simulation(STEP_S, twist, craft)
    fly(simulation, 1.0)
    assert craft.scStateOutMsg.read().omega_BN_B[2] == 0.0
    assert traps_in(simulation) == ["loose_effector"]
    craft.addDynamicEffector(twist)
    assert traps(twist, craft) == []


def test_a_joint_needs_its_spacecraft_synced() -> None:
    first, second = make_craft(), make_craft(r_CN_NInit=[1.0, 0.0, 0.0])
    joint = constraintDynamicEffector.ConstraintDynamicEffector()
    joint.setR_P1B1_B1([0.5, 0.0, 0.0])
    joint.setR_P2B2_B2([-0.5, 0.0, 0.0])
    joint.setR_P2P1_B1Init([0.0, 0.0, 0.0])
    joint.setAlpha(1.0)
    joint.setBeta(1.0)
    for craft in (first, second):
        craft.addDynamicEffector(joint)
    assert traps(joint, first, second) == ["joint_without_sync"]
    first.syncDynamicsIntegration(second)
    assert traps(joint, first, second) == []


@pytest.mark.parametrize("cutoff_rad_s", [0.0, 100.0])
def test_a_state_effector_thruster_needs_a_cutoff(cutoff_rad_s) -> None:
    craft = make_craft()
    config = thrusterStateEffector.THRSimConfig()
    config.thrLoc_B, config.thrDir_B = [[0.0]] * 3, [[1.0], [0.0], [0.0]]
    config.MaxThrust, config.steadyIsp = 1.0, 200.0
    config.cutoffFrequency = cutoff_rad_s
    thrusters = thrusterStateEffector.ThrusterStateEffector()
    thrusters.addThruster(config)
    craft.addStateEffector(thrusters)
    expected = [] if cutoff_rad_s else ["thruster_without_cutoff"]
    assert traps(thrusters, craft) == expected


# Orbit


def ephemeris(zero_base: str) -> Any:
    planets = spiceInterface.SpiceInterface()
    planets.addPlanetNames(spiceInterface.StringVector(["earth", "sun"]))
    planets.zeroBase = zero_base
    return planets


@pytest.mark.parametrize(
    ("connected", "zero_base", "central", "expected"),
    [
        (False, "earth", True, ["bodies_at_the_origin"]),
        (True, "earth", False, ["falling_origin"]),
        (True, "earth", True, []),
        (True, "SSB", False, []),
    ],
)
def test_the_sun_needs_a_place_and_a_central_body(
    connected, zero_base, central, expected
) -> None:
    planets = ephemeris(zero_base)
    bodies = simIncludeGravBody.gravBodyFactory()
    earth, sun = bodies.createEarth(), bodies.createSun()
    earth.isCentralBody = central
    if connected:
        for body, message in zip((earth, sun), planets.planetStateOutMsgs, strict=True):
            body.planetBodyInMsg.subscribeTo(message)
    craft = make_craft(r_CN_NInit=[7e6, 0.0, 0.0])
    bodies.addBodiesTo(craft)
    assert traps(planets, craft) == expected


@pytest.mark.parametrize(
    ("order", "zero_base", "midpoint", "stale"),
    [
        (("planets", "air", "craft"), "SSB", False, True),
        (("craft", "air", "planets"), "SSB", False, True),
        (("planets", "craft", "air"), "SSB", False, False),
        (("air", "planets", "craft"), "SSB", False, False),
        (("planets", "air", "craft"), "SSB", True, False),
        (("planets", "air", "craft"), "earth", False, False),
    ],
)
def test_a_planet_is_stale_only_where_the_density_is_wrong(
    order, zero_base, midpoint, stale
) -> None:
    planets, craft = ephemeris(zero_base), orbiting_craft()
    craft.gravField.gravBodies[0].planetBodyInMsg.subscribeTo(
        planets.planetStateOutMsgs[0]
    )
    air = exponentialAtmosphere.ExponentialAtmosphere()
    air.planetRadius = 6378136.6
    air.baseDensity, air.scaleHeight = 1e-11 * np.exp(400 / 60), 60e3
    air.planetPosInMsg.subscribeTo(planets.planetStateOutMsgs[0])
    air.addSpacecraftToModel(craft.scStateOutMsg)
    air.setExtrapolateScStateToStepMidpoint(midpoint)
    modules = {"planets": planets, "craft": craft, "air": air}
    simulation = make_simulation(10.0, *(modules[name] for name in order))
    assert traps_in(simulation) == (["stale_planet"] if stale else [])
    fly(simulation, 1000.0)
    density = air.envOutMsgs[0].read().neutralDensity
    # The orbit is circular, so the density should stay at 1e-11 kg/m^3.
    assert (abs(density / 1e-11 - 1) < 0.02) is not stale


@pytest.mark.parametrize(
    ("height_m", "expected"), [(150e3, []), (400e3, ["ground_air_in_orbit"])]
)
def test_ground_air_is_named_in_orbit(height_m, expected) -> None:
    craft = orbiting_craft(height_m)
    air = exponentialAtmosphere.ExponentialAtmosphere()
    simSetPlanetEnvironment.exponentialAtmosphere(air, "earth")
    air.addSpacecraftToModel(craft.scStateOutMsg)
    assert traps(air, craft) == expected


@pytest.mark.parametrize(
    ("inclination_deg", "polar_radius_m", "expected"),
    [
        (90.0, None, ["air_of_a_round_earth"]),
        (90.0, 6_356_752.3, []),
        (5.0, None, []),
    ],
)
def test_air_of_a_round_earth_is_named_off_the_equator(
    inclination_deg, polar_radius_m, expected
) -> None:
    # tests/test_orbit_lessons.py shows how much too thick this air is.
    craft, air = orbiting_craft(), msisAtmosphere.MsisAtmosphere()
    # A lone body is central even when a script does not say so.
    craft.gravField.gravBodies[0].isCentralBody = False
    speed, angle = craft.hub.v_CN_NInit[1][0], np.radians(inclination_deg)
    craft.hub.v_CN_NInit = [0.0, speed * np.cos(angle), speed * np.sin(angle)]
    weather = messaging.SwDataMsg().write(messaging.SwDataMsgPayload(dataValue=70.0))
    for place in range(23):
        air.swDataInMsgs[place].subscribeTo(weather)
    if polar_radius_m:
        air.setPlanetPolarRadius(polar_radius_m)
        air.planetPosInMsg.subscribeTo(message_at([0.0, 0.0, 0.0]))
    air.addSpacecraftToModel(craft.scStateOutMsg)
    assert traps(air, craft) == expected


@pytest.mark.parametrize(
    ("rate", "expected"),
    [
        (None, []),
        (orbitalMotion.OMEGA_EARTH, ["wind_turned_by_hand"]),
        # Someone who sets no turning at all means it.
        (0.0, []),
    ],
)
def test_a_wind_turned_by_hand_misses_the_true_pole(rate, expected) -> None:
    planets, craft = ephemeris("earth"), orbiting_craft()
    planets.UTCCalInit = "2026 DEC 27 12:00:00 (UTC)"
    pole_m = 6_778_136.6
    craft.hub.r_CN_NInit = [0.0, 0.0, pole_m]
    wind = zeroWindModel.ZeroWindModel()
    wind.planetPosInMsg.subscribeTo(planets.planetStateOutMsgs[0])
    wind.addSpacecraftToModel(craft.scStateOutMsg)
    if rate is not None:
        wind.setPlanetOmega_N([0.0, 0.0, rate])
    simulation = make_simulation(STEP_S, planets, wind, craft)
    assert traps_in(simulation) == expected
    fly(simulation, STEP_S)
    # The true pole is off the z axis, so the air above that axis moves.
    off_deg = np.degrees(
        np.linalg.norm(wind.envOutMsgs[0].read().v_air_N)
        / (orbitalMotion.OMEGA_EARTH * pole_m)
    )
    assert off_deg == pytest.approx(0.15 if rate is None else 0.0, abs=0.01)


# Environment, sensors, and power


def message_at(position: list[float]) -> Any:
    payload = messaging.SpicePlanetStateMsgPayload(
        PositionVector=position, J20002Pfix=np.eye(3).tolist()
    )
    return messaging.SpicePlanetStateMsg().write(payload)


@pytest.mark.parametrize(
    ("body", "connected", "expected"),
    [
        ("Earth", False, ["no_shadow"]),
        ("Earth", True, []),
        # Nothing can shade a spacecraft that orbits the Sun.
        ("Sun", False, []),
    ],
)
def test_a_panel_near_a_planet_needs_an_eclipse(body, connected, expected) -> None:
    craft, panel = orbiting_craft(1e11, body), simpleSolarPanel.SimpleSolarPanel()
    panel.setPanelParameters([1.0, 0.0, 0.0], 1.0, 0.3)
    panel.sunInMsg.subscribeTo(message_at([1.5e11, 0.0, 0.0]))
    panel.stateInMsg.subscribeTo(craft.scStateOutMsg)
    if connected:
        panel.sunEclipseInMsg.subscribeTo(messaging.EclipseMsg())
    assert traps(craft, panel) == expected


def test_a_station_needs_a_planet_and_an_elevation_in_radians() -> None:
    craft, station = orbiting_craft(), groundLocation.GroundLocation()
    station.specifyLocation(0.0, 0.0, 0.0)
    station.minimumElevation = 10.0
    station.addSpacecraftToModel(craft.scStateOutMsg)
    simulation = make_simulation(STEP_S, craft, station)
    fly(simulation, STEP_S)
    # The spacecraft is overhead.
    assert station.accessOutMsgs[0].read().hasAccess == 0
    assert traps_in(simulation) == ["still_station", "still_station"]
    station.minimumElevation = np.radians(10.0)
    station.planetInMsg.subscribeTo(message_at([0.0, 0.0, 0.0]))
    simulation = make_simulation(STEP_S, craft, station)
    fly(simulation, STEP_S)
    assert station.accessOutMsgs[0].read().hasAccess == 1
    assert traps_in(simulation) == []


def test_a_magnetic_field_needs_a_date() -> None:
    craft, field = orbiting_craft(), magneticFieldWMM.MagneticFieldWMM()
    field.configureWMMFile(str(get_path(DataFile.MagneticFieldData.WMM)))
    field.addSpacecraftToModel(craft.scStateOutMsg)
    assert traps(field, craft) == ["field_of_2019"]
    field.epochDateFractionalYear = 2026.5
    assert traps(field, craft) == []


def make_sensor(kind: str, craft: Any, noise: float, seed: int | None) -> tuple:
    """Make a sensor of a constant; return it, its output message, and one field."""
    state = craft.scStateOutMsg
    diagonal = {"SimpleNav": 18, "PlanetNav": 12, "SimpleVoltEstimator": 1}
    matrix = (noise * np.eye(diagonal.get(kind, 3))).tolist()
    if kind == "SimpleNav":
        sensor = simpleNav.SimpleNav()
        sensor.scStateInMsg.subscribeTo(state)
        output = sensor.transOutMsg, "r_BN_N"
    elif kind == "PlanetNav":
        sensor = planetNav.PlanetNav()
        sensor.ephemerisInMsg.subscribeTo(
            messaging.EphemerisMsg().write(messaging.EphemerisMsgPayload())
        )
        output = sensor.ephemerisOutMsg, "r_BdyZero_N"
    elif kind == "StarTracker":
        sensor = starTracker.StarTracker()
        sensor.scStateInMsg.subscribeTo(state)
        output = sensor.sensorOutMsg, "qInrtl2Case"
    elif kind == "ImuSensor":
        sensor = imuSensor.ImuSensor()
        sensor.scStateInMsg.subscribeTo(state)
        sensor.PMatrixGyro = matrix
        output = sensor.sensorOutMsg, "AngVelPlatform"
    elif kind == "CoarseSunSensor":
        sensor = coarseSunSensor.CoarseSunSensor()
        sensor.stateInMsg.subscribeTo(state)
        sensor.sunInMsg.subscribeTo(message_at([1.5e11, 0.0, 0.0]))
        sensor.nHat_B = [1.0, 0.0, 0.0]
        sensor.senNoiseStd = noise
        output = sensor.cssDataOutMsg, "OutputData"
    elif kind == "Magnetometer":
        sensor = magnetometer.Magnetometer()
        sensor.stateInMsg.subscribeTo(state)
        sensor.magInMsg.subscribeTo(
            messaging.MagneticFieldMsg().write(messaging.MagneticFieldMsgPayload())
        )
        sensor.senNoiseStd = [noise] * 3
        output = sensor.tamDataOutMsg, "tam_S"
    elif kind == "TempMeasurement":
        sensor = tempMeasurement.TempMeasurement()
        sensor.tempInMsg.subscribeTo(
            messaging.TemperatureMsg().write(messaging.TemperatureMsgPayload())
        )
        sensor.senNoiseStd = noise
        output = sensor.tempOutMsg, "temperature"
    else:
        sensor = simpleVoltEstimator.SimpleVoltEstimator()
        sensor.voltInMsg.subscribeTo(
            messaging.VoltMsg().write(messaging.VoltMsgPayload())
        )
        output = sensor.voltOutMsg, "voltage"
    if hasattr(sensor, "PMatrix"):
        sensor.PMatrix = matrix
    if kind in ("SimpleNav", "PlanetNav"):
        sensor.walkBounds = [1.0] * len(matrix)
    if seed is not None:
        sensor.RNGSeed = seed
    return sensor, *output


def fly_pair(kinds, noise, seed) -> tuple[list[str], float]:
    """Return the traps in two sensors, and how far their noise is the same."""
    craft = make_craft()
    pair = [
        make_sensor(kind, craft, noise, chosen)
        for kind, chosen in zip(kinds, (None, seed), strict=True)
    ]
    recorders = [output.recorder() for _, output, _ in pair]
    simulation = make_simulation(STEP_S, craft, *(item[0] for item in pair), *recorders)
    named = traps_in(simulation)
    fly(simulation, 20.0)
    noises = [
        # The last entry is a vector's third part, or a sensor's only one.
        np.array(getattr(recorder, field)).reshape(len(recorder.times()), -1)[2:, -1]
        for recorder, (*_, field) in zip(recorders, pair, strict=True)
    ]
    assert all(bool(item.std() > 1e-9) is (noise > 0) for item in noises)
    return named, np.corrcoef(*noises)[0, 1] if noise else 0.0


@pytest.mark.parametrize(
    "kinds", [*((kind, kind) for kind in NOISE_SIZES), *SAME_DRAWS.items()]
)
def test_sensors_share_noise_until_given_seeds(kinds) -> None:
    named, likeness = fly_pair(kinds, 1e-3, None)
    assert named == ["shared_noise"]
    assert likeness == pytest.approx(1.0)
    named, likeness = fly_pair(kinds, 1e-3, 7)
    assert named == []
    assert likeness < 0.9
    assert fly_pair(kinds, 0.0, None)[0] == []


def test_other_kinds_of_sensor_draw_their_own_noise() -> None:
    named, likeness = fly_pair(("StarTracker", "ImuSensor"), 1e-3, None)
    assert named == []
    assert abs(likeness) < 0.3


def test_a_constellation_is_searched_for_shared_noise() -> None:
    craft = make_craft()
    diodes = [
        make_sensor("CoarseSunSensor", craft, 1e-3, seed)[0] for seed in (None, None, 7)
    ]
    constellation = coarseSunSensor.CSSConstellation()
    constellation.sensorList = coarseSunSensor.CSSVector(diodes)
    assert traps(craft, constellation) == ["shared_noise"]


def test_navigation_noise_needs_a_bound() -> None:
    craft = make_craft()
    navigator, *_ = make_sensor("SimpleNav", craft, 1e-3, None)
    navigator.walkBounds = [1.0] * 17 + [0.0]
    assert traps(craft, navigator) == ["growing_noise"]


@pytest.mark.parametrize(
    ("power_w", "charge_j", "expected"),
    [(10.0, 0.0, ["odd_power", "odd_power"]), (-10.0, 500.0, [])],
)
def test_loads_are_negative_and_batteries_are_charged(
    power_w, charge_j, expected
) -> None:
    sink, battery = simplePowerSink.SimplePowerSink(), simpleBattery.SimpleBattery()
    sink.nodePowerOut = power_w
    battery.storageCapacity, battery.storedCharge_Init = 1000.0, charge_j
    battery.addPowerNodeToModel(sink.nodePowerOutMsg)
    assert traps(sink, battery) == expected


@pytest.mark.parametrize(
    ("rate", "packet", "name", "expected"),
    [
        (-100.0, -10.0, "photos", []),
        (100.0, -10.0, "photos", ["lost_data"]),
        (-100.0, 10.0, "photos", ["lost_data"]),
        (-100.0, -10.0, "", ["lost_data"]),
    ],
)
def test_data_needs_a_name_and_a_transmitter_negative_sizes(
    rate, packet, name, expected
) -> None:
    camera = simpleInstrument.SimpleInstrument()
    camera.nodeBaudRate, camera.nodeDataName = 10.0, name
    transmitter = spaceToGroundTransmitter.SpaceToGroundTransmitter()
    transmitter.nodeBaudRate, transmitter.packetSize = rate, packet
    storage = partitionedStorageUnit.PartitionedStorageUnit()
    storage.storageCapacity = 1000
    storage.addDataNodeToModel(camera.nodeDataOutMsg)
    storage.addDataNodeToModel(transmitter.nodeDataOutMsg)
    assert traps(camera, transmitter, storage) == expected


# Monte Carlo


@pytest.mark.parametrize(
    ("campaign", "expected"),
    [
        (Campaign(disperses_built=False, disperses_noise=True), []),
        (Campaign(disperses_built=True, disperses_noise=True), ["wasted_campaign"]),
        (Campaign(disperses_built=False, disperses_noise=False), ["wasted_campaign"]),
    ],
)
def test_a_campaign_must_disperse_states_and_noise(campaign, expected) -> None:
    craft = make_craft()
    navigator, *_ = make_sensor("SimpleNav", craft, 1e-3, None)
    simulation = make_simulation(STEP_S, craft, navigator)
    assert traps_in(simulation, campaign) == expected
